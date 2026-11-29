"""Serverless per-chain sync API endpoints (/api/sync/*)."""

from __future__ import annotations

import hmac
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg import Connection
from pydantic import BaseModel, Field

from app.config import get_config
from app.db.connection import get_db
from app.ingestion.sync_manager import (
    complete_sync_run,
    get_sync_status,
    init_sync_run,
    run_scheduled_sync,
    sync_single_chain,
)

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncInitRequest(BaseModel):
    mode: Literal["smart_radius", "full", "hourly_delta"] = "smart_radius"
    chain_ids: list[int] | None = None


class SyncChainRequest(BaseModel):
    max_stores: int | None = Field(default=None, ge=1, le=500)


class ScheduledSyncRequest(BaseModel):
    mode: Literal["smart_radius", "hourly_delta"] = "smart_radius"
    max_stores_per_chain: int | None = Field(default=None, ge=1, le=200)


def _verify_cron_secret(request: Request) -> None:
    expected = get_config().cron_secret
    if not expected:
        raise HTTPException(status_code=503, detail="CRON_SECRET is not configured")

    auth_header = request.headers.get("authorization", "")
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    provided = auth_header[len(prefix) :].strip()
    if not provided or not hmac.compare_digest(
        provided.encode("utf-8"),
        expected.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Invalid CRON_SECRET")


@router.post("/init")
def api_sync_init(
    payload: SyncInitRequest | None = None,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Start a new stateless sync run and return the list of active chains to process."""
    req = payload or SyncInitRequest()
    try:
        return init_sync_run(conn, mode=req.mode, chain_ids=req.chain_ids)
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/runs/{run_id}/chain/{scraper_key}")
async def api_sync_chain(
    run_id: int,
    scraper_key: str,
    payload: SyncChainRequest | None = None,
    max_stores: int | None = Query(default=None, ge=1, le=500),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Download, parse, and upsert one supermarket chain into PostgreSQL using /tmp."""
    effective_max = max_stores or (payload.max_stores if payload else None)
    try:
        return await sync_single_chain(
            conn,
            run_id,
            scraper_key,
            max_stores=effective_max,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/runs/{run_id}/complete")
def api_sync_complete(
    run_id: int,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Finalize a sync run and prune expired promotions."""
    try:
        return complete_sync_run(conn, run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/status")
def api_sync_status(conn: Connection[Any] = Depends(get_db)) -> dict[str, Any]:
    """Return latest sync run status, per-chain progress logs, and DB statistics."""
    return get_sync_status(conn)


@router.post("/scheduled")
async def api_sync_scheduled_post(
    request: Request,
    payload: ScheduledSyncRequest | None = None,
    mode: Literal["smart_radius", "hourly_delta"] | None = Query(default=None),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Vercel Schedules entrypoint protected by Authorization: Bearer $CRON_SECRET."""
    _verify_cron_secret(request)
    effective_mode = mode or (payload.mode if payload else "smart_radius")
    max_stores = payload.max_stores_per_chain if payload else None
    try:
        return await run_scheduled_sync(
            conn,
            mode=effective_mode,
            max_stores_per_chain=max_stores,
        )
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/scheduled")
async def api_sync_scheduled_get(
    request: Request,
    mode: Literal["smart_radius", "hourly_delta"] = Query(default="smart_radius"),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """GET alias for legacy Vercel Cron compatibility (also protected by CRON_SECRET)."""
    _verify_cron_secret(request)
    try:
        return await run_scheduled_sync(conn, mode=mode)
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
