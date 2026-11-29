"""Phase 2 tests: streaming XML parser (v1 & 2026 v2), Hebrew normalizer, geocoder, /tmp cleanup & sync API."""

from __future__ import annotations

import gzip
import io
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.db.connection import get_connection
from app.ingestion.geocoder import geocode_address
from app.ingestion.scraper_runner import cleanup_tmpdir, make_run_chain_tmpdir
from app.ingestion.xml_parser import (
    normalize_hebrew_text,
    parse_prices_xml,
    parse_promos_xml,
    parse_stores_xml,
    resolve_store_db_id,
    upsert_products_and_prices,
    upsert_stores,
)
from app.main import app


def test_hebrew_text_normalization_units_quotes_and_niqqud() -> None:
    assert normalize_hebrew_text("קוטג' 5 % 250 גר'") == "קוטג 5% 250 גרם"
    assert normalize_hebrew_text("קוטג 5% 250גרם") == "קוטג 5% 250 גרם"
    assert normalize_hebrew_text("חָלָב תְּנוּבָה 3% 1 ל'") == "חלב תנובה 3% 1 ליטר"
    assert normalize_hebrew_text('שמן זית 750 מ"ל') == "שמן זית 750 מל"
    assert normalize_hebrew_text('סוכר לבן 1 ק"ג') == "סוכר לבן 1 קג"


def test_parse_stores_xml_utf16_le_and_cbs_city_codes() -> None:
    xml_text = """<Root>
      <ChainID>7290058140886</ChainID>
      <SubChains>
        <SubChain>
          <SubChainID>001</SubChainID>
          <Stores>
            <Store>
              <StoreID>001</StoreID>
              <StoreName>רמי לוי תלפיות</StoreName>
              <Address>האומן 15</Address>
              <City>3000</City>
              <ZIPCode>9342110</ZIPCode>
            </Store>
            <Store>
              <StoreID>014</StoreID>
              <StoreName>רמי לוי חיפה</StoreName>
              <Address>חלוצי התעשייה 1</Address>
              <City>4000</City>
            </Store>
          </Stores>
        </SubChain>
      </SubChains>
    </Root>"""
    utf16_bytes = xml_text.encode("utf-16")  # UTF-16-LE with BOM (like Rami Levy live Stores)
    stores = parse_stores_xml(utf16_bytes)
    assert len(stores) == 2
    assert stores[0].chain_id == "7290058140886"
    assert stores[0].sub_chain_id == "1"
    assert stores[0].store_id == "1"
    assert stores[0].city == "ירושלים"
    assert stores[0].lat is not None and 31.7 < stores[0].lat < 31.9
    assert stores[0].geocode_precision == "city"
    assert stores[1].store_id == "14"
    assert stores[1].city == "חיפה"


def test_parse_prices_xml_gzip_cp1255_weighted_and_bad_qty() -> None:
    xml_str = """<?xml version="1.0" encoding="windows-1255"?>
    <Root>
      <ChainID>7290027600007</ChainID>
      <SubChainID>001</SubChainID>
      <StoreID>007</StoreID>
      <Items>
        <Item>
          <PriceUpdateTime>2026-11-28T19:35:00.000</PriceUpdateTime>
          <ItemCode>7290000066318</ItemCode>
          <ItemName>חלב תנובה 3% 1 ליטר</ItemName>
          <ManufactureName>תנובה</ManufactureName>
          <Quantity>1.00</Quantity>
          <UnitOfMeasure>ליטר</UnitOfMeasure>
          <bIsWeighted>0</bIsWeighted>
          <QtyInPackage>לא ידוע</QtyInPackage>
          <ItemPrice>6.90</ItemPrice>
          <UnitOfMeasurePrice>6.90</UnitOfMeasurePrice>
          <ItemStatus>1</ItemStatus>
        </Item>
        <Item>
          <PriceUpdateDate>2026-11-28 10:00:00</PriceUpdateDate>
          <ItemCode>102</ItemCode>
          <ItemName>עגבניות שרי</ItemName>
          <bIsWeighted>1</bIsWeighted>
          <ItemPrice>9.90</ItemPrice>
        </Item>
        <Item>
          <ItemCode>0000000000000</ItemCode>
          <ItemName>פריט סנטינל</ItemName>
          <ItemPrice>1.00</ItemPrice>
        </Item>
      </Items>
    </Root>"""
    gz_bytes = gzip.compress(xml_str.encode("cp1255"))
    parsed = parse_prices_xml(gz_bytes)
    assert parsed.chain_id == "7290027600007"
    assert parsed.sub_chain_id == "1"
    assert parsed.store_id == "7"
    assert len(parsed.items) == 2

    by_code = {it.item_code: it for it in parsed.items}
    assert "7290000066318" in by_code
    assert by_code["7290000066318"].price == Decimal("6.90")
    assert by_code["7290000066318"].manufacturer == "תנובה"

    # Weighted item prefixed with chain_id
    assert "7290027600007:102" in by_code
    assert by_code["7290027600007:102"].is_weighted is True


