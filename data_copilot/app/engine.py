"""DuckDB engine: dataset storage, sandboxed query execution, profiling.

Every dataset is a standalone .duckdb file + meta.json under DATA_DIR. Requests
open the file, run, and close — no in-process state — which is what lets the app
run on serverless compute (Lambda, Cloud Run, ...).
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import math
import shutil
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import duckdb

from .config import get_settings
from .sources import DataSource, FileSource
from .sources.base import IngestError, clean_identifier, quote_ident

QUERY_TIMEOUT_S = 60

# Statement types allowed per mode.
AI_ALLOWED = {duckdb.StatementType.SELECT, duckdb.StatementType.EXPLAIN}
USER_ALLOWED = AI_ALLOWED | {
    duckdb.StatementType.CREATE,
    duckdb.StatementType.DROP,
    duckdb.StatementType.INSERT,
    duckdb.StatementType.UPDATE,
    duckdb.StatementType.DELETE,
    duckdb.StatementType.ALTER,
}
WRITE_TYPES = USER_ALLOWED - AI_ALLOWED


class QueryError(Exception):
    pass


class NotFound(Exception):
    pass


# ── storage layout ────────────────────────────────────────────
def datasets_root() -> Path:
    root = get_settings().data_dir / "datasets"
    root.mkdir(parents=True, exist_ok=True)
    return root


def dataset_dir(ds_id: str) -> Path:
    # ids are uuid hex; reject anything else (path traversal guard)
    if not ds_id.isalnum():
        raise NotFound(ds_id)
    d = datasets_root() / ds_id
    if not (d / "meta.json").exists():
        raise NotFound(ds_id)
    return d


def load_meta(ds_id: str) -> dict:
    return json.loads((dataset_dir(ds_id) / "meta.json").read_text())


def save_meta(ds_id: str, meta: dict) -> None:
    p = datasets_root() / ds_id / "meta.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, default=str, indent=2))
    tmp.replace(p)


def list_datasets(workspace: str) -> list[dict]:
    out = []
    for d in sorted(datasets_root().iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        mp = d / "meta.json"
        if mp.exists():
            m = json.loads(mp.read_text())
            if m.get("workspace") != workspace:
                continue
            item = {k: m[k] for k in ("id", "name", "source", "created_at", "tables")}
            item["disk_bytes"] = disk_bytes(d)
            out.append(item)
    return out


def disk_bytes(d: Path) -> int:
    """Space a dataset takes on the server's drive."""
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())


def delete_dataset(ds_id: str) -> int:
    """Delete a dataset from disk; returns the bytes freed."""
    d = dataset_dir(ds_id)
    freed = disk_bytes(d)
    shutil.rmtree(d)
    return freed


def delete_all(workspace: str) -> dict:
    """Delete every dataset in one workspace (one browser's own list)."""
    n = freed = 0
    for item in list_datasets(workspace):
        freed += delete_dataset(item["id"])
        n += 1
    return {"deleted": n, "freed_bytes": freed}


