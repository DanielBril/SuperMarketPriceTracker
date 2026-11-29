"""PgBouncer / Supavisor-safe PostgreSQL connection pool using psycopg v3."""

from __future__ import annotations

import threading
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, urlparse

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_config

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}

_pool_lock = threading.Lock()
_pool: ConnectionPool | None = None
_pool_key: tuple[str, str | None] | None = None


def _dsn_has_sslmode(dsn: str) -> bool:
    """Return True if sslmode is already explicitly configured in the DSN."""
    if dsn.startswith(("postgres://", "postgresql://")):
        parsed = urlparse(dsn)
        qs = parse_qs(parsed.query)
        return "sslmode" in qs
    return "sslmode=" in dsn


def _extract_host(dsn: str) -> str:
    """Extract hostname from a PostgreSQL URI or libpq conninfo string."""
    if dsn.startswith(("postgres://", "postgresql://")):
        parsed = urlparse(dsn)
        return (parsed.hostname or "").strip().lower()
    for token in dsn.split():
        if token.startswith("host="):
            return token.split("=", 1)[1].strip().strip("'\" ").lower()
    return ""


def resolve_sslmode(dsn: str, explicit_sslmode: str | None = None) -> str | None:
    """Choose sslmode cleanly: explicit override > DSN param > auto (prefer local, require remote)."""
    if explicit_sslmode:
        return explicit_sslmode.strip()
    if _dsn_has_sslmode(dsn):
        return None
    host = _extract_host(dsn)
    if host in _LOCAL_HOSTS:
        return "prefer"
    return "require"


def build_pool_kwargs(dsn: str, explicit_sslmode: str | None = None) -> dict[str, Any]:
    """Build psycopg connection kwargs safe for Supabase Transaction Pooler (port 6543)."""
    kwargs: dict[str, Any] = {
        "prepare_threshold": None,  # CRITICAL: None disables named prepared statements under PgBouncer/Supavisor
        "row_factory": dict_row,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }
    sslmode = resolve_sslmode(dsn, explicit_sslmode=explicit_sslmode)
    if sslmode is not None:
        kwargs["sslmode"] = sslmode
    return kwargs


def init_pool(dsn: str | None = None, explicit_sslmode: str | None = None) -> ConnectionPool:
    """Initialize (or re-initialize if DSN or sslmode changed) the shared psycopg ConnectionPool."""
    global _pool, _pool_key

    cfg = get_config()
    target_dsn = (dsn if dsn is not None else cfg.database_url).strip()
    if not target_dsn:
        raise RuntimeError("DATABASE_URL is not configured")

    target_ssl = explicit_sslmode if explicit_sslmode is not None else cfg.database_sslmode
    desired_key = (target_dsn, target_ssl)

    with _pool_lock:
        if _pool is not None and not _pool.closed and _pool_key == desired_key:
            return _pool
        if _pool is not None and not _pool.closed:
            _pool.close()

        pool = ConnectionPool(
            conninfo=target_dsn,
            min_size=0,
            max_size=5,
            max_idle=120,
            max_lifetime=600,
            check=ConnectionPool.check_connection,
            kwargs=build_pool_kwargs(target_dsn, explicit_sslmode=target_ssl),
            open=True,
        )
        _pool = pool
        _pool_key = desired_key
        return pool


def close_pool() -> None:
    """Close the shared connection pool cleanly on shutdown."""
    global _pool, _pool_key
    with _pool_lock:
        if _pool is not None and not _pool.closed:
            _pool.close()
        _pool = None
        _pool_key = None


def get_pool() -> ConnectionPool:
    """Return the active ConnectionPool, initializing lazily from DATABASE_URL if needed."""
    cfg = get_config()
    desired_key = (cfg.database_url, cfg.database_sslmode)
    with _pool_lock:
        if (
            _pool is not None
            and not _pool.closed
            and (not cfg.database_url or _pool_key == desired_key)
        ):
            return _pool
    return init_pool()


@contextmanager
def get_connection() -> Generator[Connection[dict[str, Any]], None, None]:
    """Context manager yielding a checked-out database connection."""
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


def get_db() -> Generator[Connection[dict[str, Any]], None, None]:
    """FastAPI dependency yielding a pooled database connection."""
    with get_connection() as conn:
        yield conn
