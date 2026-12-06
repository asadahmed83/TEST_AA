"""Runtime settings, loaded from environment / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Load data_copilot/.env (one level above app/) without overriding real env vars.
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    brain_provider: str
    # ollama
    ollama_base_url: str
    ollama_model: str
    # anthropic
    anthropic_api_key: str
    anthropic_model: str
    anthropic_effort: str
    anthropic_fallbacks: bool
    # gemini
    gemini_api_key: str
    gemini_model: str
    # app
    host: str
    port: int
    data_dir: Path
    max_upload_mb: int
    max_result_rows: int
    sql_retry_attempts: int
    # Gemma 3 (browser): .task / .litertlm model files offered to browsers
    models_dir: Path


@lru_cache
def get_settings() -> Settings:
    data_dir = Path(os.getenv("DATA_DIR", "./data")).expanduser().resolve()
    return Settings(
        brain_provider=os.getenv("BRAIN_PROVIDER", "ollama").strip().lower(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5"),
        anthropic_effort=os.getenv("ANTHROPIC_EFFORT", "medium"),
        anthropic_fallbacks=_bool("ANTHROPIC_FALLBACKS", True),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=_int("PORT", 8002),
        data_dir=data_dir,
        max_upload_mb=_int("MAX_UPLOAD_MB", 200),
        max_result_rows=_int("MAX_RESULT_ROWS", 5000),
        sql_retry_attempts=_int("SQL_RETRY_ATTEMPTS", 2),
        models_dir=Path(os.getenv("MODELS_DIR", str(Path(__file__).resolve().parent.parent / "models"))).expanduser().resolve(),
    )
