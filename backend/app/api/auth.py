"""Optional FAMILY_ACCESS_PIN guard middleware and PIN verification endpoint."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.config import get_config

PIN_COOKIE_NAME = "smpt_family_pin"
PIN_COOKIE_MAX_AGE = 30 * 24 * 3600  # 30 days
_PIN_SIGNING_MESSAGE = b"smpt:family_pin:v1"

EXEMPT_API_PATHS: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/auth/pin",
        "/api/sync/scheduled",
    }
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PinVerifyRequest(BaseModel):
    pin: str = Field(..., min_length=1)


def is_pin_required() -> bool:
    """Return True iff FAMILY_ACCESS_PIN is configured to a non-empty value."""
    return bool(get_config().family_access_pin)


def sign_pin_token(pin: str) -> str:
    """Derive a deterministic HMAC-SHA256 cookie token bound to the configured PIN."""
    return hmac.new(
        pin.encode("utf-8"),
        _PIN_SIGNING_MESSAGE,
        hashlib.sha256,
    ).hexdigest()


def verify_pin_cookie(cookie_value: str | None, expected_pin: str) -> bool:
    """Constant-time verification of the signed HttpOnly PIN cookie."""
    if not cookie_value or not expected_pin:
        return False
    expected_token = sign_pin_token(expected_pin)
    return hmac.compare_digest(cookie_value.encode("utf-8"), expected_token.encode("utf-8"))


def is_request_pin_authenticated(request: Request) -> bool:
    """Return True if PIN auth is disabled or the request carries a valid PIN cookie."""
    expected_pin = get_config().family_access_pin
    if not expected_pin:
        return True
    cookie_val = request.cookies.get(PIN_COOKIE_NAME)
    return verify_pin_cookie(cookie_val, expected_pin)


def _is_secure_request(request: Request) -> bool:
    cfg = get_config()
    if cfg.is_production:
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "").lower()
    return request.url.scheme == "https" or forwarded_proto == "https"


class FamilyPinMiddleware(BaseHTTPMiddleware):
    """Enforce optional FAMILY_ACCESS_PIN across /api/* except explicitly exempt routes."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        path = request.url.path.rstrip("/") or "/"
        if (
            request.method.upper() != "OPTIONS"
            and path.startswith("/api/")
            and path not in EXEMPT_API_PATHS
            and is_pin_required()
            and not is_request_pin_authenticated(request)
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "PIN required"},
            )
        return await call_next(request)


@router.post("/pin")
def verify_pin(payload: PinVerifyRequest, request: Request, response: Response) -> dict[str, bool]:
    """Validate optional family access PIN and set a signed HttpOnly cookie."""
    expected_pin = get_config().family_access_pin
    if not expected_pin:
        return {"authenticated": True, "pin_required": False}

    if not hmac.compare_digest(payload.pin.encode("utf-8"), expected_pin.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid PIN")

    token = sign_pin_token(expected_pin)
    response.set_cookie(
        key=PIN_COOKIE_NAME,
        value=token,
        max_age=PIN_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_is_secure_request(request),
        path="/",
    )
    return {"authenticated": True, "pin_required": True}
