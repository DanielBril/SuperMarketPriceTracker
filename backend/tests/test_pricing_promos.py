"""Unit tests for effective promotion pricing engine and geospatial math."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.services.geo import bounding_box, haversine_km
from app.services.pricing import (
    PromoRecord,
    compute_effective_price,
    compute_promo_unit_price,
)


def _promo(**overrides) -> PromoRecord:
    now = datetime.now(UTC)
    defaults = {
        "promotion_id": "P1",
        "description": "מבצע",
        "start_date": now - timedelta(days=1),
        "end_date": now + timedelta(days=5),
        "min_qty": None,
        "max_qty": None,
        "discounted_price": None,
        "discount_rate": None,
        "reward_type": 1,
        "club_only": False,
        "min_purchase_amount": None,
    }
    defaults.update(overrides)
    return PromoRecord(**defaults)


def test_direct_unit_discount_and_max_qty() -> None:
    p = _promo(discounted_price=Decimal("8.90"), max_qty=Decimal(2), description="ב-8.90 ₪ עד 2 יח'")
    res = compute_effective_price(Decimal("12.00"), Decimal(3), [p])
    # 2 units at 8.90 + 1 unit at 12.00 = 29.80
    assert res.regular_total == Decimal("36.00")
    assert res.effective_total == Decimal("29.80")
    assert res.applied_promo is not None
    assert res.applied_promo["promotion_id"] == "P1"


def test_bundle_promo_below_min_qty_gives_tip_and_above_uses_floor_mod() -> None:
    bundle = _promo(
        promotion_id="B2_20",
        description="2 ב-20 ₪",
        min_qty=Decimal(2),
        discounted_price=Decimal("20.00"),
    )
    # qty = 1 -> regular price + informational tip
    res1 = compute_effective_price(Decimal("12.00"), Decimal(1), [bundle])
    assert res1.effective_total == Decimal("12.00")
    assert res1.applied_promo is None
    assert len(res1.available_promos) == 1
    assert res1.available_promos[0]["tip"] is not None
    assert "2 ב-20" in res1.available_promos[0]["tip"]

    # qty = 5 -> 2 bundles (40) + 1 remainder (12) = 52.00 (unit 10.40)
    res5 = compute_effective_price(Decimal("12.00"), Decimal(5), [bundle])
    assert res5.regular_total == Decimal("60.00")
    assert res5.effective_total == Decimal("52.00")
    assert res5.effective_unit_price == Decimal("10.40")
    assert res5.applied_promo is not None


def test_percentage_discount_and_club_only_filter() -> None:
    club_promo = _promo(
        promotion_id="CLUB30",
        description="30% לחברי מועדון",
        discount_rate=Decimal("30.00"),
        club_only=True,
    )
    open_promo = _promo(
        promotion_id="OPEN10",
        description="10% לכולם",
        discount_rate=Decimal("10.00"),
        club_only=False,
    )

    with_club = compute_effective_price(Decimal("20.00"), Decimal(1), [club_promo, open_promo], include_club=True)
    assert with_club.effective_total == Decimal("14.00")
    assert with_club.applied_promo["promotion_id"] == "CLUB30"

    no_club = compute_effective_price(Decimal("20.00"), Decimal(1), [club_promo, open_promo], include_club=False)
    assert no_club.effective_total == Decimal("18.00")
    assert no_club.applied_promo["promotion_id"] == "OPEN10"


def test_expired_and_future_promos_ignored() -> None:
    now = datetime.now(UTC)
    expired = _promo(
        promotion_id="EXP",
        discounted_price=Decimal("5.00"),
        end_date=now - timedelta(hours=1),
    )
    future = _promo(
        promotion_id="FUT",
        discounted_price=Decimal("5.00"),
        start_date=now + timedelta(days=1),
        end_date=now + timedelta(days=5),
    )
    res = compute_effective_price(Decimal("10.00"), Decimal(1), [expired, future], now=now)
    assert res.effective_total == Decimal("10.00")
    assert res.applied_promo is None
    assert res.available_promos == []


def test_compute_promo_unit_price_handles_bundle_and_pct() -> None:
    bundle = _promo(min_qty=Decimal(2), discounted_price=Decimal("15.00"))
    assert compute_promo_unit_price(Decimal("10.00"), bundle) == Decimal("7.50")

    pct = _promo(discount_rate=Decimal("25.00"))
    assert compute_promo_unit_price(Decimal("20.00"), pct) == Decimal("15.00")


def test_haversine_and_bounding_box_edge_cases() -> None:
    # Identical points -> exactly 0.0, never NaN/ValueError
    assert haversine_km(32.0853, 34.7818, 32.0853, 34.7818) == 0.0

    # Tel Aviv -> Jerusalem ~54 km
    dist = haversine_km(32.0853, 34.7818, 31.7683, 35.2137)
    assert 50.0 < dist < 58.0

    min_lat, max_lat, min_lng, max_lng = bounding_box(32.0853, 34.7818, 15.0)
    assert min_lat < 32.0853 < max_lat
    assert min_lng < 34.7818 < max_lng
    assert pytest.approx(haversine_km(32.0853, 34.7818, max_lat, 34.7818), abs=0.5) == 15.0
