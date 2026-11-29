"""App settings API endpoints (GET /api/settings, PUT /api/settings)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.config import DEFAULT_APP_SETTINGS
from app.db.cities import lookup_city_by_name
from app.db.connection import get_db

router = APIRouter(prefix="/api/settings", tags=["settings"])

AddressResolver = Callable[[str], dict[str, Any] | None]

_NON_NULLABLE_SETTINGS_FIELDS: frozenset[str] = frozenset(
    {
        "home_address",
        "sync_radius_km",
        "auto_sync_enabled",
        "favorite_priority_enabled",
        "favorite_item_tolerance_nis",
        "favorite_basket_tolerance_nis",
    }
)


def _default_address_resolver(address: str) -> dict[str, Any] | None:
    """Resolve an Israeli city/address locally via israel_cities.json (extensible in M3)."""
    city = lookup_city_by_name(address)
    if not city:
        return None
    return {
        "lat": float(city["lat"]),
        "lng": float(city["lng"]),
        "label": city["name_he"],
    }


_address_resolver: AddressResolver = _default_address_resolver


def set_address_resolver(resolver: AddressResolver) -> None:
    """Allow downstream phases (e.g. M3 Nominatim geocoder) to plug in enhanced geocoding."""
    global _address_resolver
    _address_resolver = resolver


def reset_address_resolver() -> None:
    """Restore the default static city resolver."""
    global _address_resolver
    _address_resolver = _default_address_resolver


class SettingsUpdateRequest(BaseModel):
    home_address: str | None = None
    home_lat: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    home_lng: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    sync_radius_km: float | None = Field(default=None, gt=0.0, le=500.0, allow_inf_nan=False)
    auto_sync_enabled: bool | None = None
    favorite_priority_enabled: bool | None = None
    favorite_item_tolerance_nis: float | None = Field(
        default=None, ge=0.0, le=500.0, allow_inf_nan=False
    )
    favorite_basket_tolerance_nis: float | None = Field(
        default=None, ge=0.0, le=2000.0, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def reject_explicit_nulls_for_non_nullable_fields(self) -> SettingsUpdateRequest:
        for field_name in _NON_NULLABLE_SETTINGS_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null")
        return self


def load_app_settings(conn: Connection[Any]) -> dict[str, Any]:
    """Read all persisted app_settings merged cleanly with DEFAULT_APP_SETTINGS."""
    merged = dict(DEFAULT_APP_SETTINGS)
    with conn.cursor() as cur:
        cur.execute("SELECT key, value FROM public.app_settings")
        for row in cur.fetchall():
            if row["key"] in merged:
                merged[row["key"]] = row["value"]
    return merged


@router.get("")
def get_settings(conn: Connection[Any] = Depends(get_db)) -> dict[str, Any]:
    """Return current application settings merged with defaults."""
    return load_app_settings(conn)


@router.put("")
def update_settings(
    payload: SettingsUpdateRequest,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Partially update application settings, auto-resolving home_address when coordinates are unset."""
    fields_set = payload.model_fields_set
    updates: dict[str, Any] = {}
    geocoded_address: str | None = None

    for key in DEFAULT_APP_SETTINGS:
        if key in fields_set:
            updates[key] = getattr(payload, key)

    # Auto-resolve home_address if updated without explicit numeric home_lat/home_lng
    if (
        "home_address" in fields_set
        and isinstance(updates.get("home_address"), str)
        and updates["home_address"].strip()
        and payload.home_lat is None
        and payload.home_lng is None
    ):
        resolved = _address_resolver(updates["home_address"].strip())
        if resolved is not None:
            updates["home_lat"] = resolved["lat"]
            updates["home_lng"] = resolved["lng"]
            geocoded_address = resolved.get("label") or updates["home_address"].strip()

    if updates:
        with conn.cursor() as cur:
            for key, value in updates.items():
                cur.execute(
                    """
                    INSERT INTO public.app_settings (key, value, updated_at)
                    VALUES (%s, %s, NOW())
                    ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value,
                        updated_at = NOW()
                    """,
                    (key, Jsonb(value)),
                )
        conn.commit()

    result = load_app_settings(conn)
    if geocoded_address is not None:
        result["geocoded_address"] = geocoded_address
    return result
