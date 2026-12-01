"""SQLAlchemy engine/session wiring."""

from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _database_url() -> str:
    if os.environ.get("APP_TESTING") == "1":
        return settings.test_database_url
    return settings.database_url


def _engine_kwargs(url: str) -> dict:
    """Connection settings tuned for a managed Postgres that scales to zero.

    Neon drops idle connections and suspends the compute, and the API itself
    spins down after 15 idle minutes, so a pooled connection is very often
    stale. pool_pre_ping already catches that; pool_recycle keeps connections
    from ageing past the provider's own idle cutoff, and the two timeouts stop a
    woken-but-slow database turning a request into a 90-second hang that the
    browser reports as a network failure.
    """
    kwargs: dict = {"pool_pre_ping": True, "pool_recycle": 300, "future": True}
    if url.startswith("postgresql"):
        # connect_timeout only. A server-side statement_timeout cannot be set
        # here: Neon's POOLED endpoint (PgBouncer) rejects `options` as a
        # startup parameter outright - "unsupported startup parameter in
        # options: statement_timeout" - and refuses every connection. Setting it
        # per session with SET is also unreliable through a transaction pooler.
        kwargs["connect_args"] = {"connect_timeout": 10}
    return kwargs


_url = _database_url()
engine = create_engine(_url, **_engine_kwargs(_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
