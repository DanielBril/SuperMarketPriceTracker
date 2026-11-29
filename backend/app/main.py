"""FastAPI application entrypoint (app.main:app) for SuperMarketPriceTracker."""

from __future__ import annotations

import logging
import math
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

# CRITICAL for Vercel Read-Only FS (/var/task):
# il_supermarket_scarper.utils.core.logger.build_logger() opens FileHandler("logging.log")
# in CWD ONLY `if not logging.getLogger("Logger").handlers:`. Pre-attaching a stdout
# StreamHandler prevents OSError [Errno 30] Read-only file system at import time.
_il_scraper_logger = logging.getLogger("Logger")
if not _il_scraper_logger.handlers:
    _il_scraper_logger.setLevel(logging.WARNING)
    _il_scraper_logger.addHandler(logging.StreamHandler(sys.stdout))

import psycopg
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.auth import (
    FamilyPinMiddleware,
    is_pin_required,
    is_request_pin_authenticated,
)
from app.api.auth import router as auth_router
from app.api.chains import router as chains_router
from app.api.geo import router as geo_router
from app.api.products import router as products_router
from app.api.promotions import router as promotions_router
from app.api.settings import router as settings_router
from app.api.settings import set_address_resolver
from app.api.shopping_list import router as shopping_list_router
from app.api.stores import router as stores_router
from app.api.sync import router as sync_router
from app.config import get_config
from app.db.connection import close_pool, get_connection, init_pool
from app.ingestion.geocoder import resolve_address_for_settings

logger = logging.getLogger(__name__)
set_address_resolver(resolve_address_for_settings)


def _sanitize_validation_value(value: Any) -> Any:
    """Recursively sanitize non-finite floats, bytes, and exceptions for JSON-safe 422 responses."""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return str(value)
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, BaseException):
        return str(value)
    if isinstance(value, dict):
        return {k: _sanitize_validation_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_validation_value(item) for item in value]
    return value


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize PostgreSQL connection pool on startup and close it gracefully on shutdown."""
    cfg = get_config()
    if cfg.database_url:
        try:
            init_pool(cfg.database_url, explicit_sslmode=cfg.database_sslmode)
        except (psycopg.Error, OSError, RuntimeError) as exc:
            logger.warning("Deferred DB pool initialization (%s)", type(exc).__name__)
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="SuperMarketPriceTracker API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Return a clean HTTP 422 even when raw JSON contains NaN/Infinity/-Infinity."""
    sanitized = jsonable_encoder(_sanitize_validation_value(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": sanitized})


app.add_middleware(FamilyPinMiddleware)

app.include_router(auth_router)
app.include_router(chains_router)
app.include_router(settings_router)
app.include_router(sync_router)
app.include_router(geo_router)
app.include_router(stores_router)
app.include_router(products_router)
app.include_router(promotions_router)
app.include_router(shopping_list_router)


@app.get("/api/health")
def health_check(request: Request) -> Any:
    """Verify live database connectivity, table row counts, last sync timestamp, and PIN state."""
    pin_required = is_pin_required()
    pin_authenticated = is_request_pin_authenticated(request)

    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            cur.fetchone()

            cur.execute(
                """
                SELECT
                    (SELECT COUNT(*)::INT FROM public.chains) AS chains,
                    (SELECT COUNT(*)::INT FROM public.stores) AS stores,
                    (SELECT COUNT(*)::INT FROM public.products) AS products,
                    (SELECT COUNT(*)::INT FROM public.store_prices) AS store_prices,
                    (
                        SELECT COUNT(*)::INT
                        FROM public.promotions
                        WHERE (start_date IS NULL OR start_date <= NOW())
                          AND (end_date IS NULL OR end_date >= NOW())
                    ) AS active_promos,
                    GREATEST(
                        (
                            SELECT MAX(finished_at)
                            FROM public.sync_runs
                            WHERE status IN ('completed', 'partial')
                        ),
                        (
                            SELECT MAX(last_synced_at)
                            FROM public.chains
                        )
                    ) AS last_synced_at
                """
            )
            row = cur.fetchone()
    except (psycopg.Error, OSError, RuntimeError) as exc:
        logger.error("Health check database failure: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "db_connected": False,
                "pin_required": pin_required,
                "pin_authenticated": pin_authenticated,
                "stats": {
                    "chains": 0,
                    "stores": 0,
                    "products": 0,
                    "store_prices": 0,
                    "active_promos": 0,
                },
                "last_synced_at": None,
            },
        )

    last_synced = row["last_synced_at"]
    if isinstance(last_synced, datetime):
        last_synced = last_synced.isoformat()

    return {
        "status": "ok",
        "db_connected": True,
        "pin_required": pin_required,
        "pin_authenticated": pin_authenticated,
        "stats": {
            "chains": int(row["chains"]),
            "stores": int(row["stores"]),
            "products": int(row["products"]),
            "store_prices": int(row["store_prices"]),
            "active_promos": int(row["active_promos"]),
        },
        "last_synced_at": last_synced,
    }
