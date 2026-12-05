"""Data sources: where a dataset's tables come from.

v1 ships `FileSource` (uploaded files). Pro-tier database connectors (Postgres,
MySQL, Snowflake, ...) will implement the same `DataSource` interface — DuckDB's
postgres/mysql extensions can ATTACH a live database and the rest of the app
(profiling, AI, SQL mode) works unchanged.
"""
from .base import DataSource, SUPPORTED_EXTENSIONS  # noqa: F401
from .file_source import FileSource  # noqa: F401