def test_parse_promos_xml_v2_nested_and_v1_flat_in_zip() -> None:
    future = (datetime.now(UTC) + timedelta(days=10)).strftime("%Y-%m-%dT23:59:00.000")
    past = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT00:00:00.000")
    xml_v2 = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Root>
      <ChainID>7290027600007</ChainID>
      <SubChainID>000</SubChainID>
      <StoreID>007</StoreID>
      <Promotions>
        <Promotion>
          <PromotionID>P_V2_1</PromotionID>
          <PromotionDescription>2 ב-20 ₪ מבצע חם</PromotionDescription>
          <PromotionStartDateTime>{past}</PromotionStartDateTime>
          <PromotionEndDateTime>{future}</PromotionEndDateTime>
          <ClubID>0</ClubID>
          <Groups>
            <Group>
              <GroupID>1</GroupID>
              <MinPurchaseAmount>0.00</MinPurchaseAmount>
              <PromotionItems>
                <PromotionItem>
                  <ItemCode>7290000066318</ItemCode>
                  <RewardType>10</RewardType>
                  <MinQty>2</MinQty>
                  <MaxQty>6</MaxQty>
                  <DiscountedPrice>20.00</DiscountedPrice>
                  <DiscountRate>2500</DiscountRate>
                  <bIsWeighted>0</bIsWeighted>
                </PromotionItem>
                <PromotionItem>
                  <ItemCode>0000000000000</ItemCode>
                  <DiscountedPrice>1.00</DiscountedPrice>
                </PromotionItem>
              </PromotionItems>
            </Group>
          </Groups>
        </Promotion>
        <Promotion>
          <PromotionID>P_V1_CLUB</PromotionID>
          <PromotionDescription>מבצע מועדון 20%</PromotionDescription>
          <PromotionStartDate>2026-11-01</PromotionStartDate>
          <PromotionStartHour>00:00:00</PromotionStartHour>
          <PromotionEndDate>2027-01-01</PromotionEndDate>
          <PromotionEndHour>23:59:59</PromotionEndHour>
          <ClubID>2 - מועדון אשראי של הקמעונאי</ClubID>
          <MinQty>1</MinQty>
          <DiscountRate>20</DiscountRate>
          <PromotionItems>
            <Item><ItemCode>7290000066318</ItemCode></Item>
          </PromotionItems>
        </Promotion>
      </Promotions>
    </Root>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("PromoFull7290027600007-007.xml", xml_v2.encode("utf-8-sig"))

    parsed = parse_promos_xml(buf.getvalue())
    assert parsed.sub_chain_id == ""  # 000 normalized to empty
    assert parsed.store_id == "7"
    assert len(parsed.promotions) == 2

    by_id = {p.promotion_id: p for p in parsed.promotions}
    v2 = by_id["P_V2_1"]
    assert v2.club_only is False
    assert len(v2.items) == 1  # sentinel skipped
    assert v2.items[0].item_code == "7290000066318"
    assert v2.items[0].min_qty == Decimal(2)
    assert v2.items[0].discounted_price == Decimal("20.00")
    assert v2.items[0].discount_rate == Decimal("25.00")  # basis points 2500 -> 25.00

    v1 = by_id["P_V1_CLUB"]
    assert v1.club_only is True
    assert v1.discount_rate == Decimal("20.00")


def test_tmp_directory_isolation_and_cleanup() -> None:
    tmp = make_run_chain_tmpdir("test_run_999", "KING_STORE")
    assert str(tmp).startswith("/tmp/dumps/")
    sample = tmp / "dummy.xml"
    sample.write_text("<Root/>", encoding="utf-8")
    assert sample.exists()
    cleanup_tmpdir(tmp)
    assert not tmp.exists()


