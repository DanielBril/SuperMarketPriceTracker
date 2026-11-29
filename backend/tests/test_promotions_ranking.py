"""Tests for Hot Promotions noise filtering, median fallback, sorting, and top branches ranking."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.db.connection import get_connection
from app.services.promotions_service import (
    compute_branch_promo_score,
    get_branch_promotions,
    get_top_promo_branches,
)
from app.services.stores_service import set_store_preference


def test_compute_branch_promo_score_favorite_bonus_and_top4_cap() -> None:
    deals = [
        {"item_code": f"C{i}", "discount_pct": float(15 + i * 5), "savings_nis": float(2 + i), "promo_unit_price": 10.0}
        for i in range(6)
    ]
    score_plain, hot_cnt, avg_disc, top4 = compute_branch_promo_score(
        deals, is_favorite=False, favorite_priority_enabled=True
    )
    score_fav, _, _, _ = compute_branch_promo_score(
        deals, is_favorite=True, favorite_priority_enabled=True
    )
    assert len(top4) == 4
    assert top4[0]["discount_pct"] == 40.0
    assert hot_cnt == 5  # 20, 25, 30, 35, 40
    assert avg_disc == 27.5
    assert round(score_fav - score_plain, 2) == 5.0


def test_branch_promotions_noise_filtering_median_fallback_and_top_branches_blacklist() -> None:
    now = datetime.now(UTC)
    created_store_ids: list[int] = []
    created_codes = ["7298880001001", "7298880001002", "7298880001003", "7298880001004", "7298880001005"]

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, chain_id FROM public.chains WHERE scraper_key = 'KING_STORE'")
            chain = cur.fetchone()
            chain_db_id = int(chain["id"])

            # Insert 2 test stores near Tel Aviv
            for idx, (sid, name) in enumerate((("88101", "קינג טסט א"), ("88102", "קינג טסט ב"))):
                cur.execute(
                    """
                    INSERT INTO public.stores (chain_db_id, store_id, sub_chain_id, name, city, lat, lng, geocode_precision)
                    VALUES (%s, %s, '', %s, 'תל אביב-יפו', %s, %s, 'exact')
                    RETURNING id
                    """,
                    (chain_db_id, sid, name, 32.0853 + idx * 0.005, 34.7818),
                )
                created_store_ids.append(int(cur.fetchone()["id"]))

            store_a, store_b = created_store_ids

            # Insert products
            for code, pname in (
                ("7298880001001", "קפה טורקי 200 גרם"),
                ("7298880001002", "שמן זית 750 מל"),
                ("7298880001003", "מבצע רעש 2 אחוז"),
                ("7298880001004", "מבצע פיקטיבי 95 אחוז"),
                ("7298880001005", "מוצר ללא מחיר בסניף"),
            ):
                cur.execute(
                    """
                    INSERT INTO public.products (item_code, canonical_name, normalized_text)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (item_code) DO UPDATE SET canonical_name = EXCLUDED.canonical_name
                    """,
                    (code, pname, pname),
                )

            # Prices at store A (notice item 1005 missing at store A, present at store B for median fallback!)
            for sid, code, price in (
                (store_a, "7298880001001", Decimal("20.00")),  # 40% off -> 12.00 (savings 8)
                (store_a, "7298880001002", Decimal("50.00")),  # 20% off -> 40.00 (savings 10)
                (store_a, "7298880001003", Decimal("10.00")),  # 2% off -> noise (<5%)
                (store_a, "7298880001004", Decimal("20.00")),  # 95% off -> error (>85%)
                (store_b, "7298880001005", Decimal("30.00")),  # median reference for store_a promo
                (store_b, "7298880001001", Decimal("20.00")),  # 50% off at store_b (will blacklist store_b)
            ):
                cur.execute(
                    """
                    INSERT INTO public.store_prices (store_db_id, item_code, price, updated_at)
                    VALUES (%s, %s, %s, NOW())
                    ON CONFLICT (store_db_id, item_code) DO UPDATE SET price = EXCLUDED.price
                    """,
                    (sid, code, price),
                )

            # Promotions at store A
            promos_spec = [
                (store_a, "PR_COFFEE", "קפה ב-12", now - timedelta(days=1), now + timedelta(days=3), Decimal(1), Decimal("12.00"), None, False, "7298880001001"),
                (store_a, "PR_OIL_CLUB", "שמן זית מועדון", now - timedelta(days=1), now + timedelta(days=3), Decimal(1), Decimal("40.00"), None, True, "7298880001002"),
                (store_a, "PR_NOISE", "2% הנחה", now - timedelta(days=1), now + timedelta(days=3), Decimal(1), Decimal("9.80"), None, False, "7298880001003"),
                (store_a, "PR_BOGUS", "95% הנחה", now - timedelta(days=1), now + timedelta(days=3), Decimal(1), Decimal("1.00"), None, False, "7298880001004"),
                (store_a, "PR_MEDIAN", "מבצע חציון 2 ב-40", now - timedelta(days=1), now + timedelta(days=3), Decimal(2), Decimal("40.00"), None, False, "7298880001005"),
                (store_a, "PR_EXPIRED", "פג תוקף", now - timedelta(days=5), now - timedelta(days=1), Decimal(1), Decimal("10.00"), None, False, "7298880001001"),
                (store_b, "PR_B_HOT", "50% קפה", now - timedelta(days=1), now + timedelta(days=3), Decimal(1), Decimal("10.00"), None, False, "7298880001001"),
            ]
            for sid, pid, desc, sd, ed, mq, dp, dr, club, code in promos_spec:
                cur.execute(
                    """
                    INSERT INTO public.promotions (
                        store_db_id, promotion_id, description, start_date, end_date,
                        min_qty, discounted_price, discount_rate, club_only
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (sid, pid, desc, sd, ed, mq, dp, dr, club),
                )
                pdb_id = int(cur.fetchone()["id"])
                cur.execute(
                    "INSERT INTO public.promotion_items (promotion_db_id, item_code) VALUES (%s, %s)",
                    (pdb_id, code),
                )
        conn.commit()

        try:
            # 1. Branch promotions: keeps 3 valid deals (40%, 33.3% median fallback, 20% club); drops noise/bogus/expired
            res_pct = get_branch_promotions(conn, store_a, sort="discount_pct", include_club=True)
            assert res_pct["total"] == 3
            codes_pct = [p["item_code"] for p in res_pct["promotions"]]
            assert codes_pct == ["7298880001001", "7298880001005", "7298880001002"]

            # 2. Sort by savings_nis puts oil (10 NIS) and median (10 NIS) above coffee (8 NIS)
            res_sav = get_branch_promotions(conn, store_a, sort="savings_nis", include_club=True)
            assert res_sav["promotions"][0]["savings_nis"] == 10.0

            # 3. include_club=False hides club oil promo
            res_noclub = get_branch_promotions(conn, store_a, include_club=False)
            assert res_noclub["total"] == 2
            assert all(not p["club_only"] for p in res_noclub["promotions"])

            # 4. Internal search query filter ("קפה")
            res_q = get_branch_promotions(conn, store_a, q="קפה", include_club=True)
            assert res_q["total"] == 1
            assert res_q["promotions"][0]["item_code"] == "7298880001001"

            # 5. Top branches includes both A and B initially, then blacklisting B hides B strictly
            top_before = get_top_promo_branches(conn, lat=32.0853, lng=34.7818, radius_km=5.0)
            ids_before = {b["store_db_id"] for b in top_before["branches"]}
            assert store_a in ids_before and store_b in ids_before

            set_store_preference(conn, store_b, "blacklisted", note="test")
            top_after = get_top_promo_branches(conn, lat=32.0853, lng=34.7818, radius_km=5.0)
            ids_after = {b["store_db_id"] for b in top_after["branches"]}
            assert store_a in ids_after
            assert store_b not in ids_after
        finally:
            set_store_preference(conn, store_b, "normal")
            with conn.cursor() as cur:
                cur.execute("DELETE FROM public.stores WHERE id = ANY(%s::bigint[])", (created_store_ids,))
                cur.execute("DELETE FROM public.products WHERE item_code = ANY(%s::text[])", (created_codes,))
            conn.commit()
