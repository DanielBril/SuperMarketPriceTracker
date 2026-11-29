"""Hot promotions engine: branch deals & top promo branches ranking."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Any

from psycopg import Connection

from app.api.settings import load_app_settings
from app.ingestion.xml_parser import normalize_hebrew_text
from app.services.geo import bounding_box, haversine_km
from app.services.pricing import PromoRecord, compute_promo_unit_price, quantize_nis

MIN_VALID_DISCOUNT_PCT = Decimal("5.0")
MAX_VALID_DISCOUNT_PCT = Decimal("85.0")
HOT_DEAL_THRESHOLD_PCT = Decimal("20.0")
VALID_SORTS = frozenset({"discount_pct", "savings_nis", "price"})


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if isinstance(dt, datetime) else None


def _evaluate_promo_row(
    row: dict[str, Any],
    median_prices: dict[str, Decimal],
) -> dict[str, Any] | None:
    """Compute real promo unit price, savings, and discount_pct; filter <5% / >85% / invalid."""
    item_code = str(row["item_code"])
    reg_raw = row.get("regular_price")
    regular_price = Decimal(str(reg_raw)) if reg_raw is not None else Decimal(0)
    if regular_price <= 0:
        regular_price = median_prices.get(item_code, Decimal(0))
    if regular_price <= 0:
        return None

    promo = PromoRecord(
        promotion_id=str(row["promotion_id"]),
        description=row["description"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        min_qty=Decimal(str(row["min_qty"])) if row["min_qty"] is not None else None,
        max_qty=Decimal(str(row["max_qty"])) if row["max_qty"] is not None else None,
        discounted_price=Decimal(str(row["discounted_price"])) if row["discounted_price"] is not None else None,
        discount_rate=Decimal(str(row["discount_rate"])) if row["discount_rate"] is not None else None,
        reward_type=int(row["reward_type"]) if row["reward_type"] is not None else None,
        club_only=bool(row["club_only"]),
        min_purchase_amount=(
            Decimal(str(row["min_purchase_amount"])) if row["min_purchase_amount"] is not None else None
        ),
    )

    promo_unit = compute_promo_unit_price(regular_price, promo)
    if promo_unit is None or promo_unit <= 0 or promo_unit >= regular_price:
        return None

    savings = quantize_nis(regular_price - promo_unit)
    discount_pct = ((regular_price - promo_unit) / regular_price * Decimal(100)).quantize(Decimal("0.1"))
    if discount_pct < MIN_VALID_DISCOUNT_PCT or discount_pct > MAX_VALID_DISCOUNT_PCT:
        return None

    return {
        "promotion_id": promo.promotion_id,
        "item_code": item_code,
        "product_name": str(row.get("product_name") or item_code),
        "regular_price": float(quantize_nis(regular_price)),
        "promo_unit_price": float(promo_unit),
        "discount_pct": float(discount_pct),
        "savings_nis": float(savings),
        "description": row["description"] or "",
        "min_qty": float(promo.min_qty) if promo.min_qty is not None else None,
        "max_qty": float(promo.max_qty) if promo.max_qty is not None else None,
        "club_only": promo.club_only,
        "start_date": _iso(row["start_date"]),
        "end_date": _iso(row["end_date"]),
    }


def _fetch_median_prices(conn: Connection[Any], item_codes: list[str]) -> dict[str, Decimal]:
    if not item_codes:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                item_code,
                PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price) AS median_price
            FROM public.store_prices
            WHERE item_code = ANY(%s::text[]) AND price > 0
            GROUP BY item_code
            """,
            (item_codes,),
        )
        return {
            str(r["item_code"]): Decimal(str(r["median_price"]))
            for r in cur.fetchall()
            if r["median_price"] is not None
        }