def test_no_readonly_logging_file_handler_and_compressed_output() -> None:
    import logging

    from app.ingestion.scraper_runner import (
        _build_scraper_instance,
        configure_tmp_scraper_environment,
    )

    configure_tmp_scraper_environment()
    il_logger = logging.getLogger("Logger")
    assert il_logger.handlers
    assert not any(isinstance(h, logging.FileHandler) for h in il_logger.handlers)

    tmp = make_run_chain_tmpdir("test_run_gz", "KING_STORE")
    try:
        scraper = _build_scraper_instance("KING_STORE", tmp)
        assert scraper.storage_path.extract_gz is False
        assert str(scraper.assigned_cookie).startswith("/tmp/dumps/")
    finally:
        cleanup_tmpdir(tmp)


def test_deduplicate_latest_files_and_cerberus_entry_selector() -> None:
    from app.ingestion.scraper_runner import (
        _cerberus_select_latest_entries,
        deduplicate_latest_files,
        extract_file_store_and_timestamp,
    )

    assert extract_file_store_and_timestamp("PriceFull7290058140886-001-055-20261129-121500.gz") == (
        "55",
        "20261129121500",
    )
    assert extract_file_store_and_timestamp("PriceFull7290696200003-004-202611290600.gz") == (
        "4",
        "20261129060000",
    )
    assert extract_file_store_and_timestamp("Stores7290058140886-000-20261129-050500.xml") == (
        None,
        "20261129050500",
    )

    # Deduplication on disk keeps newest per store and unlinks older snapshots
    tmp = make_run_chain_tmpdir("test_dedup", "RAMI_LEVY")
    try:
        f_old = tmp / "PriceFull7290058140886-001-001-20261129-001017.gz"
        f_new = tmp / "PriceFull7290058140886-001-001-20261129-121500.gz"
        f_other = tmp / "PriceFull7290058140886-001-007-20261129-001017.gz"
        for p in (f_old, f_new, f_other):
            p.write_bytes(b"dummy")

        kept = deduplicate_latest_files([f_old, f_new, f_other], per_store=True)
        assert [p.name for p in kept] == [f_new.name, f_other.name]
        assert not f_old.exists()
        assert f_new.exists()
        assert f_other.exists()
    finally:
        cleanup_tmpdir(tmp)

    # Cerberus entry selector separates Price delta from PriceFull and deduplicates per store
    entries = [
        {"value": "PriceFull7290058140886-001-001-20261129-001017.gz", "time": "2026-11-29T00:10:17Z"},
        {"value": "PriceFull7290058140886-001-001-20261129-121500.gz", "time": "2026-11-29T12:15:00Z"},
        {"value": "Price7290058140886-001-001-20261129-090004.gz", "time": "2026-11-29T09:00:04Z"},
        {"value": "Price7290058140886-001-001-20261129-130004.gz", "time": "2026-11-29T13:00:04Z"},
        {"value": "PromoFull7290058140886-001-001-20261129-121557.gz", "time": "2026-11-29T12:15:57Z"},
        {"value": "Stores7290058140886-000-20261128-050500.xml", "time": "2026-11-28T05:05:00Z"},
        {"value": "Stores7290058140886-000-20261129-050500.xml", "time": "2026-11-29T05:05:00Z"},
    ]
    assert _cerberus_select_latest_entries(
        entries, prefix="pricefull", target_store_ids={"1"}, per_store=True
    ) == ["PriceFull7290058140886-001-001-20261129-121500.gz"]
    assert _cerberus_select_latest_entries(
        entries,
        prefix="price",
        exclude_prefix="pricefull",
        target_store_ids={"1"},
        per_store=True,
    ) == ["Price7290058140886-001-001-20261129-130004.gz"]
    assert _cerberus_select_latest_entries(entries, prefix="stores", per_store=False) == [
        "Stores7290058140886-000-20261129-050500.xml"
    ]


def test_geocoder_local_fallback_without_network() -> None:
    res = geocode_address("הרצל 10", "תל אביב", allow_external=False)
    assert res is not None
    assert res.precision == "city"
    assert res.city == "תל אביב-יפו"
    assert 32.0 < res.lat < 32.2


