from __future__ import annotations

import re
from abc import ABC, abstractmethod

import duckdb

SUPPORTED_EXTENSIONS = {
    ".csv", ".tsv", ".txt", ".dat", ".psv",
    ".xlsx", ".xlsm", ".xls",
    ".json", ".jsonl", ".ndjson",
    ".parquet",
}


class IngestError(Exception):
    """Raised when a source cannot be loaded."""


class DataSource(ABC):
    """Something that can materialize one or more tables into a DuckDB connection."""

    kind: str = "abstract"

    @abstractmethod
    def materialize(self, con: duckdb.DuckDBPyConnection) -> list[dict]:
        """Load tables into `con`. Returns [{"table": name, "column_map": {clean: original}}]."""


_ident_re = re.compile(r"[^0-9a-zA-Z]+")


def clean_identifier(raw: object, fallback: str = "col") -> str:
    """'Order Date (UTC)' -> 'order_date_utc'. Always a valid unquoted identifier."""
    s = _ident_re.sub("_", str(raw).strip()).strip("_").lower()
    if not s:
        s = fallback
    if s[0].isdigit():
        s = f"{fallback}_{s}"
    return s


def dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        if n in seen:
            seen[n] += 1
            out.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 0
            out.append(n)
    return out


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'