# ── connections ───────────────────────────────────────────────
@contextmanager
def connect(ds_id: str, read_only: bool = True) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open a dataset DB with filesystem/network access disabled for the session.

    This is the sandbox: neither the AI nor a user can read_csv('/etc/passwd'),
    COPY to disk, ATTACH other files, or INSTALL extensions.
    """
    path = dataset_dir(ds_id) / "data.duckdb"
    con = duckdb.connect(str(path), read_only=read_only)
    try:
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        yield con
    finally:
        con.close()


# ── ingestion ─────────────────────────────────────────────────
def create_dataset_from_upload(fileobj, filename: str, workspace: str) -> dict:
    settings = get_settings()
    ds_id = uuid.uuid4().hex
    ddir = datasets_root() / ds_id
    ddir.mkdir(parents=True)
    suffix = Path(filename).suffix.lower()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, dir=ddir, delete=False) as tmp:
            size = 0
            while chunk := fileobj.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise IngestError(f"File is larger than MAX_UPLOAD_MB={settings.max_upload_mb}.")
                tmp.write(chunk)
            tmp_path = Path(tmp.name)
        if size == 0:
            raise IngestError("The uploaded file is empty.")

        source: DataSource = FileSource(tmp_path, filename)
        # Ingestion needs file access, so it runs on a normal connection.
        con = duckdb.connect(str(ddir / "data.duckdb"))
        try:
            loaded = source.materialize(con)
        finally:
            con.close()
        tmp_path.unlink(missing_ok=True)

        meta = {
            "id": ds_id,
            "workspace": workspace,
            "name": Path(filename).name,
            "source": {"kind": source.kind, "filename": Path(filename).name, "bytes": size},
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "tables": [t["table"] for t in loaded],
            "column_maps": {t["table"]: t["column_map"] for t in loaded},
            "insights": None,
        }
        save_meta(ds_id, meta)
        meta["profile"] = profile(ds_id)
        save_meta(ds_id, meta)
        return meta
    except Exception:
        shutil.rmtree(ddir, ignore_errors=True)
        raise


# ── query execution ───────────────────────────────────────────
def _json_safe(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    return str(v)


def check_sql(sql: str, mode: str) -> list:
    """Parse and validate statements for 'ai' (read-only) or 'user' mode."""
    sql = (sql or "").strip()
    if not sql:
        raise QueryError("SQL is empty.")
    try:
        stmts = duckdb.extract_statements(sql)
    except duckdb.Error as e:
        raise QueryError(f"SQL syntax error: {e}") from e
    if not stmts:
        raise QueryError("SQL is empty.")
    allowed = AI_ALLOWED if mode == "ai" else USER_ALLOWED
    if mode == "ai" and len(stmts) > 1:
        raise QueryError("Only a single SELECT statement is allowed.")
    for s in stmts:
        if s.type not in allowed:
            kind = s.type.name
            raise QueryError(
                f"{kind} statements are not allowed here. "
                + ("AI mode is read-only (SELECT only)." if mode == "ai"
                   else "Allowed: SELECT, CREATE, DROP, INSERT, UPDATE, DELETE, ALTER.")
            )
    return stmts


def run_query(ds_id: str, sql: str, mode: str = "user", max_rows: int | None = None) -> dict:
    stmts = check_sql(sql, mode)
    max_rows = max_rows or get_settings().max_result_rows
    writes = any(s.type in WRITE_TYPES for s in stmts)
    start = dt.datetime.now()
    with connect(ds_id, read_only=not writes) as con:
        timer = threading.Timer(QUERY_TIMEOUT_S, con.interrupt)
        timer.start()
        try:
            cur = None
            for s in stmts:
                cur = con.execute(s.query)
            desc = cur.description if cur is not None else None
            if desc is None:
                columns, rows, truncated = [], [], False
            else:
                columns = [{"name": d[0], "type": str(d[1])} for d in desc]
                raw = cur.fetchmany(max_rows + 1)
                truncated = len(raw) > max_rows
                rows = [[_json_safe(v) for v in r] for r in raw[:max_rows]]
        except duckdb.InterruptException as e:
            raise QueryError(f"Query exceeded {QUERY_TIMEOUT_S}s and was cancelled.") from e
        except duckdb.Error as e:
            raise QueryError(str(e)) from e
        finally:
            timer.cancel()
    elapsed_ms = int((dt.datetime.now() - start).total_seconds() * 1000)
    if writes:
        _refresh_tables(ds_id)
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "schema_changed": writes,
    }


def save_as_table(ds_id: str, name: str, select_sql: str) -> str:
    check_sql(select_sql, "ai")  # must be a single SELECT
    table = clean_identifier(name, fallback="t")
    body = select_sql.strip().rstrip(";")
    run_query(ds_id, f"CREATE OR REPLACE TABLE {quote_ident(table)} AS {body}", mode="user")
    return table


def _refresh_tables(ds_id: str) -> None:
    meta = load_meta(ds_id)
    meta["profile"] = profile(ds_id)
    meta["tables"] = [t["name"] for t in meta["profile"]["tables"]]
    save_meta(ds_id, meta)


# ── profiling ─────────────────────────────────────────────────
def profile(ds_id: str, sample_rows: int = 5) -> dict:
    """Schema + per-column stats (DuckDB SUMMARIZE) + sample rows for every table/view."""
    tables = []
    with connect(ds_id, read_only=True) as con:
        objs = con.execute(
            "SELECT table_name, table_type FROM information_schema.tables "
            "WHERE table_schema = 'main' ORDER BY table_name"
        ).fetchall()
        for name, ttype in objs:
            q = quote_ident(name)
            row_count = con.execute(f"SELECT count(*) FROM {q}").fetchone()[0]
            cols = []
            try:
                summ = con.execute(f"SUMMARIZE {q}")
                hdr = [d[0] for d in summ.description]
                for r in summ.fetchall():
                    rec = dict(zip(hdr, r))
                    cols.append({
                        "name": rec["column_name"],
                        "type": rec["column_type"],
                        "min": _short(rec.get("min")),
                        "max": _short(rec.get("max")),
                        "distinct": rec.get("approx_unique"),
                        "null_pct": _json_safe(rec.get("null_percentage")),
                        "avg": _short(rec.get("avg")),
                    })
            except duckdb.Error:
                for cname, ctype, *_ in con.execute(f"DESCRIBE {q}").fetchall():
                    cols.append({"name": cname, "type": ctype})
            sample_cur = con.execute(f"SELECT * FROM {q} LIMIT {int(sample_rows)}")
            sample = [[_short(v) for v in r] for r in sample_cur.fetchall()]
            tables.append({
                "name": name,
                "kind": "view" if ttype == "VIEW" else "table",
                "row_count": row_count,
                "columns": cols,
                "sample": sample,
            })
    return {"tables": tables}


def _short(v, n: int = 80):
    v = _json_safe(v)
    if isinstance(v, str) and len(v) > n:
        return v[: n - 1] + "…"
    if isinstance(v, float):
        return round(v, 4)
    return v
