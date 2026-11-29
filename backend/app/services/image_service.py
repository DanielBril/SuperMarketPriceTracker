"""Lazy Open Food Facts product image resolver with PostgreSQL URL caching and Israeli CDN fallbacks."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
from psycopg import Connection

logger = logging.getLogger(__name__)

_EAN_RE = re.compile(r"^\d{8,14}$")
_OFF_API_URL = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
_OFF_HEADERS = {
    "User-Agent": "SuperMarketPriceTracker/1.0 (+https://github.com/DanielBril/SuperMarketPriceTracker)",
    "Accept": "application/json",
}


def is_standard_ean(item_code: str | None) -> bool:
    """Return True when item_code is a standard 8-14 digit numeric EAN/UPC barcode."""
    if not item_code:
        return False
    return bool(_EAN_RE.match(item_code.strip()))


def build_cdn_fallback_urls(item_code: str) -> list[str]:
    """Return deterministic Option 2 Israeli barcode CDN thumbnail URLs (tried client-side on fallback)."""
    code = item_code.strip()
    if not is_standard_ean(code):
        return []
    return [
        f"https://img.rami-levy.co.il/product/{code}/small.jpg",
        f"https://m.pricez.co.il/ProductPictures/200x/{code}.jpg",
    ]


def cached_image_url_or_none(raw: str | None) -> str | None:
    """Return a valid HTTP(S) image URL if cached, else None (treats '' sentinel as None)."""
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return None


async def _fetch_open_food_facts_image(code: str) -> tuple[str | None, bool]:
    """Fetch product thumbnail URL from Open Food Facts.

    Returns (url_or_none, definitive) where definitive=True means we got a clean answer
    (found or definitively absent) so the result can be safely cached in PostgreSQL.
    """
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=2.5, read=3.5, write=2.5, pool=2.5),
            follow_redirects=True,
            headers=_OFF_HEADERS,
        ) as client:
            resp = await client.get(
                _OFF_API_URL.format(code=code),
                params={"fields": "image_front_small_url,image_front_url,image_url"},
            )
            if resp.status_code == 404:
                return None, True
            if resp.status_code != 200:
                return None, False
            payload = resp.json()
            if payload.get("status") == 0:
                return None, True
            product = payload.get("product") or {}
            for key in ("image_front_small_url", "image_front_url", "image_url"):
                val = product.get(key)
                if isinstance(val, str) and val.strip().startswith(("http://", "https://")):
                    return val.strip(), True
            return None, True
    except (httpx.TimeoutException, httpx.TransportError, ValueError) as exc:
        logger.debug("Open Food Facts lookup skipped for %s: %s", code, exc)
        return None, False


async def resolve_product_image(
    conn: Connection[Any],
    item_code: str,
    *,
    allow_external: bool = True,
) -> dict[str, Any]:
    """Option 3 resolver: try Open Food Facts (cached in DB), then expose Option 2 CDN fallbacks."""
    code = (item_code or "").strip()
    if not is_standard_ean(code):
        return {
            "item_code": code,
            "image_url": None,
            "fallback_urls": [],
            "source": "none",
            "checked": True,
        }

    fallbacks = build_cdn_fallback_urls(code)

    row_exists = False
    cached_raw: str | None = None
    with conn.cursor() as cur:
        cur.execute(
            "SELECT image_url FROM public.products WHERE item_code = %s",
            (code,),
        )
        row = cur.fetchone()
        if row is not None:
            row_exists = True
            cached_raw = row["image_url"]

    # Cache hit: valid Open Food Facts URL already stored
    valid_cached = cached_image_url_or_none(cached_raw)
    if valid_cached:
        return {
            "item_code": code,
            "image_url": valid_cached,
            "fallback_urls": fallbacks,
            "source": "open_food_facts",
            "checked": True,
        }

    # Negative cache hit: already checked OFF and confirmed absent ('')
    if cached_raw == "":
        return {
            "item_code": code,
            "image_url": None,
            "fallback_urls": fallbacks,
            "source": "cdn_fallback",
            "checked": True,
        }

    if not allow_external:
        return {
            "item_code": code,
            "image_url": None,
            "fallback_urls": fallbacks,
            "source": "cdn_fallback",
            "checked": False,
        }

    off_url, definitive = await _fetch_open_food_facts_image(code)
    if definitive and row_exists:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.products SET image_url = %s WHERE item_code = %s",
                    (off_url if off_url else "", code),
                )
            conn.commit()
        except Exception:  # noqa: BLE001
            conn.rollback()

    return {
        "item_code": code,
        "image_url": off_url,
        "fallback_urls": fallbacks,
        "source": "open_food_facts" if off_url else "cdn_fallback",
        "checked": definitive,
    }