def get_branch_promotions(
    conn: Connection[Any],
    store_db_id: int,
    *,
    q: str | None = None,
    sort: str = "discount_pct",
    include_club: bool = True,
    limit: int = 100,
) -> dict[str, Any]:
    """Return active, noise-filtered hot promotions for a specific branch."""
    if sort not in VALID_SORTS:
        raise ValueError(f"Invalid sort option: {sort}")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id AS store_db_id,
                c.name_he AS chain_name,
                s.name AS store_name,
                s.city,
                s.address,
                COALESCE(pref.status, 'normal') AS pref_status
            FROM public.stores s
            JOIN public.chains c ON c.id = s.chain_db_id
            LEFT JOIN public.store_preferences pref
              ON pref.chain_id = c.chain_id
             AND pref.sub_chain_id = s.sub_chain_id
             AND pref.store_id = s.store_id
            WHERE s.id = %s
            """,
            (store_db_id,),
        )
        store_row = cur.fetchone()
        if store_row is None:
            raise KeyError(f"Store {store_db_id} not found")

        club_clause = "" if include_club else "AND p.club_only = FALSE"
        cur.execute(
            f"""
            SELECT
                p.promotion_id,
                pi.item_code,
                COALESCE(sp.item_name_in_store, pr.canonical_name) AS product_name,
                pr.normalized_text,
                sp.price AS regular_price,
                p.description,
                p.start_date,
                p.end_date,
                COALESCE(pi.min_qty, p.min_qty) AS min_qty,
                COALESCE(pi.max_qty, p.max_qty) AS max_qty,
                COALESCE(pi.discounted_price, p.discounted_price) AS discounted_price,
                COALESCE(pi.discount_rate, p.discount_rate) AS discount_rate,
                COALESCE(pi.reward_type, p.reward_type) AS reward_type,
                p.club_only,
                COALESCE(pi.min_purchase_amount, p.min_purchase_amount) AS min_purchase_amount
            FROM public.promotions p
            JOIN public.promotion_items pi ON pi.promotion_db_id = p.id
            LEFT JOIN public.store_prices sp
              ON sp.store_db_id = p.store_db_id AND sp.item_code = pi.item_code
            LEFT JOIN public.products pr ON pr.item_code = pi.item_code
            WHERE p.store_db_id = %s
              AND (p.start_date IS NULL OR p.start_date <= NOW())
              AND (p.end_date IS NULL OR p.end_date >= NOW())
              {club_clause}
            """,
            (store_db_id,),
        )
        raw_rows = cur.fetchall()

    missing_price_codes = list(
        {str(r["item_code"]) for r in raw_rows if r["regular_price"] is None or Decimal(str(r["regular_price"])) <= 0}
    )
    median_prices = _fetch_median_prices(conn, missing_price_codes)

    norm_q = normalize_hebrew_text(q) if q else ""
    tokens = [t for t in norm_q.split() if t]

    best_by_item: dict[str, dict[str, Any]] = {}
    for row in raw_rows:
        if tokens:
            haystack = normalize_hebrew_text(
                f"{row.get('product_name') or ''} {row.get('normalized_text') or ''} {row.get('description') or ''}"
            )
            if not all(t in haystack for t in tokens):
                continue

        deal = _evaluate_promo_row(row, median_prices)
        if deal is None:
            continue

        code = deal["item_code"]
        prev = best_by_item.get(code)
        if prev is None or deal["discount_pct"] > prev["discount_pct"]:
            best_by_item[code] = deal

    deals = list(best_by_item.values())
    if sort == "discount_pct":
        deals.sort(key=lambda d: (-d["discount_pct"], -d["savings_nis"], d["promo_unit_price"]))
    elif sort == "savings_nis":
        deals.sort(key=lambda d: (-d["savings_nis"], -d["discount_pct"], d["promo_unit_price"]))
    else:
        deals.sort(key=lambda d: (d["promo_unit_price"], -d["discount_pct"]))

    return {
        "store": {
            "store_db_id": int(store_row["store_db_id"]),
            "chain_name": str(store_row["chain_name"]),
            "store_name": str(store_row["store_name"]),
            "city": store_row["city"],
            "address": store_row["address"],
            "is_favorite": store_row["pref_status"] == "favorite",
            "is_blacklisted": store_row["pref_status"] == "blacklisted",
        },
        "total": len(deals),
        "promotions": deals[: max(1, limit)],
    }


def compute_branch_promo_score(
    deals: list[dict[str, Any]],
    *,
    is_favorite: bool,
    favorite_priority_enabled: bool,
) -> tuple[float, int, float, list[dict[str, Any]]]:
    """Pure scoring helper: returns (promo_score, hot_promos_count, avg_discount_pct, top_4_deals)."""
    if not deals:
        return 0.0, 0, 0.0, []

    ranked = sorted(deals, key=lambda d: (-d["discount_pct"], -d["savings_nis"], d["promo_unit_price"]))
    hot_count = sum(1 for d in ranked if d["discount_pct"] >= float(HOT_DEAL_THRESHOLD_PCT))
    top20 = ranked[:20]
    avg_discount = round(sum(d["discount_pct"] for d in top20) / len(top20), 1)
    fav_bonus = 5.0 if (is_favorite and favorite_priority_enabled) else 0.0
    promo_score = round(avg_discount + min(hot_count, 50) * 0.5 + fav_bonus, 2)
    return promo_score, hot_count, avg_discount, ranked[:4]


def get_top_promo_branches(
    conn: Connection[Any],
    *,
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = None,
    include_club: bool = True,
    limit: int = 30,
) -> dict[str, Any]:
    """Rank non-blacklisted branches in radius by promo_score with Top 4 preview deals."""
    settings = load_app_settings(conn)
    fav_priority_enabled = bool(settings.get("favorite_priority_enabled", True))

    geo_clause = ""
    params: list[Any] = []
    if lat is not None and lng is not None and radius_km is not None:
        min_lat, max_lat, min_lng, max_lng = bounding_box(lat, lng, radius_km)
        geo_clause = "AND s.lat BETWEEN %s AND %s AND s.lng BETWEEN %s AND %s"
        params.extend([min_lat, max_lat, min_lng, max_lng])

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT
                s.id AS store_db_id,
                COALESCE(c.chain_id, '') AS chain_id,
                c.name_he AS chain_name,
                s.name AS store_name,
                s.city,
                s.address,
                s.lat,
                s.lng,
                COALESCE(pref.status, 'normal') AS pref_status
            FROM public.stores s
            JOIN public.chains c ON c.id = s.chain_db_id
            LEFT JOIN public.store_preferences pref
              ON pref.chain_id = c.chain_id
             AND pref.sub_chain_id = s.sub_chain_id
             AND pref.store_id = s.store_id
            WHERE c.enabled = TRUE
              AND COALESCE(pref.status, 'normal') <> 'blacklisted'
              {geo_clause}
            """,
            params,
        )
        store_rows = cur.fetchall()

    candidate_stores: dict[int, dict[str, Any]] = {}
    for row in store_rows:
        st_lat = float(row["lat"]) if row["lat"] is not None else None
        st_lng = float(row["lng"]) if row["lng"] is not None else None
        dist: float | None = None
        if lat is not None and lng is not None and st_lat is not None and st_lng is not None:
            dist = round(haversine_km(lat, lng, st_lat, st_lng), 2)
            if radius_km is not None and dist > radius_km:
                continue
        elif radius_km is not None and lat is not None and lng is not None:
            continue

        sid = int(row["store_db_id"])
        candidate_stores[sid] = {
            "store_db_id": sid,
            "chain_id": str(row["chain_id"]),
            "chain_name": str(row["chain_name"]),
            "store_name": str(row["store_name"]),
            "city": row["city"],
            "address": row["address"],
            "lat": st_lat,
            "lng": st_lng,
            "distance_km": dist,
            "is_favorite": row["pref_status"] == "favorite",
        }

    if not candidate_stores:
        return {"branches": []}

    club_clause = "" if include_club else "AND p.club_only = FALSE"
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT
                p.store_db_id,
                p.promotion_id,
                pi.item_code,
                COALESCE(sp.item_name_in_store, pr.canonical_name) AS product_name,
                sp.price AS regular_price,
                p.description,
                p.start_date,
                p.end_date,
                COALESCE(pi.min_qty, p.min_qty) AS min_qty,
                COALESCE(pi.max_qty, p.max_qty) AS max_qty,
                COALESCE(pi.discounted_price, p.discounted_price) AS discounted_price,
                COALESCE(pi.discount_rate, p.discount_rate) AS discount_rate,
                COALESCE(pi.reward_type, p.reward_type) AS reward_type,
                p.club_only,
                COALESCE(pi.min_purchase_amount, p.min_purchase_amount) AS min_purchase_amount
            FROM public.promotions p
            JOIN public.promotion_items pi ON pi.promotion_db_id = p.id
            LEFT JOIN public.store_prices sp
              ON sp.store_db_id = p.store_db_id AND sp.item_code = pi.item_code
            LEFT JOIN public.products pr ON pr.item_code = pi.item_code
            WHERE p.store_db_id = ANY(%s::bigint[])
              AND (p.start_date IS NULL OR p.start_date <= NOW())
              AND (p.end_date IS NULL OR p.end_date >= NOW())
              {club_clause}
            """,
            (list(candidate_stores.keys()),),
        )
        promo_rows = cur.fetchall()

    missing_codes = list(
        {str(r["item_code"]) for r in promo_rows if r["regular_price"] is None or Decimal(str(r["regular_price"])) <= 0}
    )
    median_prices = _fetch_median_prices(conn, missing_codes)

    deals_by_store_item: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in promo_rows:
        deal = _evaluate_promo_row(row, median_prices)
        if deal is None:
            continue
        sid = int(row["store_db_id"])
        code = deal["item_code"]
        prev = deals_by_store_item[sid].get(code)
        if prev is None or deal["discount_pct"] > prev["discount_pct"]:
            deals_by_store_item[sid][code] = deal

    branches: list[dict[str, Any]] = []
    for sid, item_map in deals_by_store_item.items():
        deals = list(item_map.values())
        if not deals:
            continue
        st = candidate_stores[sid]
        promo_score, hot_count, avg_disc, top4 = compute_branch_promo_score(
            deals,
            is_favorite=st["is_favorite"],
            favorite_priority_enabled=fav_priority_enabled,
        )
        branches.append(
            {
                **st,
                "promo_score": promo_score,
                "hot_promos_count": hot_count,
                "avg_discount_pct": avg_disc,
                "top_promos": top4,
            }
        )

    branches.sort(
        key=lambda b: (
            -b["promo_score"],
            -b["hot_promos_count"],
            b["distance_km"] if b["distance_km"] is not None else 999999.0,
            b["store_db_id"],
        )
    )
    return {"branches": branches[:limit]}
