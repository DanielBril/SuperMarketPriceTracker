"""Application configuration, environment settings, and canonical seed data."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ENV_LOADED = False


def _load_local_env_files() -> None:
    """Load .env.local / .env from repo root or backend/ for local dev (never overrides existing env vars)."""
    global _ENV_LOADED
    if _ENV_LOADED or os.environ.get("VERCEL") or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    _ENV_LOADED = True
    backend_dir = Path(__file__).resolve().parent.parent
    repo_root = backend_dir.parent
    for candidate in (
        repo_root / ".env.local",
        repo_root / ".env",
        backend_dir / ".env.local",
        backend_dir / ".env",
    ):
        if not candidate.is_file():
            continue
        try:
            for raw_line in candidate.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if not key:
                    continue
                val = value.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                    val = val[1:-1]
                os.environ.setdefault(key, val)
        except OSError:
            continue


@dataclass(frozen=True)
class AppConfig:
    database_url: str
    database_sslmode: str | None
    cron_secret: str
    family_access_pin: str
    google_maps_api_key: str
    environment: str

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}


def get_config() -> AppConfig:
    """Read current environment configuration dynamically."""
    _load_local_env_files()
    env = (
        os.environ.get("ENVIRONMENT")
        or os.environ.get("VERCEL_ENV")
        or ("production" if os.environ.get("VERCEL") else "development")
    )
    sslmode = os.environ.get("DATABASE_SSLMODE", "").strip() or None
    return AppConfig(
        database_url=os.environ.get("DATABASE_URL", "").strip(),
        database_sslmode=sslmode,
        cron_secret=os.environ.get("CRON_SECRET", "").strip(),
        family_access_pin=os.environ.get("FAMILY_ACCESS_PIN", "").strip(),
        google_maps_api_key=os.environ.get("GOOGLE_MAPS_API_KEY", "").strip(),
        environment=env,
    )


# 18 verified ScraperFactory keys from il-supermarket-scraper==1.1.3
SEED_CHAINS: tuple[dict[str, Any], ...] = (
    {"chain_id": "7290058108879", "scraper_key": "KING_STORE", "name_he": "קינג סטור", "enabled": True},
    {"chain_id": "7290027600007", "scraper_key": "SHUFERSAL", "name_he": "שופרסל", "enabled": True},
    {"chain_id": "7290058140886", "scraper_key": "RAMI_LEVY", "name_he": "רמי לוי", "enabled": True},
    {"chain_id": "7290803800003", "scraper_key": "YOHANANOF", "name_he": "יוחננוף", "enabled": True},
    {"chain_id": "7290103152017", "scraper_key": "OSHER_AD", "name_he": "אושר עד", "enabled": True},
    {"chain_id": "7290696200003", "scraper_key": "VICTORY_NEW_SOURCE", "name_he": "ויקטורי", "enabled": True},
    {"chain_id": "7290661400001", "scraper_key": "MAHSANI_ASHUK_NEW_SOURCE", "name_he": "מחסני השוק", "enabled": True},
    {"chain_id": "7290055700007", "scraper_key": "YAYNO_BITAN_AND_CARREFOUR", "name_he": "קרפור / יינות ביתן", "enabled": True},
    {"chain_id": "7290873255550", "scraper_key": "TIV_TAAM", "name_he": "טיב טעם", "enabled": True},
    {"chain_id": "7290526500006", "scraper_key": "SALACH_DABACH", "name_he": "סאלח דבאח", "enabled": True},
    {"chain_id": "7290172900007", "scraper_key": "SUPER_PHARM", "name_he": "סופר-פארם", "enabled": True},
    {"chain_id": "7290639000004", "scraper_key": "STOP_MARKET", "name_he": "סטופ מרקט", "enabled": True},
    {"chain_id": "7290876100000", "scraper_key": "FRESH_MARKET_AND_SUPER_DOSH", "name_he": "פרשמרקט", "enabled": True},
    {"chain_id": "7291059100008", "scraper_key": "POLIZER", "name_he": "פוליצר", "enabled": True},
    {"chain_id": "7290058160839", "scraper_key": "NETIV_HASED", "name_he": "נתיב החסד", "enabled": True},
    {"chain_id": "7290058148776", "scraper_key": "SHUK_AHIR", "name_he": "שוק העיר", "enabled": True},
    {"chain_id": "7290785400000", "scraper_key": "KESHET", "name_he": "קשת טעמים", "enabled": True},
    {"chain_id": "7290700100008", "scraper_key": "HAZI_HINAM", "name_he": "חצי חינם", "enabled": True},
)


DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "home_lat": None,
    "home_lng": None,
    "home_address": "",
    "sync_radius_km": 25,
    "auto_sync_enabled": False,
    "favorite_priority_enabled": True,
    "favorite_item_tolerance_nis": 2.5,
    "favorite_basket_tolerance_nis": 10.0,
}
