"""Product autocomplete and single-product price comparison API (/api/products/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection

from app.db.connection import get_db
from app.services.image_service import resolve_product_image
from app.services.search_service import search_product_prices, suggest_products

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("/suggest")
def api_products_suggest(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=10, ge=1, le=50),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    """Fast Hebrew product autocomplete via pg_trgm."""
    return {"suggestions": suggest_products(conn, q, limit=limit)}


@router.get("/search")
def api_products_search(
    q: str | None = Query(default=None, max_length=200),
    item_code: str | None = Query(default=None, max_length=100),
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float | None = Query(default=None, gt=0.0, le=500.0),
    include_club: bool = Query(default=True),
    prioritize_favorites: bool | None = Query(default=None),
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Compare single product prices across non-blacklisted branches with favorite priority."""
    if not (q and q.strip()) and not (item_code and item_code.strip()):
        raise HTTPException(status_code=422, detail="Either 'q' or 'item_code' must be provided")

    return search_product_prices(
        conn,
        q=q,
        item_code=item_code,
        lat=lat,
        lng=lng,
        radius_km=radius_km,
        include_club=include_club,
        prioritize_favorites=prioritize_favorites,
    )


@router.get("/{item_code}/image")
async def api_product_image(
    item_code: str,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Lazily resolve a product thumbnail via Open Food Facts (cached in DB) + Israeli CDN fallbacks."""
    return await resolve_product_image(conn, item_code)
