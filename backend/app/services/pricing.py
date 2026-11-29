"""Effective promotion pricing engine using exact Decimal arithmetic."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

TWO_PLACES = Decimal("0.01")
HUNDRED = Decimal(100)


def quantize_nis(amount: Decimal) -> Decimal:
    return amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class PromoRecord:
    promotion_id: str
    description: str | None
    start_date: datetime | None
    end_date: datetime | None
    min_qty: Decimal | None
    max_qty: Decimal | None
    discounted_price: Decimal | None
    discount_rate: Decimal | None
    reward_type: int | None
    club_only: bool
    min_purchase_amount: Decimal | None = None


@dataclass(slots=True)
class EffectivePriceResult:
    regular_total: Decimal
    effective_total: Decimal
    effective_unit_price: Decimal
    applied_promo: dict[str, Any] | None = None
    available_promos: list[dict[str, Any]] = field(default_factory=list)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if isinstance(dt, datetime) else None


def is_promo_active(promo: PromoRecord, now: datetime) -> bool:
    if promo.start_date is not None:
        start = promo.start_date if promo.start_date.tzinfo else promo.start_date.replace(tzinfo=UTC)
        if start > now:
            return False
    if promo.end_date is not None:
        end = promo.end_date if promo.end_date.tzinfo else promo.end_date.replace(tzinfo=UTC)
        if end < now:
            return False
    return True


def _build_promo_summary(promo: PromoRecord, *, tip: str | None = None) -> dict[str, Any]:
    desc = (promo.description or "").strip()
    if not desc:
        if promo.min_qty and promo.min_qty > 1 and promo.discounted_price:
            qty_label = int(promo.min_qty) if promo.min_qty == int(promo.min_qty) else float(promo.min_qty)
            desc = f"{qty_label} ב-{quantize_nis(promo.discounted_price)} ₪"
        elif promo.discount_rate:
            desc = f"{promo.discount_rate}% הנחה"
        elif promo.discounted_price:
            desc = f"ב-{quantize_nis(promo.discounted_price)} ₪"
        else:
            desc = "מבצע פעיל"

    return {
        "promotion_id": promo.promotion_id,
        "description": desc,
        "tip": tip,
        "min_qty": float(promo.min_qty) if promo.min_qty is not None else None,
        "max_qty": float(promo.max_qty) if promo.max_qty is not None else None,
        "discounted_price": float(quantize_nis(promo.discounted_price)) if promo.discounted_price is not None else None,
        "discount_rate": float(promo.discount_rate) if promo.discount_rate is not None else None,
        "club_only": promo.club_only,
        "end_date": _iso(promo.end_date),
    }


def compute_promo_unit_price(regular_price: Decimal, promo: PromoRecord) -> Decimal | None:
    """Compute effective discounted unit price for Hot Promotions ranking."""
    if regular_price <= 0:
        return None

    candidates: list[Decimal] = []
    min_qty = promo.min_qty

    if promo.discounted_price is not None and promo.discounted_price > 0:
        if min_qty is not None and min_qty > 1:
            # Bundle price (e.g., 2 for 20 NIS -> 10 NIS/unit)
            unit_from_bundle = promo.discounted_price / min_qty
            if unit_from_bundle < regular_price:
                candidates.append(unit_from_bundle)
            elif promo.discounted_price < regular_price:
                # Some Israeli portals store unit discounted_price even with min_qty > 1
                candidates.append(promo.discounted_price)
        elif promo.discounted_price < regular_price:
            candidates.append(promo.discounted_price)

    if promo.discount_rate is not None and Decimal(0) < promo.discount_rate <= HUNDRED:
        unit_from_pct = regular_price * (Decimal(1) - promo.discount_rate / HUNDRED)
        if unit_from_pct > 0 and unit_from_pct < regular_price:
            candidates.append(unit_from_pct)

    if not candidates:
        return None
    return quantize_nis(min(candidates))


def compute_effective_price(
    regular_price: Decimal,
    quantity: Decimal,
    promos: list[PromoRecord],
    *,
    include_club: bool = True,
    now: datetime | None = None,
) -> EffectivePriceResult:
    """Compute the strictly lowest effective total price for (regular_price, quantity, active promos)."""
    if quantity <= 0:
        raise ValueError("Quantity must be positive")

    ref_now = now or datetime.now(UTC)
    regular_total = quantize_nis(regular_price * quantity)
    best_total = regular_total
    best_promo: dict[str, Any] | None = None
    available_promos: list[dict[str, Any]] = []

    for promo in promos:
        if not is_promo_active(promo, ref_now):
            continue
        if promo.club_only and not include_club:
            continue

        min_qty = promo.min_qty if promo.min_qty is not None and promo.min_qty > 0 else Decimal(1)
        max_qty = promo.max_qty if promo.max_qty is not None and promo.max_qty > 0 else None

        candidate_totals: list[Decimal] = []
        informational_tip: str | None = None

        # 1. Direct unit or bundle discounted_price
        if promo.discounted_price is not None and promo.discounted_price > 0:
            if min_qty <= 1:
                if promo.discounted_price < regular_price:
                    # Guard against bogus >85% compensation coupons on single-unit items
                    unit_disc_pct = (regular_price - promo.discounted_price) / regular_price * HUNDRED
                    if unit_disc_pct <= Decimal("85.0"):
                        applicable = min(quantity, max_qty) if max_qty is not None else quantity
                        rem = quantity - applicable
                        candidate_totals.append(
                            quantize_nis(applicable * promo.discounted_price + rem * regular_price)
                        )
            else:
                if quantity >= min_qty:
                    applicable = min(quantity, max_qty) if max_qty is not None else quantity
                    bundles = int(applicable // min_qty)
                    if bundles > 0:
                        rem = quantity - (Decimal(bundles) * min_qty)
                        bundle_total = quantize_nis(
                            Decimal(bundles) * promo.discounted_price + rem * regular_price
                        )
                        if bundle_total > 0 and bundle_total < regular_total:
                            candidate_totals.append(bundle_total)
                else:
                    summary_desc = (promo.description or "").strip()
                    if not summary_desc:
                        qty_label = int(min_qty) if min_qty == int(min_qty) else float(min_qty)
                        summary_desc = f"{qty_label} ב-{quantize_nis(promo.discounted_price)} ₪"
                    informational_tip = f"טיפ: במבצע {summary_desc}"

        # 2. Percentage discount (discount_rate; ignore >85% cashier compensation coupons)
        if promo.discount_rate is not None and Decimal(0) < promo.discount_rate <= Decimal("85.0"):
            if quantity >= min_qty:
                applicable = min(quantity, max_qty) if max_qty is not None else quantity
                rem = quantity - applicable
                pct_total = quantize_nis(
                    applicable * regular_price * (Decimal(1) - promo.discount_rate / HUNDRED)
                    + rem * regular_price
                )
                if pct_total > 0 and pct_total < regular_total:
                    candidate_totals.append(pct_total)
            elif informational_tip is None:
                summary_desc = (promo.description or f"{promo.discount_rate}% הנחה").strip()
                informational_tip = f"טיפ: במבצע {summary_desc}"

        summary = _build_promo_summary(promo, tip=informational_tip)
        if candidate_totals or informational_tip:
            available_promos.append(summary)

        if candidate_totals:
            promo_best = min(candidate_totals)
            if promo_best < best_total:
                best_total = promo_best
                best_promo = summary

    unit_eff = quantize_nis(best_total / quantity)
    return EffectivePriceResult(
        regular_total=regular_total,
        effective_total=best_total,
        effective_unit_price=unit_eff,
        applied_promo=best_promo,
        available_promos=available_promos,
    )
