"""Persistent Supabase-cached geocoder using Nominatim, optional Google Maps, and israel_cities.json."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
from psycopg import Connection

from app.config import get_config
from app.db.cities import lookup_city_by_cbs, lookup_city_by_name

logger = logging.getLogger(__name__)

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_GOOGLE_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
_USER_AGENT = "SuperMarketPriceTracker/1.0 (https://github.com/DanielBril/SuperMarketPriceTracker)"

_nominatim_lock = threading.Lock()
_last_nominatim_call: float = 0.0


@dataclass(frozen=True, slots=True)
class GeocodeResult:
    lat: float
    lng: float
    precision: str  # "exact" | "city"
    label: str
    city: str | None
    source: str  # "google" | "nominatim" | "local_cities"


def _rate_limit_nominatim(min_interval_sec: float = 1.05) -> None:
    """Enforce OpenStreetMap Nominatim's 1 req/sec usage policy."""
    global _last_nominatim_call
    with _nominatim_lock:
        now = time.monotonic()
        elapsed = now - _last_nominatim_call
        if elapsed < min_interval_sec:
            time.sleep(min_interval_sec - elapsed)
        _last_nominatim_call = time.monotonic()


def _geocode_google(query: str, api_key: str, timeout: float = 5.0) -> list[GeocodeResult]:
    try:
        resp = httpx.get(
            _GOOGLE_GEOCODE_URL,
            params={
                "address": f"{query}, ישראל",
                "key": api_key,
                "language": "he",
                "region": "il",
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.debug("Google geocoding failed for %r: %s", query, exc)
        return []

    results: list[GeocodeResult] = []
    for item in data.get("results", [])[:5]:
        loc = item.get("geometry", {}).get("location") or {}
        lat = loc.get("lat")
        lng = loc.get("lng")
        if lat is None or lng is None:
            continue
        city_name: str | None = None
        for comp in item.get("address_components", []):
            if "locality" in comp.get("types", []):
                city_name = comp.get("long_name")
                break
        formatted = item.get("formatted_address") or query
        results.append(
            GeocodeResult(
                lat=float(lat),
                lng=float(lng),
                precision="exact",
                label=formatted,
                city=city_name,
                source="google",
            )
        )
    return results


def _geocode_nominatim(query: str, limit: int = 5, timeout: float = 5.0) -> list[GeocodeResult]:
    _rate_limit_nominatim()
    try:
        resp = httpx.get(
            _NOMINATIM_URL,
            params={
                "q": query,
                "countrycodes": "il",
                "format": "json",
                "addressdetails": "1",
                "limit": str(limit),
                "accept-language": "he",
            },
            headers={"User-Agent": _USER_AGENT},
            timeout=timeout,
        )
        resp.raise_for_status()
        items = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.debug("Nominatim geocoding failed for %r: %s", query, exc)
        return []

    results: list[GeocodeResult] = []
    if not isinstance(items, list):
        return []
    for item in items[:limit]:
        try:
            lat = float(item["lat"])
            lng = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        addr = item.get("address") or {}
        city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality")
        label = item.get("display_name") or query
        results.append(
            GeocodeResult(
                lat=lat,
                lng=lng,
                precision="exact",
                label=label,
                city=city,
                source="nominatim",
            )
        )
    return results


def geocode_address(
    address: str | None,
    city: str | None = None,
    *,
    allow_external: bool = True,
) -> GeocodeResult | None:
    """Resolve an Israeli address or city to coordinates using Google/Nominatim with static fallback."""
    addr_clean = (address or "").strip()
    city_clean = (city or "").strip()

    # Check static CBS / Hebrew city dataset first
    local_city = None
    if city_clean.isdigit():
        local_city = lookup_city_by_cbs(city_clean)
    if local_city is None and city_clean:
        local_city = lookup_city_by_name(city_clean)
    if local_city is None and addr_clean:
        local_city = lookup_city_by_name(addr_clean)

    # Build query string for external geocoding when a street address is available
    parts = [p for p in (addr_clean, local_city["name_he"] if local_city else city_clean) if p]
    query_str = ", ".join(dict.fromkeys(parts))

    if allow_external and query_str:
        cfg = get_config()
        if cfg.google_maps_api_key:
            google_hits = _geocode_google(query_str, cfg.google_maps_api_key)
            if google_hits:
                return google_hits[0]
        # Only hit Nominatim when we have more detail than a bare known city name
        if local_city is None or (addr_clean and addr_clean != local_city["name_he"]):
            nom_hits = _geocode_nominatim(query_str, limit=1)
            if nom_hits:
                return nom_hits[0]

    if local_city is not None:
        return GeocodeResult(
            lat=float(local_city["lat"]),
            lng=float(local_city["lng"]),
            precision="city",
            label=local_city["name_he"],
            city=local_city["name_he"],
            source="local_cities",
        )
    return None


def search_addresses_external(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Supplement local city matches with external Google Maps / Nominatim address search."""
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return []
    cfg = get_config()
    if cfg.google_maps_api_key:
        hits = _geocode_google(cleaned, cfg.google_maps_api_key)
    else:
        hits = _geocode_nominatim(cleaned, limit=limit)
    return [
        {
            "label": hit.label,
            "city": hit.city or "",
            "address": hit.label,
            "lat": hit.lat,
            "lng": hit.lng,
            "source": hit.source,
        }
        for hit in hits[:limit]
    ]


def resolve_address_for_settings(address: str) -> dict[str, Any] | None:
    """Adapter plugged into app.api.settings for auto-geocoding home_address."""
    # Try local city first for instant zero-network resolution if it's a pure city name
    city = lookup_city_by_name(address)
    if city is not None and address.strip() in {
        city["name_he"],
        city["name_en"],
        str(city["cbs_code"]),
        *city.get("aliases", []),
    }:
        return {
            "lat": float(city["lat"]),
            "lng": float(city["lng"]),
            "label": city["name_he"],
        }
    hit = geocode_address(address, allow_external=True)
    if hit is None:
        return None
    return {
        "lat": hit.lat,
        "lng": hit.lng,
        "label": hit.label,
    }


def geocode_stores_in_db(
    conn: Connection[Any],
    chain_db_id: int | None = None,
    *,
    max_external_requests: int = 10,
) -> int:
    """Geocode stores missing coordinates and persist results in public.stores as permanent cache."""
    where_clause = "WHERE (lat IS NULL OR lng IS NULL)"
    params: list[Any] = []
    if chain_db_id is not None:
        where_clause += " AND chain_db_id = %s"
        params.append(chain_db_id)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT id, name, city, address
            FROM public.stores
            {where_clause}
            ORDER BY id ASC
            """,
            params,
        )
        rows = cur.fetchall()

    if not rows:
        return 0

    updated = 0
    external_used = 0
    updates: list[tuple[float, float, str, str | None, int]] = []

    for row in rows:
        store_id = int(row["id"])
        city = row["city"]
        address = row["address"]
        name = row["name"]

        # 1. Instant local city fallback (no network)
        local_hit = geocode_address(address or name, city, allow_external=False)
        if local_hit is not None:
            updates.append(
                (local_hit.lat, local_hit.lng, local_hit.precision, local_hit.city or city, store_id)
            )
            updated += 1
            continue

        # 2. Bounded external geocoding for unresolved stores
        if external_used < max_external_requests and (address or city or name):
            external_used += 1
            ext_hit = geocode_address(address or name, city, allow_external=True)
            if ext_hit is not None:
                updates.append(
                    (ext_hit.lat, ext_hit.lng, ext_hit.precision, ext_hit.city or city, store_id)
                )
                updated += 1

    if updates:
        with conn.cursor() as cur:
            cur.executemany(
                """
                UPDATE public.stores
                SET lat = %s,
                    lng = %s,
                    geocode_precision = %s,
                    city = COALESCE(%s, city)
                WHERE id = %s
                """,
                updates,
            )

    return updated
