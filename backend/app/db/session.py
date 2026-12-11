"""
session.py
==========
SQLAlchemy engine + session factory.

    from backend.app.db.session import session_scope
    with session_scope() as db:
        db.add(...)          # committed on success, rolled back on error

FastAPI routes use get_db() as a dependency (one session per request).
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.database_url, echo=settings.sql_echo,
                         pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """Transaction boundary: commit on success, rollback on any exception."""
    session = (factory or get_session_factory())()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency: `db: Session = Depends(get_db)`.

    Write endpoints call db.commit() themselves before returning, so the
    client never gets a success response for data that was not saved. Any
    exception rolls the request's work back.
    """
    with session_scope() as session:
        yield session
