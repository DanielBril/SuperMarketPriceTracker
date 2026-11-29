"""Chains management API endpoints (GET /api/chains, PATCH /api/chains/{id})."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from psycopg import Connection
from pydantic import BaseModel

from app.db.connection import get_db

router = APIRouter(prefix="/api/chains", tags=["chains"])


class ChainUpdateRequest(BaseModel):
    enabled: bool


def _serialize_chain(row: dict[str, Any]) -> dict[str, Any]:
    last_synced = row.get("last_synced_at")
    if isinstance(last_synced, datetime):
        last_synced = last_synced.isoformat()
    return {
        "id": row["id"],
        "chain_id": row["chain_id"],
        "scraper_key": row["scraper_key"],
        "name_he": row["name_he"],
        "enabled": bool(row["enabled"]),
        "last_synced_at": last_synced,
        "last_error": row["last_error"],
        "stores_count": int(row["stores_count"]),
    }


@router.get("")
def list_chains(conn: Connection[Any] = Depends(get_db)) -> dict[str, list[dict[str, Any]]]:
    """Return all configured supermarket chains along with their synced store counts."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                c.id,
                c.chain_id,
                c.scraper_key,
                c.name_he,
                c.enabled,
                c.last_synced_at,
                c.last_error,
                COUNT(s.id)::INT AS stores_count
            FROM public.chains c
            LEFT JOIN public.stores s ON s.chain_db_id = c.id
            GROUP BY c.id
            ORDER BY c.id ASC
            """
        )
        rows = cur.fetchall()
    return {"chains": [_serialize_chain(r) for r in rows]}


@router.patch("/{chain_id_pk}")
def update_chain(
    chain_id_pk: int,
    payload: ChainUpdateRequest,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Enable or disable a supermarket chain by primary key."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.chains
            SET enabled = %s
            WHERE id = %s
            RETURNING id
            """,
            (payload.enabled, chain_id_pk),
        )
        updated = cur.fetchone()
        if not updated:
            conn.rollback()
            raise HTTPException(status_code=404, detail="Chain not found")

        cur.execute(
            """
            SELECT
                c.id,
                c.chain_id,
                c.scraper_key,
                c.name_he,
                c.enabled,
                c.last_synced_at,
                c.last_error,
                COUNT(s.id)::INT AS stores_count
            FROM public.chains c
            LEFT JOIN public.stores s ON s.chain_db_id = c.id
            WHERE c.id = %s
            GROUP BY c.id
            """,
            (chain_id_pk,),
        )
        row = cur.fetchone()
    conn.commit()
    return _serialize_chain(row)
