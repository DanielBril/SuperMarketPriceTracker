"""Fast pg_trgm Hebrew product autocomplete and single-product price comparison."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from psycopg import Connection

from app.api.settings import load_app_settings
from app.ingestion.xml_parser import normalize_hebrew_text
from app.services.geo import bounding_box, haversine_km
from app.services.pricing import PromoRecord, compute_effective_price, quantize_nis


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if isinstance(dt, datetime) else None


def suggest_products(conn: Connection[Any], q: str, limit: int = 10) -> list[dict[str, Any]]:
    """Fast Hebrew autocomplete via normalized_text + pg_trgm GIN index."""
    raw = (q or "").strip()
    if not raw:
        return []

    norm_q = normalize_hebrew_text(raw)
    tokens = [tok for tok in norm_q.split() if tok]
    if not tokens and not raw.isdigit():
        return []

    token_clauses: list[str] = []
    params: list[Any] = [raw, norm_q]

    if tokens:
        for tok in tokens:
            token_clauses.append("p.normalized_text ILIKE %s")
            params.append(f"%{tok}%")
        match_expr = f"(p.item_code = %s OR ({' AND '.join(token_clauses)}))"
        params.insert(2, raw)
    else:
        match_expr = "(p.item_code = %s OR p.item_code ILIKE %s)"
        params.extend([raw, f"{raw}%"])

    sql = f"""
        WITH matched AS (
            SELECT
                p.item_code,
                p.canonical_name,
                p.manufacturer,
                p.quantity,
                p.unit_of_measure,
                p.is_weighted,
                p.image_url,
                p.normalized_text,
                CASE
                    WHEN p.item_code = %s THEN 2.0
                    ELSE extensions.similarity(p.normalized_text, %s)
                END AS sim_score
            FROM public.products p
            WHERE {match_expr}
            ORDER BY sim_score DESC, LENGTH(p.canonical_name) ASC
            LIMIT %s
        )
        SELECT
            m.item_code,
            m.canonical_name,
            m.manufacturer,
            m.quantity,
            m.unit_of_measure,
            m.is_weighted,
            m.image_url,
            MIN(sp.price) AS min_price,
            MAX(sp.price) AS max_price,
            COUNT(DISTINCT sp.store_db_id)::INT AS store_count,
            m.sim_score
        FROM matched m
        LEFT JOIN public.store_prices sp ON sp.item_code = m.item_code
        LEFT JOIN public.stores s ON s.id = sp.store_db_id
        LEFT JOIN public.chains c ON c.id = s.chain_db_id
        LEFT JOIN public.store_preferences pref
          ON pref.chain_id = c.chain_id
         AND pref.sub_chain_id = s.sub_chain_id
         AND pref.store_id = s.store_id
        WHERE sp.store_db_id IS NULL
           OR (c.enabled = TRUE AND COALESCE(pref.status, 'normal') <> 'blacklisted')
        GROUP BY
            m.item_code, m.canonical_name, m.manufacturer,
            m.quantity, m.unit_of_measure, m.is_weighted, m.image_url, m.sim_score
        ORDER BY
            (m.item_code = %s) DESC,
            (COUNT(DISTINCT sp.store_db_id) > 0) DESC,
            (m.sim_score * (1.0 + 0.4 * LN(COUNT(DISTINCT sp.store_db_id) + 1.0))) DESC,
            store_count DESC,
            m.canonical_name ASC
        LIMIT %s
    """
    params.extend([max(limit * 12, 120), raw, limit])

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

        # Fuzzy trigram fallback if strict AND-token match returned 0 rows
        if not rows and norm_q and len(norm_q) >= 2:
            cur.execute(
                """
                WITH matched AS (
                    SELECT
                        p.item_code,
                        p.canonical_name,
                        p.manufacturer,
                        p.quantity,
                        p.unit_of_measure,
                        p.is_weighted,
                        p.image_url,
                        extensions.similarity(p.normalized_text, %s) AS sim_score
                    FROM public.products p
                    WHERE extensions.similarity(p.normalized_text, %s) > 0.2
                    ORDER BY sim_score DESC
                    LIMIT %s
                )
                SELECT
                    m.item_code,
                    m.canonical_name,
                    m.manufacturer,
                    m.quantity,
                    m.unit_of_measure,
                    m.is_weighted,
                    m.image_url,
                    MIN(sp.price) AS min_price,
                    MAX(sp.price) AS max_price,
                    COUNT(DISTINCT sp.store_db_id)::INT AS store_count,
                    m.sim_score
                FROM matched m
                LEFT JOIN public.store_prices sp ON sp.item_code = m.item_code
                LEFT JOIN public.stores s ON s.id = sp.store_db_id
                LEFT JOIN public.chains c ON c.id = s.chain_db_id
                LEFT JOIN public.store_preferences pref
                  ON pref.chain_id = c.chain_id
                 AND pref.sub_chain_id = s.sub_chain_id
                 AND pref.store_id = s.store_id
                WHERE sp.store_db_id IS NULL
                   OR (c.enabled = TRUE AND COALESCE(pref.status, 'normal') <> 'blacklisted')
                GROUP BY
                    m.item_code, m.canonical_name, m.manufacturer,
                    m.quantity, m.unit_of_measure, m.is_weighted, m.image_url, m.sim_score
                ORDER BY (COUNT(DISTINCT sp.store_db_id) > 0) DESC, m.sim_score DESC, store_count DESC
                LIMIT %s
                """,
                (norm_q, norm_q, max(limit * 4, 40), limit),
            )
            rows = cur.fetchall()

    return [
        {
            "item_code": str(r["item_code"]),
            "canonical_name": str(r["canonical_name"]),
            "manufacturer": r["manufacturer"],
            "quantity": float(r["quantity"]) if r["quantity"] is not None else None,
            "unit_of_measure": r["unit_of_measure"],
            "is_weighted": bool(r["is_weighted"]),
            "image_url": r["image_url"],
            "min_price": float(quantize_nis(Decimal(str(r["min_price"])))) if r["min_price"] is not None else None,
            "max_price": float(quantize_nis(Decimal(str(r["max_price"])))) if r["max_price"] is not None else None,
            "store_count": int(r["store_count"]),
        }
        for r in rows
    ]


def _fetch_active_promos_batch(
    conn: Connection[Any],
    store_ids: list[int],
    item_codes: list[str],
    *,
    include_club: bool,
) -> dict[tuple[int, str], list[PromoRecord]]:
    if not store_ids or not item_codes:
        return {}

    club_clause = "" if include_club else "AND p.club_only = FALSE"
    sql = f"""
        SELECT
            p.store_db_id,
            pi.item_code,
            p.promotion_id,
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
        WHERE p.store_db_id = ANY(%s::bigint[])
          AND pi.item_code = ANY(%s::text[])
          AND (p.start_date IS NULL OR p.start_date <= NOW())
          AND (p.end_date IS NULL OR p.end_date >= NOW())
          {club_clause}
    """
    grouped: dict[tuple[int, str], list[PromoRecord]] = defaultdict(list)
    with conn.cursor() as cur:
        cur.execute(sql, (store_ids, item_codes))
        for r in cur.fetchall():
            grouped[(int(r["store_db_id"]), str(r["item_code"]))].append(
                PromoRecord(
                    promotion_id=str(r["promotion_id"]),
                    description=r["description"],
                    start_date=r["start_date"],
                    end_date=r["end_date"],
                    min_qty=Decimal(str(r["min_qty"])) if r["min_qty"] is not None else None,
                    max_qty=Decimal(str(r["max_qty"])) if r["max_qty"] is not None else None,
                    discounted_price=(
                        Decimal(str(r["discounted_price"])) if r["discounted_price"] is not None else None
                    ),
                    discount_rate=Decimal(str(r["discount_rate"])) if r["discount_rate"] is not None else None,
                    reward_type=int(r["reward_type"]) if r["reward_type"] is not None else None,
                    club_only=bool(r["club_only"]),
                    min_purchase_amount=(
                        Decimal(str(r["min_purchase_amount"])) if r["min_purchase_amount"] is not None else None
                    ),
                )
            )
    return grouped


def search_product_prices(
    conn: Connection[Any],
    *,
    q: str | None = None,
    item_code: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = None,
    include_club: bool = True,
    prioritize_favorites: bool | None = None,
) -> dict[str, Any]:
    """Search single product across stores with blacklist exclusion, radius filter, and favorite priority."""
    settings = load_app_settings(conn)
    fav_priority_enabled = (
        bool(prioritize_favorites)
        if prioritize_favorites is not None
        else bool(settings.get("favorite_priority_enabled", True))
    )
    fav_tolerance = Decimal(str(settings.get("favorite_item_tolerance_nis", 2.5)))

    raw_code = (item_code or "").strip()
    raw_q = (q or "").strip()
    matched_product: dict[str, Any] | None = None
    target_item_codes: list[str] = []

    with conn.cursor() as cur:
        if raw_code:
            cur.execute(
                """
                SELECT item_code, canonical_name, manufacturer, quantity, unit_of_measure, is_weighted
                FROM public.products
                WHERE item_code = %s
                """,
                (raw_code,),
            )
            prod = cur.fetchone()
            if prod:
                matched_product = {
                    "item_code": str(prod["item_code"]),
                    "canonical_name": str(prod["canonical_name"]),
                    "manufacturer": prod["manufacturer"],
                    "quantity": float(prod["quantity"]) if prod["quantity"] is not None else None,
                    "unit_of_measure": prod["unit_of_measure"],
                    "is_weighted": bool(prod["is_weighted"]),
                }
                target_item_codes = [str(prod["item_code"])]
        elif raw_q:
            # Check direct barcode match first
            if raw_q.isdigit() and len(raw_q) >= 8:
                cur.execute(
                    """
                    SELECT item_code, canonical_name, manufacturer, quantity, unit_of_measure, is_weighted
                    FROM public.products
                    WHERE item_code = %s
                    """,
                    (raw_q,),
                )
                prod = cur.fetchone()
                if prod:
                    matched_product = {
                        "item_code": str(prod["item_code"]),
                        "canonical_name": str(prod["canonical_name"]),
                        "manufacturer": prod["manufacturer"],
                        "quantity": float(prod["quantity"]) if prod["quantity"] is not None else None,
                        "unit_of_measure": prod["unit_of_measure"],
                        "is_weighted": bool(prod["is_weighted"]),
                    }
                    target_item_codes = [str(prod["item_code"])]

            if not target_item_codes:
                norm_q = normalize_hebrew_text(raw_q)
                tokens = [t for t in norm_q.split() if t]
                if tokens:
                    clauses = " AND ".join(["p.normalized_text ILIKE %s"] * len(tokens))
                    cur.execute(
                        f"""
                        SELECT
                            p.item_code, p.canonical_name, p.manufacturer,
                            p.quantity, p.unit_of_measure, p.is_weighted,
                            extensions.similarity(p.normalized_text, %s) AS sim_score
                        FROM public.products p
                        WHERE {clauses}
                        ORDER BY
                            (p.normalized_text ILIKE %s) DESC,
                            sim_score DESC,
                            LENGTH(p.canonical_name) ASC
                        LIMIT 25
                        """,
                        [norm_q, *[f"%{t}%" for t in tokens], f"{norm_q}%"],
                    )
                    prods = cur.fetchall()
                    if not prods and len(norm_q) >= 2:
                        cur.execute(
                            """
                            SELECT
                                p.item_code, p.canonical_name, p.manufacturer,
                                p.quantity, p.unit_of_measure, p.is_weighted,
                                extensions.similarity(p.normalized_text, %s) AS sim_score
                            FROM public.products p
                            WHERE extensions.similarity(p.normalized_text, %s) > 0.25
                            ORDER BY sim_score DESC
                            LIMIT 25
                            """,
                            (norm_q, norm_q),
                        )
                        prods = cur.fetchall()

                    if prods:
                        top = prods[0]
                        matched_product = {
                            "item_code": str(top["item_code"]),
                            "canonical_name": str(top["canonical_name"]),
                            "manufacturer": top["manufacturer"],
                            "quantity": float(top["quantity"]) if top["quantity"] is not None else None,
                            "unit_of_measure": top["unit_of_measure"],
                            "is_weighted": bool(top["is_weighted"]),
                        }
                        target_item_codes = [str(p["item_code"]) for p in prods]

    if not target_item_codes:
        return {
            "query": raw_q or raw_code,
            "matched_product": matched_product,
            "cheapest_price": None,
            "favorite_priority_applied": False,
            "favorite_item_tolerance_nis": float(fav_tolerance),
            "favorite_shortcut": None,
            "results": [],
        }

    geo_clauses = ""
    params: list[Any] = [target_item_codes]
    if lat is not None and lng is not None and radius_km is not None:
        min_lat, max_lat, min_lng, max_lng = bounding_box(lat, lng, radius_km)
        geo_clauses = "AND s.lat BETWEEN %s AND %s AND s.lng BETWEEN %s AND %s"
        params.extend([min_lat, max_lat, min_lng, max_lng])

    sql = f"""
        SELECT
            s.id AS store_db_id,
            COALESCE(c.chain_id, '') AS chain_id,
            c.name_he AS chain_name,
            s.name AS store_name,
            s.city,
            s.address,
            s.lat,
            s.lng,
            sp.item_code,
            COALESCE(sp.item_name_in_store, pr.canonical_name) AS item_name,
            pr.image_url,
            sp.price AS regular_price,
            sp.unit_price,
            sp.updated_at,
            COALESCE(pref.status, 'normal') AS pref_status
        FROM public.store_prices sp
        JOIN public.products pr ON pr.item_code = sp.item_code
        JOIN public.stores s ON s.id = sp.store_db_id
        JOIN public.chains c ON c.id = s.chain_db_id
        LEFT JOIN public.store_preferences pref
          ON pref.chain_id = c.chain_id
         AND pref.sub_chain_id = s.sub_chain_id
         AND pref.store_id = s.store_id
        WHERE sp.item_code = ANY(%s::text[])
          AND c.enabled = TRUE
          AND COALESCE(pref.status, 'normal') <> 'blacklisted'
          {geo_clauses}
    """

    with conn.cursor() as cur:
        cur.execute(sql, params)
        raw_rows = cur.fetchall()

    # Exact Haversine filtering + collect store_ids for batched promo fetch
    filtered_rows: list[tuple[dict[str, Any], float | None]] = []
    store_ids_set: set[int] = set()
    item_codes_set: set[str] = set()
    for row in raw_rows:
        st_lat = float(row["lat"]) if row["lat"] is not None else None
        st_lng = float(row["lng"]) if row["lng"] is not None else None
        dist: float | None = None
        if lat is not None and lng is not None and st_lat is not None and st_lng is not None:
            dist = round(haversine_km(lat, lng, st_lat, st_lng), 2)
            if radius_km is not None and dist > radius_km:
                continue
        elif radius_km is not None and lat is not None and lng is not None:
            continue
        filtered_rows.append((row, dist))
        store_ids_set.add(int(row["store_db_id"]))
        item_codes_set.add(str(row["item_code"]))

    if not filtered_rows:
        return {
            "query": raw_q or raw_code,
            "matched_product": matched_product,
            "cheapest_price": None,
            "favorite_priority_applied": False,
            "favorite_item_tolerance_nis": float(fav_tolerance),
            "favorite_shortcut": None,
            "results": [],
        }

    promos_map = _fetch_active_promos_batch(
        conn,
        list(store_ids_set),
        list(item_codes_set),
        include_club=include_club,
    )
    now_utc = datetime.now(UTC)

    # Keep cheapest matching item per store_db_id when free-text q matched multiple SKUs
    best_per_store: dict[int, dict[str, Any]] = {}
    for row, dist in filtered_rows:
        store_db_id = int(row["store_db_id"])
        code = str(row["item_code"])
        reg_price = Decimal(str(row["regular_price"]))
        eff = compute_effective_price(
            reg_price,
            Decimal(1),
            promos_map.get((store_db_id, code), []),
            include_club=include_club,
            now=now_utc,
        )
        entry = {
            "store_db_id": store_db_id,
            "chain_id": str(row["chain_id"]),
            "chain_name": str(row["chain_name"]),
            "store_name": str(row["store_name"]),
            "city": row["city"],
            "address": row["address"],
            "lat": float(row["lat"]) if row["lat"] is not None else None,
            "lng": float(row["lng"]) if row["lng"] is not None else None,
            "distance_km": dist,
            "item_code": code,
            "item_name": str(row["item_name"]),
            "image_url": row["image_url"],
            "regular_price": float(quantize_nis(reg_price)),
            "effective_price": float(eff.effective_total),
            "_eff_dec": eff.effective_total,
            "unit_price": float(quantize_nis(Decimal(str(row["unit_price"])))) if row["unit_price"] is not None else None,
            "applied_promo": eff.applied_promo,
            "available_promos": eff.available_promos,
            "updated_at": _iso(row["updated_at"]),
            "is_favorite": row["pref_status"] == "favorite",
            "favorite_promoted": False,
            "favorite_diff_nis": None,
            "is_cheapest": False,
        }
        prev = best_per_store.get(store_db_id)
        if prev is None or entry["_eff_dec"] < prev["_eff_dec"]:
            best_per_store[store_db_id] = entry

    items = list(best_per_store.values())
    cheapest_dec = min(it["_eff_dec"] for it in items)

    favorite_priority_applied = False
    for it in items:
        diff_dec = quantize_nis(it["_eff_dec"] - cheapest_dec)
        it["is_cheapest"] = it["_eff_dec"] == cheapest_dec
        if it["is_favorite"]:
            it["favorite_diff_nis"] = float(diff_dec)
            if fav_priority_enabled and Decimal(0) < diff_dec <= fav_tolerance:
                it["favorite_promoted"] = True
                favorite_priority_applied = True

    def _sort_key(it: dict[str, Any]) -> tuple[Decimal, Decimal, float, int]:
        eff_d: Decimal = it["_eff_dec"]
        diff_d = eff_d - cheapest_dec
        if fav_priority_enabled and it["is_favorite"] and diff_d <= fav_tolerance:
            rank_price = eff_d - fav_tolerance
        else:
            rank_price = eff_d
        dist_val = it["distance_km"] if it["distance_km"] is not None else 999999.0
        return (rank_price, eff_d, dist_val, it["store_db_id"])

    items.sort(key=_sort_key)

    # Favorite shortcut banner: if any favorite exists and is NOT already at index 0
    favorite_shortcut: dict[str, Any] | None = None
    first_fav_idx: int | None = None
    best_fav: tuple[int, dict[str, Any]] | None = None
    for idx, it in enumerate(items):
        if it["is_favorite"]:
            if first_fav_idx is None:
                first_fav_idx = idx
            if best_fav is None or it["_eff_dec"] < best_fav[1]["_eff_dec"]:
                best_fav = (idx, it)
    if first_fav_idx is not None and first_fav_idx > 0 and best_fav is not None:
        b_idx, b_item = best_fav
        favorite_shortcut = {
            "store_db_id": b_item["store_db_id"],
            "chain_name": b_item["chain_name"],
            "store_name": b_item["store_name"],
            "effective_price": b_item["effective_price"],
            "index": b_idx,
        }

    for it in items:
        it.pop("_eff_dec", None)

    return {
        "query": raw_q or raw_code,
        "matched_product": matched_product,
        "cheapest_price": float(cheapest_dec),
        "favorite_priority_applied": favorite_priority_applied,
        "favorite_item_tolerance_nis": float(fav_tolerance),
        "favorite_shortcut": favorite_shortcut,
        "results": items,
    }