def test_batch_upserts_and_sync_endpoints_with_prune(monkeypatch) -> None:
    # Ensure CRON_SECRET auth checks work cleanly
    monkeypatch.setenv("CRON_SECRET", "super_secret_cron_token_12345")
    client = TestClient(app)

    # Scheduled endpoint rejects missing/wrong secret
    assert client.post("/api/sync/scheduled").status_code == 401
    assert (
        client.post(
            "/api/sync/scheduled",
            headers={"Authorization": "Bearer wrong_secret"},
        ).status_code
        == 401
    )

    # Test init -> manual DB upsert with expired promo -> complete (auto-prune) -> status
    init_resp = client.post("/api/sync/init", json={"mode": "smart_radius"})
    assert init_resp.status_code == 200
    init_data = init_resp.json()
    run_id = init_data["run_id"]
    assert init_data["mode"] == "smart_radius"
    assert len(init_data["chains"]) >= 1

    # Unknown chain / run returns 404
    assert client.post(f"/api/sync/runs/{run_id}/chain/UNKNOWN_CHAIN_XYZ").status_code == 404
    assert client.post("/api/sync/runs/9999999/complete").status_code == 404

    # Upsert test store, price, and an expired promo then verify complete prunes it
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, chain_id FROM public.chains WHERE scraper_key = 'SHUFERSAL'")
            chain_row = cur.fetchone()
            chain_db_id = int(chain_row["id"])
            str(chain_row["chain_id"])

        stores = parse_stores_xml(
            b"<Root><ChainID>7290027600007</ChainID><SubChains><SubChain><SubChainID>1</SubChainID>"
            b"<Stores><Store><StoreID>99901</StoreID><StoreName>Test Branch</StoreName><City>5000</City></Store>"
            b"</Stores></SubChain></SubChains></Root>"
        )
        assert upsert_stores(conn, chain_db_id, stores) == 1
        conn.commit()

        # Verify SubChainID=000 fallback resolution works!
        resolved_id = resolve_store_db_id(conn, chain_db_id, "000", "099901")
        assert resolved_id is not None

        prices = parse_prices_xml(
            b"<Root><ChainID>7290027600007</ChainID><SubChainID>001</SubChainID><StoreID>99901</StoreID>"
            b"<Items><Item><ItemCode>7299999900001</ItemCode><ItemName>Test Milk 3%</ItemName>"
            b"<ItemPrice>7.50</ItemPrice></Item></Items></Root>"
        )
        assert upsert_products_and_prices(conn, resolved_id, prices.items) == 1

        # Insert one expired promo directly to test auto-pruning in complete
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.promotions (store_db_id, promotion_id, description, end_date)
                VALUES (%s, 'EXPIRED_TEST_PROMO', 'Old promo', NOW() - INTERVAL '2 days')
                ON CONFLICT (store_db_id, promotion_id) DO NOTHING
                """,
                (resolved_id,),
            )
        conn.commit()

    comp_resp = client.post(f"/api/sync/runs/{run_id}/complete")
    assert comp_resp.status_code == 200
    comp_data = comp_resp.json()
    assert comp_data["expired_promos_pruned"] >= 1

    status_resp = client.get("/api/sync/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["latest_run"]["id"] == run_id
    assert "db_stats" in status_data

    # Clean up test fixtures
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM public.stores WHERE store_id = '99901'")
        cur.execute("DELETE FROM public.products WHERE item_code = '7299999900001'")
        cur.execute("DELETE FROM public.sync_runs WHERE id = %s", (run_id,))
        conn.commit()


def test_cerberus_interleaving_and_cloud_unavailable_metadata() -> None:
    from app.ingestion.scraper_runner import CLOUD_BLOCKED_SCRAPER_KEYS
    from app.ingestion.sync_manager import _interleave_cerberus_chains

    sample = [
        {"scraper_key": "KING_STORE"},
        {"scraper_key": "SHUFERSAL"},
        {"scraper_key": "RAMI_LEVY"},
        {"scraper_key": "YOHANANOF"},
        {"scraper_key": "OSHER_AD"},
        {"scraper_key": "TIV_TAAM"},
        {"scraper_key": "SHUK_AHIR"},
    ]
    interleaved = _interleave_cerberus_chains(sample)
    keys = [c["scraper_key"] for c in interleaved]
    assert len(keys) == len(sample)
    # Non-Cerberus chains should not all be bunched at the beginning
    assert keys[0] == "KING_STORE"
    assert keys[1] == "RAMI_LEVY"
    assert "SHUFERSAL" in keys[2:5]

    client = TestClient(app)

    # /api/chains marks cloud-blocked chains clearly
    chains_resp = client.get("/api/chains")
    assert chains_resp.status_code == 200
    chains_by_key = {c["scraper_key"]: c for c in chains_resp.json()["chains"]}
    assert chains_by_key["MAHSANI_ASHUK_NEW_SOURCE"]["cloud_unavailable"] is True
    assert chains_by_key["MAHSANI_ASHUK_NEW_SOURCE"]["unavailable_reason"]
    assert chains_by_key["RAMI_LEVY"]["cloud_unavailable"] is False
    assert chains_by_key["RAMI_LEVY"]["is_cerberus"] is True

    # /api/sync/init (Update All) skips cloud-blocked chains automatically
    init_resp = client.post("/api/sync/init", json={"mode": "smart_radius"})
    assert init_resp.status_code == 200
    init_data = init_resp.json()
    queued_keys = {c["scraper_key"] for c in init_data["chains"]}
    assert queued_keys.isdisjoint(CLOUD_BLOCKED_SCRAPER_KEYS)
    assert "RAMI_LEVY" in queued_keys
    assert "SHUFERSAL" in queued_keys

    # /api/sync/status includes cloud_unavailable flag and puts blocked chains last
    status_resp = client.get("/api/sync/status")
    assert status_resp.status_code == 200
    logs = status_resp.json()["chain_logs"]
    blocked_flags = [bool(entry["cloud_unavailable"]) for entry in logs]
    assert blocked_flags == sorted(blocked_flags)
    assert any(blocked_flags)
    assert not all(blocked_flags)

    # Clean up test sync_run
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM public.sync_runs WHERE id = %s", (init_data["run_id"],))
        conn.commit()


def test_product_image_resolution_cache_and_fallbacks(monkeypatch) -> None:
    from app.services import image_service

    client = TestClient(app)

    # 1. Weighted/chain-prefixed item -> immediately returns none (no external lookup, no fallbacks)
    r_weighted = client.get("/api/products/7290027600007:102/image")
    assert r_weighted.status_code == 200
    assert r_weighted.json()["image_url"] is None
    assert r_weighted.json()["fallback_urls"] == []
    assert r_weighted.json()["source"] == "none"

    # 2. Seed two test EAN products: one found on Open Food Facts, one missing on OFF
    test_found = "7298888777701"
    test_missing = "7298888777702"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.products (item_code, canonical_name, normalized_text, image_url)
            VALUES (%s, 'Test Image Found', 'test image found', NULL),
                   (%s, 'Test Image Missing', 'test image missing', NULL)
            ON CONFLICT (item_code) DO UPDATE SET image_url = NULL
            """,
            (test_found, test_missing),
        )
        conn.commit()

    calls: list[str] = []

    async def fake_off_fetch(code: str) -> tuple[str | None, bool]:
        calls.append(code)
        if code == test_found:
            return "https://images.openfoodfacts.org/images/products/test_small.jpg", True
        return None, True

    monkeypatch.setattr(image_service, "_fetch_open_food_facts_image", fake_off_fetch)

    try:
        # First request hits OFF and caches URL in DB
        r1 = client.get(f"/api/products/{test_found}/image")
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["image_url"] == "https://images.openfoodfacts.org/images/products/test_small.jpg"
        assert d1["source"] == "open_food_facts"
        assert len(d1["fallback_urls"]) == 2
        assert calls == [test_found]

        # Second request serves directly from DB cache (no extra OFF call!)
        r2 = client.get(f"/api/products/{test_found}/image")
        assert r2.status_code == 200
        assert r2.json()["image_url"] == d1["image_url"]
        assert calls == [test_found]

        # Missing on OFF -> caches '' negative sentinel and returns Option 2 CDN fallbacks
        r3 = client.get(f"/api/products/{test_missing}/image")
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["image_url"] is None
        assert d3["source"] == "cdn_fallback"
        assert any("img.rami-levy.co.il" in u for u in d3["fallback_urls"])
        assert calls == [test_found, test_missing]

        # Repeat request for missing item hits negative cache (no extra OFF call!)
        r4 = client.get(f"/api/products/{test_missing}/image")
        assert r4.status_code == 200
        assert r4.json()["image_url"] is None
        assert calls == [test_found, test_missing]
    finally:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM public.products WHERE item_code = ANY(%s)",
                ([test_found, test_missing],),
            )
            conn.commit()
