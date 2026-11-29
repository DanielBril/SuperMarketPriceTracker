"""Idempotent database seed helpers for chains and default app settings."""

from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.config import DEFAULT_APP_SETTINGS, SEED_CHAINS


def seed_chains(conn: Connection[Any]) -> int:
    """Insert all supported Israeli supermarket chains idempotently. Returns rows inserted."""
    inserted = 0
    with conn.cursor() as cur:
        for chain in SEED_CHAINS:
            cur.execute(
                """
                INSERT INTO public.chains (chain_id, scraper_key, name_he, enabled)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (scraper_key) DO NOTHING
                """,
                (
                    chain["chain_id"],
                    chain["scraper_key"],
                    chain["name_he"],
                    chain["enabled"],
                ),
            )
            inserted += cur.rowcount
    conn.commit()
    return inserted


def seed_default_settings(conn: Connection[Any]) -> int:
    """Insert default app_settings keys idempotently. Returns rows inserted."""
    inserted = 0
    with conn.cursor() as cur:
        for key, value in DEFAULT_APP_SETTINGS.items():
            cur.execute(
                """
                INSERT INTO public.app_settings (key, value)
                VALUES (%s, %s)
                ON CONFLICT (key) DO NOTHING
                """,
                (key, Jsonb(value)),
            )
            inserted += cur.rowcount
    conn.commit()
    return inserted


def seed_all(conn: Connection[Any]) -> dict[str, int]:
    """Run all idempotent seeders and return inserted row counts."""
    chains_inserted = seed_chains(conn)
    settings_inserted = seed_default_settings(conn)
    return {
        "chains_inserted": chains_inserted,
        "settings_inserted": settings_inserted,
    }
