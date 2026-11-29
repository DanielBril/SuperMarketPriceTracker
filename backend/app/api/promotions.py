"""Hot promotions API (/api/promotions/top-branches, /api/promotions/branch/{store_db_id})."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection

from app.db.connection import get_db
from app.services.promotions_service import (
    get_branch_promotions,
    get_top_promo_branches,
)

router = APIRouter(prefix="/api/promotions", tags=["promotions"])


@router.get("/top-branches")
def api_promotions_top_branches(
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float | None = Query(default=None, gt=0.0, le=500.0),
    include_club: bool = Query(default=True),
    limit: int = Query(default=30, ge=1, le=100),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Rank non-blacklisted branches in radius by promo_score with Top 4 preview deals."""
    return get_top_promo_branches(
        conn,
        lat=lat,
        lng=lng,
        radius_km=radius_km,
        include_club=include_club,
        limit=limit,
    )


@router.get("/branch/{store_db_id}")
def api_promotions_branch(
    store_db_id: int,
    q: str | None = Query(default=None, max_length=200),
    sort: Literal["discount_pct", "savings_nis", "price"] = Query(default="discount_pct"),
    include_club: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Return active noise-filtered hot promotions for a specific branch."""
    try:
        return get_branch_promotions(
            conn,
            store_db_id,
            q=q,
            sort=sort,
            include_club=include_club,
            limit=limit,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
