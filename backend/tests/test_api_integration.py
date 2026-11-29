"""Integration tests for Phase 3 REST endpoints: geo, products, stores/preferences, promotions, shopping-list."""

from __future__ import annotations

import time
from decimal import Decimal

from fastapi.testclient import TestClient

from app.db.connection import get_connection
from app.main import app


def test_geo_search_and_full_search_blacklist_favorite_shopping_list_flow() -> None:
    client = TestClient(app)

    # 1. /api/geo/search resolves Hebrew city instantly
    geo_resp = client.get("/api/geo/search", params={"q": "תל אביב"})
    assert geo_resp.status_code == 200
    geo_results = geo_resp.json()["results"]
    assert len(geo_results) >= 1
    assert geo_results[0]["source"] == "local_cities"
    assert "תל אביב" in geo_results[0]["label"]

    # Empty q returns empty results
    assert client.get("/api/geo/search", params={"q": ""}).json() == {"results": []}

    # Seed isolated test stores, products, and prices
    created_stores: list[int] = []
    created_codes = ["7297770000001", "7297770000002", "7290027600007:777"]
    created_list_ids: list[int] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM public.chains WHERE scraper_key = 'SHUFERSAL'")
            shuf_id = int(cur.fetchone()["id"])
            cur.execute("SELECT id FROM public.chains WHERE scraper_key = 'RAMI_LEVY'")
            rami_id = int(cur.fetchone()["id"])
            cur.execute("SELECT id FROM public.chains WHERE scraper_key = 'KING_STORE'")
            king_id = int(cur.fetchone()["id"])

            # 3 stores in Tel Aviv + 1 far store in Eilat
            store_specs = [
                (shuf_id, "77101", "שופרסל טסט זול", "תל אביב-יפו", 32.0853, 34.7818),
                (rami_id, "77102", "רמי לוי טסט מועדף", "תל אביב-יפו", 32.0890, 34.7850),
                (king_id, "77103", "קינג טסט חסום", "תל אביב-יפו", 32.0820, 34.7790),
                (shuf_id, "77104", "שופרסל אילת רחוק", "אילת", 29.5577, 34.9519),
            ]
            for cid, sid, name, city, lat, lng in store_specs:
                cur.execute(
                    """
                    INSERT INTO public.stores (chain_db_id, store_id, sub_chain_id, name, city, address, lat, lng, geocode_precision)
                    VALUES (%s, %s, '', %s, %s, 'רחוב הבדיקה 1', %s, %s, 'exact')
                    RETURNING id
                    """,
                    (cid, sid, name, city, lat, lng),
                )
                created_stores.append(int(cur.fetchone()["id"]))

            s_cheap, s_fav, s_block, s_far = created_stores

            for code, cname, norm, is_w in (
                ("7297770000001", "קוטג' תנובה 5% 250 גרם", "קוטג תנובה 5% 250 גרם", False),
                ("7297770000002", "שמן זית כתית 750 מל", "שמן זית כתית 750 מל", False),
                ("7290027600007:777", "מלפפוניטסט777 טריים", "מלפפוניטסט777 טריים", True),
            ):
                cur.execute(
                    """
                    INSERT INTO public.products (item_code, canonical_name, normalized_text, is_weighted)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (item_code) DO UPDATE SET canonical_name = EXCLUDED.canonical_name, normalized_text = EXCLUDED.normalized_text
                    """,
                    (code, cname, norm, is_w),
                )

            # Prices:
            # Cottage (7297770000001): s_block=4.90 (will blacklist!), s_cheap=6.00, s_fav=7.50 (diff 1.50 <= 2.50), s_far=3.00 (outside 15km)
            # Olive Oil (7297770000002): s_cheap=45.00, s_fav=28.00
            # Cucumbers (query): s_cheap=6.90
            for sid, code, price in (
                (s_block, "7297770000001", Decimal("4.90")),
                (s_cheap, "7297770000001", Decimal("6.00")),
                (s_fav, "7297770000001", Decimal("7.50")),
                (s_far, "7297770000001", Decimal("3.00")),
                (s_cheap, "7297770000002", Decimal("45.00")),
                (s_fav, "7297770000002", Decimal("28.00")),
                (s_cheap, "7290027600007:777", Decimal("6.90")),
            ):
                cur.execute(
                    """
                    INSERT INTO public.store_prices (store_db_id, item_code, price, updated_at)
                    VALUES (%s, %s, %s, NOW())
                    ON CONFLICT (store_db_id, item_code) DO UPDATE SET price = EXCLUDED.price
                    """,
                    (sid, code, price),
                )
        conn.commit()

    try:
        # 2. Mark s_block as blacklisted and s_fav as favorite
        assert client.put(f"/api/stores/{s_block}/preference", json={"status": "blacklisted", "note": "רחוק"}).status_code == 200
        assert client.put(f"/api/stores/{s_fav}/preference", json={"status": "favorite", "note": "ליד הבית"}).status_code == 200

        prefs = client.get("/api/stores/preferences").json()
        assert any(p["store_db_id"] == s_fav for p in prefs["favorites"])
        assert any(p["store_db_id"] == s_block for p in prefs["blacklisted"])

        # /api/stores/search excludes blacklisted by default, includes when include_blacklisted=true
        st_def = client.get("/api/stores/search", params={"q": "טסט"}).json()["stores"]
        assert all(s["store_db_id"] != s_block for s in st_def)
        st_all = client.get("/api/stores/search", params={"q": "טסט", "include_blacklisted": True}).json()["stores"]
        assert any(s["store_db_id"] == s_block and s["preference_status"] == "blacklisted" for s in st_all)

        # 3. /api/products/suggest matches normalized Hebrew ("קוטג 5 % 250 גר'")
        sug = client.get("/api/products/suggest", params={"q": "קוטג 5 % 250 גר'"}).json()["suggestions"]
        assert any(item["item_code"] == "7297770000001" for item in sug)

        # 4. /api/products/search with radius=15km:
        #    - excludes s_block (blacklisted) and s_far (Eilat)
        #    - promotes s_fav (7.50) ahead of s_cheap (6.00) because diff=1.50 <= default 2.50 tolerance!
        #    - fast (<300ms)
        t0 = time.monotonic()
        sr = client.get(
            "/api/products/search",
            params={"item_code": "7297770000001", "lat": 32.0853, "lng": 34.7818, "radius_km": 15},
        )
        elapsed_ms = (time.monotonic() - t0) * 1000
        assert sr.status_code == 200
        assert elapsed_ms < 300.0
        sdata = sr.json()
        result_ids = [r["store_db_id"] for r in sdata["results"]]
        assert s_block not in result_ids
        assert s_far not in result_ids
        assert result_ids[0] == s_fav
        assert sdata["results"][0]["favorite_promoted"] is True
        assert sdata["results"][0]["favorite_diff_nis"] == 1.5
        assert sdata["favorite_shortcut"] is None  # already first!

        # 5. With prioritize_favorites=false, s_cheap is first and favorite_shortcut points to s_fav!
        sr_no_prio = client.get(
            "/api/products/search",
            params={
                "item_code": "7297770000001",
                "lat": 32.0853,
                "lng": 34.7818,
                "radius_km": 15,
                "prioritize_favorites": False,
            },
        ).json()
        assert sr_no_prio["results"][0]["store_db_id"] == s_cheap
        assert sr_no_prio["favorite_shortcut"] is not None
        assert sr_no_prio["favorite_shortcut"]["store_db_id"] == s_fav
        assert sr_no_prio["favorite_shortcut"]["index"] == 1

        # Validation: neither q nor item_code -> 422
        assert client.get("/api/products/search").status_code == 422

        # 6. Shopping List CRUD + Bulk Toggle + Optimize (excluding blacklisted s_block!)
        it1 = client.post(
            "/api/shopping-list/items",
            json={"label": "קוטג' 5%", "match_type": "barcode", "item_code": "7297770000001", "category": "חלב וביצים", "quantity": 1},
        )
        assert it1.status_code == 201
        created_list_ids.append(it1.json()["id"])

        it2 = client.post(
            "/api/shopping-list/items",
            json={"label": "שמן זית", "match_type": "barcode", "item_code": "7297770000002", "category": "מזווה", "quantity": 1},
        )
        assert it2.status_code == 201
        created_list_ids.append(it2.json()["id"])

        it3 = client.post(
            "/api/shopping-list/items",
            json={"label": "מלפפוניטסט777", "match_type": "query", "search_query": "מלפפוניטסט777", "category": "ירקות ופירות", "quantity": 2},
        )
        assert it3.status_code == 201
        created_list_ids.append(it3.json()["id"])

        # PATCH quantity
        patched = client.patch(f"/api/shopping-list/items/{created_list_ids[0]}", json={"quantity": 2})
        assert patched.status_code == 200
        assert patched.json()["quantity"] == 2.0

        # Bulk toggle off -> optimize returns 400
        bt_off = client.post("/api/shopping-list/bulk-toggle", json={"is_selected": False})
        assert bt_off.status_code == 200
        assert client.post("/api/shopping-list/optimize", json={"lat": 32.0853, "lng": 34.7818, "radius_km": 15, "max_stores": 2}).status_code == 400

        # Bulk toggle back on for our items
        bt_on = client.post("/api/shopping-list/bulk-toggle", json={"is_selected": True, "item_ids": created_list_ids})
        assert bt_on.status_code == 200

        opt = client.post(
            "/api/shopping-list/optimize",
            json={"lat": 32.0853, "lng": 34.7818, "radius_km": 15, "max_stores": 2, "include_club": True},
        )
        assert opt.status_code == 200
        odata = opt.json()
        assert odata["items_found"] == 3
        assert odata["missing_items"] == []
        plan_store_ids = {s["store_db_id"] for s in odata["plan_by_store"]}
        assert s_block not in plan_store_ids
        assert s_far not in plan_store_ids
        assert s_fav in plan_store_ids  # oil is much cheaper at s_fav (28 vs 45)
        assert s_cheap in plan_store_ids  # cucumbers only at s_cheap

        # Delete created list items cleanly
        for lid in created_list_ids:
            assert client.delete(f"/api/shopping-list/items/{lid}").status_code == 200
        created_list_ids.clear()
    finally:
        client.put(f"/api/stores/{s_block}/preference", json={"status": "normal"})
        client.put(f"/api/stores/{s_fav}/preference", json={"status": "normal"})
        for lid in created_list_ids:
            client.delete(f"/api/shopping-list/items/{lid}")
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM public.stores WHERE id = ANY(%s::bigint[])", (created_stores,))
            cur.execute("DELETE FROM public.products WHERE item_code = ANY(%s::text[])", (created_codes,))
            conn.commit()
