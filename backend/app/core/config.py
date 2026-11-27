"""
config.py
=========
Central settings read from environment variables (and an optional .env file
in the repository root). Every module gets settings from here instead of
calling os.getenv directly.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE_URL = "postgresql+psycopg://souq:souq_dev_password@localhost:5432/souq"


def _load_dotenv() -> None:
    """Minimal .env loader: KEY=VALUE lines, existing env vars win."""
    path = ROOT_DIR / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class Settings:
    def __init__(self) -> None:
        _load_dotenv()
        self.database_url: str = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
        self.sql_echo: bool = os.getenv("SQL_ECHO", "").lower() in {"1", "true", "yes"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
