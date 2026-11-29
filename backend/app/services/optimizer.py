"""Multi-branch K-store shopping basket optimizer (Exact K<=3, Greedy+1-Swap K>=4, Unlimited)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import combinations
from typing import Any

from psycopg import Connection

from app.api.settings import load_app_settings
from app.ingestion.xml_parser import normalize_hebrew_text
from app.services.geo import bounding_box, haversine_km
from app.services.pricing import compute_effective_price, quantize_nis
from app.services.search_service import _fetch_active_promos_batch


@dataclass(frozen=True, slots=True)
class CandidateStore:
    store_db_id: int
    chain_name: str
    store_name: str
    city: str | None
    address: str | None
    lat: float | None
    lng: float | None
    distance_km: float | None
    is_favorite: bool


@dataclass(frozen=True, slots=True)
class BasketItemSpec:
    list_item_id: int
    label: str
    match_type: str  # "barcode" | "query"
    item_code: str | None
    search_query: str | None
    quantity: Decimal


@dataclass(frozen=True, slots=True)
class ItemStoreOffer:
    matched_item_code: str
    matched_name: str
    regular_total: Decimal
    effective_total: Decimal
    effective_unit_price: Decimal
    applied_promo: dict[str, Any] | None
    available_promos: list[dict[str, Any]]


@dataclass(slots=True)
class SubsetEvaluation:
    used_store_ids: tuple[int, ...]
    assignments: dict[int, int]  # list_item_id -> store_db_id
    covered_count: int
    real_total: Decimal
    score: Decimal


def solve_basket_optimization(
    stores: dict[int, CandidateStore],
    items: list[BasketItemSpec],
    price_matrix: dict[int, dict[int, ItemStoreOffer]],  # store_db_id -> {list_item_id -> offer}
    *,
    max_stores: int | None,
    favorite_priority_enabled: bool = True,
    favorite_item_tolerance_nis: Decimal = Decimal("2.50"),
    favorite_basket_tolerance_nis: Decimal = Decimal("10.00"),
) -> dict[str, Any]:
    """Pure algorithmic K-branch basket solver with strict coverage priority & favorite tolerance."""
    all_store_ids = [sid for sid in stores if price_matrix.get(sid)]
    item_ids = [it.list_item_id for it in items]

    def evaluate_subset(
        subset_ids: tuple[int, ...],
        *,
        use_fav_bonus: bool,
    ) -> SubsetEvaluation:
        assignments: dict[int, int] = {}
        used_set: set[int] = set()
        real_total = Decimal("0.00")

        for item_id in item_ids:
            best_sid: int | None = None
            best_key: tuple[Decimal, Decimal, float, int] | None = None
            best_offer: ItemStoreOffer | None = None
            for sid in subset_ids:
                offer = price_matrix.get(sid, {}).get(item_id)
                if offer is None:
                    continue
                st = stores[sid]
                item_score = offer.effective_total - (
                    favorite_item_tolerance_nis if (use_fav_bonus and st.is_favorite) else Decimal(0)
                )
                dist = st.distance_km if st.distance_km is not None else 999999.0
                key = (item_score, offer.effective_total, dist, sid)
                if best_key is None or key < best_key:
                    best_key = key
                    best_sid = sid
                    best_offer = offer
            if best_sid is not None and best_offer is not None:
                assignments[item_id] = best_sid
                used_set.add(best_sid)
                real_total += best_offer.effective_total

        real_total = quantize_nis(real_total)
        used_sorted = tuple(sorted(used_set))
        fav_used_count = sum(1 for sid in used_sorted if stores[sid].is_favorite)
        basket_bonus = (
            favorite_basket_tolerance_nis * Decimal(fav_used_count)
            if (use_fav_bonus and fav_used_count > 0)
            else Decimal(0)
        )
        score = real_total - basket_bonus
        return SubsetEvaluation(
            used_store_ids=used_sorted,
            assignments=assignments,
            covered_count=len(assignments),
            real_total=real_total,
            score=score,
        )

    def objective_key(ev: SubsetEvaluation) -> tuple[int, Decimal, int, Decimal, tuple[int, ...]]:
        # Primary: maximize coverage; Secondary: minimize score (real_total - fav_bonus);
        # Tertiary: fewest stores used; Quaternary: lowest real_total.
        return (-ev.covered_count, ev.score, len(ev.used_store_ids), ev.real_total, ev.used_store_ids)

    def build_pruned_candidates() -> list[int]:
        if len(all_store_ids) <= 35:
            return list(all_store_ids)

        selected: set[int] = set()
        # 1. All favorite stores in radius carrying >= 1 item
        for sid in all_store_ids:
            if stores[sid].is_favorite:
                selected.add(sid)

        # 2. Top 15 single-store basket candidates
        single_evals = [evaluate_subset((sid,), use_fav_bonus=False) for sid in all_store_ids]
        single_evals.sort(key=objective_key)
        for ev in single_evals[:15]:
            selected.update(ev.used_store_ids)

        # 3. Top 3 cheapest stores for EACH item
        for item_id in item_ids:
            offers_for_item: list[tuple[Decimal, int]] = []
            for sid in all_store_ids:
                off = price_matrix.get(sid, {}).get(item_id)
                if off is not None:
                    offers_for_item.append((off.effective_total, sid))
            offers_for_item.sort(key=lambda x: (x[0], x[1]))
            for _, sid in offers_for_item[:3]:
                selected.add(sid)

        return sorted(selected)

    def solve_for_k(k: int | None, *, use_fav_bonus: bool) -> SubsetEvaluation:
        if not all_store_ids:
            return SubsetEvaluation((), {}, 0, Decimal("0.00"), Decimal("0.00"))

        if k is None:
            # Unlimited branches: assign every item to its best store across ALL stores
            return evaluate_subset(tuple(all_store_ids), use_fav_bonus=use_fav_bonus)

        if k == 1:
            best_ev: SubsetEvaluation | None = None
            for sid in all_store_ids:
                ev = evaluate_subset((sid,), use_fav_bonus=use_fav_bonus)
                if best_ev is None or objective_key(ev) < objective_key(best_ev):
                    best_ev = ev
            return best_ev or SubsetEvaluation((), {}, 0, Decimal("0.00"), Decimal("0.00"))

        candidates = build_pruned_candidates()
        eff_k = min(k, len(candidates))

        if eff_k <= 3:
            # Exact exhaustive search over all subsets of size 1..eff_k
            best_ev = None
            for r in range(1, eff_k + 1):
                for combo in combinations(candidates, r):
                    ev = evaluate_subset(combo, use_fav_bonus=use_fav_bonus)
                    if best_ev is None or objective_key(ev) < objective_key(best_ev):
                        best_ev = ev
            return best_ev or SubsetEvaluation((), {}, 0, Decimal("0.00"), Decimal("0.00"))

        # K >= 4: Greedy Marginal Gain + 1-Swap Local Search
        chosen: list[int] = []
        current_ev = SubsetEvaluation((), {}, 0, Decimal("0.00"), Decimal("0.00"))
        remaining = set(candidates)

        for _ in range(eff_k):
            best_next_sid: int | None = None
            best_next_ev: SubsetEvaluation | None = None
            for sid in sorted(remaining):
                ev = evaluate_subset((*chosen, sid), use_fav_bonus=use_fav_bonus)
                if best_next_ev is None or objective_key(ev) < objective_key(best_next_ev):
                    best_next_ev = ev
                    best_next_sid = sid
            if best_next_sid is None or best_next_ev is None:
                break
            if chosen and objective_key(best_next_ev) >= objective_key(current_ev):
                break
            chosen.append(best_next_sid)
            remaining.remove(best_next_sid)
            current_ev = best_next_ev

        # 1-Swap Local Search until convergence
        improved = True
        while improved:
            improved = False
            chosen_set = set(chosen)
            pool_outside = [sid for sid in candidates if sid not in chosen_set]
            for idx, out_sid in enumerate(chosen):
                for in_sid in pool_outside:
                    trial = list(chosen)
                    trial[idx] = in_sid
                    ev = evaluate_subset(tuple(trial), use_fav_bonus=use_fav_bonus)
                    if objective_key(ev) < objective_key(current_ev):
                        chosen = list(ev.used_store_ids)
                        current_ev = ev
                        improved = True
                        break
                if improved:
                    break

        return current_ev

    # Primary solution (with favorite priority if enabled)
    best_plan = solve_for_k(max_stores, use_fav_bonus=favorite_priority_enabled)

    # Pure non-favorite optimum for transparent favorite_diff_note reporting
    pure_plan = (
        solve_for_k(max_stores, use_fav_bonus=False)
        if favorite_priority_enabled
        else best_plan
    )

    # Single-store baseline (K=1 pure lowest cost for savings comparison)
    single_best = solve_for_k(1, use_fav_bonus=False)
    single_best_total = single_best.real_total if single_best.covered_count > 0 else Decimal("0.00")
    single_best_name: str | None = None
    if single_best.used_store_ids:
        sb_store = stores[single_best.used_store_ids[0]]
        single_best_name = f"{sb_store.chain_name} - {sb_store.store_name}"

    savings_nis = Decimal("0.00")
    savings_pct = 0.0
    if (
        single_best.covered_count > 0
        and best_plan.covered_count == single_best.covered_count
        and single_best_total > best_plan.real_total
    ):
        savings_nis = quantize_nis(single_best_total - best_plan.real_total)
        savings_pct = round(float(savings_nis / single_best_total * Decimal(100)), 1)

    fav_diff_overall = quantize_nis(best_plan.real_total - pure_plan.real_total)
    favorite_priority_applied = (
        favorite_priority_enabled
        and best_plan.used_store_ids != pure_plan.used_store_ids
        and any(stores[sid].is_favorite for sid in best_plan.used_store_ids)
    ) or (
        favorite_priority_enabled
        and best_plan.assignments != pure_plan.assignments
        and any(stores[sid].is_favorite for sid in best_plan.used_store_ids)
    )

    # Group assigned items by store
    items_by_id = {it.list_item_id: it for it in items}
    store_to_item_ids: dict[int, list[int]] = defaultdict(list)
    for item_id, sid in best_plan.assignments.items():
        store_to_item_ids[sid].append(item_id)

    plan_by_store: list[dict[str, Any]] = []
    for sid in best_plan.used_store_ids:
        st = stores[sid]
        assigned_ids = store_to_item_ids.get(sid, [])
        if not assigned_ids:
            continue
        subtotal = Decimal("0.00")
        store_items_out: list[dict[str, Any]] = []
        for item_id in assigned_ids:
            spec = items_by_id[item_id]
            off = price_matrix[sid][item_id]
            subtotal += off.effective_total
            store_items_out.append(
                {
                    "list_item_id": spec.list_item_id,
                    "label": spec.label,
                    "matched_item_code": off.matched_item_code,
                    "matched_name": off.matched_name,
                    "quantity": float(spec.quantity),
                    "regular_total": float(off.regular_total),
                    "effective_total": float(off.effective_total),
                    "effective_unit_price": float(off.effective_unit_price),
                    "applied_promo": off.applied_promo,
                    "available_promos": off.available_promos,
                }
            )
        subtotal = quantize_nis(subtotal)

        fav_diff_nis: float | None = None
        fav_diff_note: str | None = None
        if st.is_favorite and favorite_priority_applied and fav_diff_overall > 0:
            fav_diff_nis = float(fav_diff_overall)
            fav_diff_note = (
                f"⭐ נבחר בעדיפות כמועדף — פער של ₪{fav_diff_overall:.2f} בלבד מהחלופה הזולה ביותר"
            )

        plan_by_store.append(
            {
                "store_db_id": st.store_db_id,
                "chain_name": st.chain_name,
                "store_name": st.store_name,
                "city": st.city,
                "address": st.address,
                "lat": st.lat,
                "lng": st.lng,
                "distance_km": st.distance_km,
                "is_favorite": st.is_favorite,
                "favorite_diff_nis": fav_diff_nis,
                "favorite_diff_note": fav_diff_note,
                "subtotal": float(subtotal),
                "items": store_items_out,
            }
        )

    plan_by_store.sort(key=lambda s: (not s["is_favorite"], -s["subtotal"], s["store_db_id"]))

    missing_items = [
        {
            "list_item_id": spec.list_item_id,
            "label": spec.label,
            "match_type": spec.match_type,
            "quantity": float(spec.quantity),
        }
        for spec in items
        if spec.list_item_id not in best_plan.assignments
    ]

    return {
        "total_cost": float(best_plan.real_total),
        "stores_used": len(plan_by_store),
        "items_requested": len(items),
        "items_found": best_plan.covered_count,
        "single_best_store_total": float(single_best_total) if single_best.covered_count > 0 else None,
        "single_best_store_name": single_best_name,
        "savings_nis": float(savings_nis),
        "savings_pct": savings_pct,
        "favorite_priority_applied": favorite_priority_applied,
        "plan_by_store": plan_by_store,
        "missing_items": missing_items,
    }


def optimize_shopping_list(
    conn: Connection[Any],
    *,
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = None,
    max_stores: int | None = 2,
    include_club: bool = True,
) -> dict[str, Any]:
    """Load selected shopping list items from DB, build price matrix, and run K-branch optimizer."""
    if max_stores is not None and max_stores < 1:
        raise ValueError("max_stores must be >= 1 or null")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, label, match_type, item_code, search_query, quantity
            FROM public.shopping_list_items
            WHERE is_selected = TRUE
            ORDER BY sort_order ASC, id ASC
            """
        )
        list_rows = cur.fetchall()

    if not list_rows:
        raise LookupError("No selected items in shopping list")

    items = [
        BasketItemSpec(
            list_item_id=int(r["id"]),
            label=str(r["label"]),
            match_type=str(r["match_type"]),
            item_code=r["item_code"],
            search_query=r["search_query"],
            quantity=Decimal(str(r["quantity"])),
        )
        for r in list_rows
    ]

    settings = load_app_settings(conn)
    fav_enabled = bool(settings.get("favorite_priority_enabled", True))
    fav_item_tol = Decimal(str(settings.get("favorite_item_tolerance_nis", 2.5)))
    fav_basket_tol = Decimal(str(settings.get("favorite_basket_tolerance_nis", 10.0)))

    # Step 0: Candidate stores strictly excluding blacklisted stores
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

    stores: dict[int, CandidateStore] = {}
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
        stores[sid] = CandidateStore(
            store_db_id=sid,
            chain_name=str(row["chain_name"]),
            store_name=str(row["store_name"]),
            city=row["city"],
            address=row["address"],
            lat=st_lat,
            lng=st_lng,
            distance_km=dist,
            is_favorite=row["pref_status"] == "favorite",
        )

    if not stores:
        return solve_basket_optimization(
            stores={},
            items=items,
            price_matrix={},
            max_stores=max_stores,
            favorite_priority_enabled=fav_enabled,
            favorite_item_tolerance_nis=fav_item_tol,
            favorite_basket_tolerance_nis=fav_basket_tol,
        )

    store_ids = list(stores.keys())

    # Step 1: Resolve candidate product codes per list item
    item_candidate_codes: dict[int, list[str]] = {}
    all_codes: set[str] = set()

    with conn.cursor() as cur:
        for spec in items:
            if spec.match_type == "barcode" and spec.item_code:
                item_candidate_codes[spec.list_item_id] = [spec.item_code]
                all_codes.add(spec.item_code)
            else:
                query_text = spec.search_query or spec.label
                norm_q = normalize_hebrew_text(query_text)
                tokens = [t for t in norm_q.split() if t]
                if not tokens:
                    item_candidate_codes[spec.list_item_id] = []
                    continue
                clauses = " AND ".join(["normalized_text ILIKE %s"] * len(tokens))
                cur.execute(
                    f"""
                    SELECT item_code
                    FROM public.products
                    WHERE {clauses}
                    ORDER BY extensions.similarity(normalized_text, %s) DESC
                    LIMIT 30
                    """,
                    [*[f"%{t}%" for t in tokens], norm_q],
                )
                codes = [str(r["item_code"]) for r in cur.fetchall()]
                if not codes and len(norm_q) >= 2:
                    cur.execute(
                        """
                        SELECT item_code
                        FROM public.products
                        WHERE extensions.similarity(normalized_text, %s) > 0.25
                        ORDER BY extensions.similarity(normalized_text, %s) DESC
                        LIMIT 20
                        """,
                        (norm_q, norm_q),
                    )
                    codes = [str(r["item_code"]) for r in cur.fetchall()]
                item_candidate_codes[spec.list_item_id] = codes
                all_codes.update(codes)

    if not all_codes:
        return solve_basket_optimization(
            stores=stores,
            items=items,
            price_matrix={},
            max_stores=max_stores,
            favorite_priority_enabled=fav_enabled,
            favorite_item_tolerance_nis=fav_item_tol,
            favorite_basket_tolerance_nis=fav_basket_tol,
        )

    # Fetch all matching store prices in ONE query
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                sp.store_db_id,
                sp.item_code,
                sp.price,
                COALESCE(sp.item_name_in_store, p.canonical_name) AS item_name
            FROM public.store_prices sp
            JOIN public.products p ON p.item_code = sp.item_code
            WHERE sp.store_db_id = ANY(%s::bigint[])
              AND sp.item_code = ANY(%s::text[])
              AND sp.price > 0
            """,
            (store_ids, list(all_codes)),
        )
        price_rows = cur.fetchall()

    # Map (store_db_id, item_code) -> (price, item_name)
    store_code_price: dict[tuple[int, str], tuple[Decimal, str]] = {
        (int(r["store_db_id"]), str(r["item_code"])): (Decimal(str(r["price"])), str(r["item_name"]))
        for r in price_rows
    }

    # Fetch all active promos for matched pairs in ONE query
    matched_store_ids = list({k[0] for k in store_code_price})
    matched_codes = list({k[1] for k in store_code_price})
    promos_map = _fetch_active_promos_batch(
        conn,
        matched_store_ids,
        matched_codes,
        include_club=include_club,
    )
    now_utc = datetime.now(UTC)

    # Build final price_matrix[store_db_id][list_item_id] = cheapest matching ItemStoreOffer
    price_matrix: dict[int, dict[int, ItemStoreOffer]] = defaultdict(dict)
    for spec in items:
        codes = item_candidate_codes.get(spec.list_item_id, [])
        if not codes:
            continue
        for sid in matched_store_ids:
            best_offer: ItemStoreOffer | None = None
            for code in codes:
                found = store_code_price.get((sid, code))
                if found is None:
                    continue
                reg_price, name = found
                eff = compute_effective_price(
                    reg_price,
                    spec.quantity,
                    promos_map.get((sid, code), []),
                    include_club=include_club,
                    now=now_utc,
                )
                offer = ItemStoreOffer(
                    matched_item_code=code,
                    matched_name=name,
                    regular_total=eff.regular_total,
                    effective_total=eff.effective_total,
                    effective_unit_price=eff.effective_unit_price,
                    applied_promo=eff.applied_promo,
                    available_promos=eff.available_promos,
                )
                if best_offer is None or offer.effective_total < best_offer.effective_total:
                    best_offer = offer
            if best_offer is not None:
                price_matrix[sid][spec.list_item_id] = best_offer

    return solve_basket_optimization(
        stores=stores,
        items=items,
        price_matrix=price_matrix,
        max_stores=max_stores,
        favorite_priority_enabled=fav_enabled,
        favorite_item_tolerance_nis=fav_item_tol,
        favorite_basket_tolerance_nis=fav_basket_tol,
    )
