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
DEV_JWT_SECRET = "dev-only-secret-change-me-in-env"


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

        # Auth (JWT). Set JWT_SECRET to a long random value outside local dev.
        self.jwt_secret: str = os.getenv("JWT_SECRET") or DEV_JWT_SECRET
        self.jwt_algorithm: str = "HS256"
        self.jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))
        self.password_hash_iterations: int = int(
            os.getenv("PASSWORD_HASH_ITERATIONS", "390000"))

        # Browser origins allowed to call the API (comma separated).
        self.cors_origins: list[str] = [
            o.strip() for o in os.getenv(
                "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
            if o.strip()]

    @property
    def using_dev_jwt_secret(self) -> bool:
        return self.jwt_secret == DEV_JWT_SECRET


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
