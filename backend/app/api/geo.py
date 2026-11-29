"""Israeli city and address search API (/api/geo/search)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.ingestion.geocoder import search_addresses_external
from app.services.geo import search_local_cities

router = APIRouter(prefix="/api/geo", tags=["geo"])


@router.get("/search")
def api_geo_search(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, list[dict[str, Any]]]:
    """Search Israeli cities and street addresses (instant local_cities first, supplemented externally)."""
    cleaned = q.strip()
    if not cleaned:
        return {"results": []}

    results = search_local_cities(cleaned, limit=limit)

    # Supplement with external Nominatim/Google results when local hits are few or query looks like a street
    if len(results) < 3 or any(ch.isdigit() for ch in cleaned) or "," in cleaned:
        ext_hits = search_addresses_external(cleaned, limit=max(1, limit - len(results)))
        seen = {(round(r["lat"], 3), round(r["lng"], 3)) for r in results}
        for hit in ext_hits:
            coord_key = (round(hit["lat"], 3), round(hit["lng"], 3))
            if coord_key not in seen:
                seen.add(coord_key)
                results.append(hit)

    return {"results": results[:limit]}
