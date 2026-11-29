"""Geospatial utilities: Haversine distance, SQL bounding boxes, and Israeli address search."""

from __future__ import annotations

import math
from typing import Any

from app.db.cities import search_cities

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute exact great-circle distance in km using the Haversine formula."""
    if lat1 == lat2 and lng1 == lng2:
        return 0.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    sin_half_phi = math.sin(d_phi / 2.0)
    sin_half_lambda = math.sin(d_lambda / 2.0)
    a = sin_half_phi * sin_half_phi + math.cos(phi1) * math.cos(phi2) * sin_half_lambda * sin_half_lambda
    # Clamp to [0.0, 1.0] to prevent floating-point domain errors in sqrt/asin
    clamped_a = max(0.0, min(1.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(clamped_a)))


def bounding_box(lat: float, lng: float, radius_km: float) -> tuple[float, float, float, float]:
    """Return (min_lat, max_lat, min_lng, max_lng) bounding box for SQL pre-filtering."""
    d_lat = radius_km / 111.32
    cos_lat = max(math.cos(math.radians(lat)), 1e-6)
    d_lng = radius_km / (111.32 * cos_lat)
    return (
        max(-90.0, lat - d_lat),
        min(90.0, lat + d_lat),
        max(-180.0, lng - d_lng),
        min(180.0, lng + d_lng),
    )


def search_local_cities(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Search static Israeli cities dataset and format results for /api/geo/search."""
    matches = search_cities(query, limit=limit)
    return [
        {
            "label": city["name_he"],
            "city": city["name_he"],
            "address": city["name_he"],
            "lat": float(city["lat"]),
            "lng": float(city["lng"]),
            "source": "local_cities",
        }
        for city in matches
    ]
