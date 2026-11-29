"""Store search and Favorites/Blacklist preferences API (/api/stores/*)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection
from pydantic import BaseModel, Field

from app.db.connection import get_db
from app.services.stores_service import (
    get_store_preferences,
    search_stores,
    set_store_preference,
)

router = APIRouter(prefix="/api/stores", tags=["stores"])


class StorePreferenceUpdate(BaseModel):
    status: Literal["favorite", "blacklisted", "normal"]
    note: str | None = Field(default=None, max_length=300)


@router.get("/search")
def api_stores_search(
    q: str | None = Query(default=None, max_length=200),
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float | None = Query(default=None, gt=0.0, le=500.0),
    include_blacklisted: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    """Search branches by name/city/chain and optional radius."""
    stores = search_stores(
        conn,
        q=q,
        lat=lat,
        lng=lng,
        radius_km=radius_km,
        include_blacklisted=include_blacklisted,
        limit=limit,
    )
    return {"stores": stores}


@router.get("/preferences")
def api_stores_preferences(conn: Connection[Any] = Depends(get_db)) -> dict[str, list[dict[str, Any]]]:
    """Return all favorited and blacklisted branches."""
    return get_store_preferences(conn)


@router.put("/{store_db_id}/preference")
def api_set_store_preference(
    store_db_id: int,
    payload: StorePreferenceUpdate,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Mark a branch as favorite, blacklisted, or normal (clears preference)."""
    try:
        return set_store_preference(conn, store_db_id, payload.status, payload.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
