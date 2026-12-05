"""Uploaded-file data source: CSV / TXT / TSV / Excel / JSON / Parquet."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from .base import (
    SUPPORTED_EXTENSIONS,
    DataSource,
    IngestError,
    clean_identifier,
    dedupe,
    quote_ident,
)


def _sql_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


class FileSource(DataSource):
    kind = "file"

    def __init__(self, path: Path, original_name: str):
        self.path = Path(path)
        self.original_name = original_name
        self.ext = Path(original_name).suffix.lower()
        if self.ext not in SUPPORTED_EXTENSIONS:
            raise IngestError(
                f"Unsupported file type '{self.ext or '(none)'}'. "
                f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )
        self.base_name = clean_identifier(Path(original_name).stem, fallback="t")

    # ── public ────────────────────────────────────────────────
    def materialize(self, con: duckdb.DuckDBPyConnection) -> list[dict]:
        if self.ext in {".xlsx", ".xlsm", ".xls"}:
            return self._load_excel(con)
        if self.ext == ".parquet":
            return [self._create_from_relation(con, self.base_name, f"read_parquet({_sql_str(str(self.path))})")]
        if self.ext in {".json", ".jsonl", ".ndjson"}:
            return [self._create_from_relation(con, self.base_name, f"read_json_auto({_sql_str(str(self.path))})")]
        return [self._load_delimited(con)]

    # ── loaders ───────────────────────────────────────────────
    def _load_delimited(self, con) -> dict:
        if self.ext == ".txt" and not _looks_delimited(self.path):
            return self._load_lines(con)
        p = _sql_str(str(self.path))
        attempts = [
            f"read_csv({p}, auto_detect=true, sample_size=100000)",
            # Messy files: keep everything as text rather than fail.
            f"read_csv({p}, auto_detect=true, all_varchar=true, ignore_errors=true)",
        ]
        last_err: Exception | None = None
        for rel in attempts:
            try:
                return self._create_from_relation(con, self.base_name, rel)
            except duckdb.Error as e:
                last_err = e
        if self.ext == ".txt":
            return self._load_lines(con)
        raise IngestError(f"Could not parse {self.original_name}: {last_err}")

    def _load_lines(self, con) -> dict:
        """Plain text that isn't tabular: one row per line."""
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        df = pd.DataFrame({"line_number": range(1, len(lines) + 1), "line": lines})
        return self._create_from_df(con, self.base_name, df)

    def _load_excel(self, con) -> list[dict]:
        try:
            sheets = pd.read_excel(self.path, sheet_name=None)
        except Exception as e:
            raise IngestError(f"Could not read Excel file: {e}") from e
        out = []
        non_empty = {k: v for k, v in sheets.items() if not v.dropna(how="all").empty}
        if not non_empty:
            raise IngestError("The Excel file has no data in any sheet.")
        for sheet, df in non_empty.items():
            name = self.base_name if len(non_empty) == 1 else f"{self.base_name}_{clean_identifier(sheet, 'sheet')}"
            out.append(self._create_from_df(con, name, _normalize_df(df)))
        return out

    # ── helpers ───────────────────────────────────────────────
    def _create_from_relation(self, con, table: str, relation_sql: str) -> dict:
        cols = [d[0] for d in con.execute(f"SELECT * FROM {relation_sql} LIMIT 0").description]
        clean = dedupe([clean_identifier(c) for c in cols])
        select = ", ".join(f"{quote_ident(o)} AS {quote_ident(c)}" for o, c in zip(cols, clean))
        con.execute(f"CREATE OR REPLACE TABLE {quote_ident(table)} AS SELECT {select} FROM {relation_sql}")
        return {"table": table, "column_map": dict(zip(clean, map(str, cols)))}

    def _create_from_df(self, con, table: str, df: pd.DataFrame) -> dict:
        orig = [str(c) for c in df.columns]
        clean = dedupe([clean_identifier(c) for c in orig])
        df = df.copy()
        df.columns = clean
        con.register("__upload_df", df)
        try:
            con.execute(f"CREATE OR REPLACE TABLE {quote_ident(table)} AS SELECT * FROM __upload_df")
        finally:
            con.unregister("__upload_df")
        return {"table": table, "column_map": dict(zip(clean, orig))}


def _looks_delimited(path: Path, max_lines: int = 50) -> bool:
    """True if the first lines share a consistent, non-zero delimiter count."""
    lines: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                lines.append(line.rstrip("\n"))
            if len(lines) >= max_lines:
                break
    if len(lines) < 2:
        return False
    for d in (",", "\t", "|", ";"):
        counts = {line.count(d) for line in lines}
        if len(counts) == 1 and counts.pop() > 0:
            return True
    return False


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    """Make pandas frames Arrow/DuckDB friendly (mixed-type object columns -> text)."""
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [("unnamed" if str(c).startswith("Unnamed:") else c) for c in df.columns]
    for c in df.columns:
        if df[c].dtype == object:
            types = {type(v) for v in df[c].dropna()}
            if len(types) > 1:
                df[c] = df[c].map(lambda v: None if pd.isna(v) else str(v))
    return df
