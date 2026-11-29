"""Phase 1 Core Verification Tests (Schema, RLS, Pool, Cities, Config, Core APIs & PIN Guard)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from il_supermarket_scarper import ScraperFactory
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.api.auth import PIN_COOKIE_NAME, verify_pin_cookie
from app.config import DEFAULT_APP_SETTINGS, SEED_CHAINS
from app.db.cities import (
    get_all_cities,
    lookup_city_by_cbs,
    lookup_city_by_name,
    search_cities,
)
from app.db.connection import (
    build_pool_kwargs,
    close_pool,
    get_connection,
    get_pool,
    resolve_sslmode,
)
from app.db.seed import seed_all
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST_DB_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

EXPECTED_TABLES = {
    "chains",
    "stores",
    "products",
    "store_prices",
    "promotions",
    "promotion_items",
    "shopping_list_items",
    "store_preferences",
    "sync_runs",
    "sync_chain_logs",
    "app_settings",
}

EXPECTED_INDEXES = {
    "idx_stores_chain_db_id",
    "idx_stores_lat_lng",
    "idx_stores_name_city_trgm",
    "idx_products_normalized_trgm",
    "idx_store_prices_item_price",
    "idx_promotions_store_end_date",
    "idx_promotions_end_date",
    "idx_promotion_items_item_code",
    "idx_store_preferences_status",
    "idx_sync_runs_started_at",
}


@pytest.fixture(scope="session", autouse=True)
def ensure_database_url() -> None:
    if not os.environ.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = DEFAULT_TEST_DB_URL
    yield
    close_pool()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("FAMILY_ACCESS_PIN", raising=False)
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Schema, Extensions, RLS, Role Privileges & Indexes
# ---------------------------------------------------------------------------


def test_schema_tables_rls_and_role_privileges() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            """
        )
        rows = {r["table_name"]: r["rls_enabled"] for r in cur.fetchall()}

        assert EXPECTED_TABLES.issubset(rows.keys()), (
            f"Missing tables: {EXPECTED_TABLES - rows.keys()}"
        )
        for tbl in EXPECTED_TABLES:
            assert rows[tbl] is True, f"RLS is NOT enabled on public.{tbl}"

        # Verify anon and authenticated have ZERO table privileges on all 11 tables
        for role in ("anon", "authenticated"):
            for tbl in EXPECTED_TABLES:
                for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                    cur.execute(
                        "SELECT has_table_privilege(%s, %s, %s) AS allowed",
                        (role, f"public.{tbl}", priv),
                    )
                    assert cur.fetchone()["allowed"] is False, (
                        f"Role {role} unexpectedly has {priv} on public.{tbl}"
                    )

        # Verify service_role RLS policies exist on all 11 tables and NO policies grant anon/authenticated/public
        cur.execute(
            """
            SELECT tablename, policyname, roles
            FROM pg_policies
            WHERE schemaname = 'public'
            """
        )
        policies = cur.fetchall()
        tables_with_service_policy: set[str] = set()
        for pol in policies:
            role_set = set(pol["roles"])
            assert "anon" not in role_set
            assert "authenticated" not in role_set
            assert "public" not in role_set
            if "service_role" in role_set:
                tables_with_service_policy.add(pol["tablename"])

        assert tables_with_service_policy == EXPECTED_TABLES


def test_runtime_role_execution_service_role_allowed_and_anon_authenticated_denied() -> None:
    """Verify actual SQL execution under SET LOCAL ROLE inside rolled-back transactions."""
    with get_connection() as conn:
        # service_role MUST be able to SELECT from all 11 public tables
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE service_role")
                for tbl in sorted(EXPECTED_TABLES):
                    cur.execute(f"SELECT count(*) AS cnt FROM public.{tbl}")
                    row = cur.fetchone()
                    assert row is not None and int(row["cnt"]) >= 0
        finally:
            conn.rollback()

        # anon and authenticated MUST fail with InsufficientPrivilege on all 11 public tables
        for denied_role in ("anon", "authenticated"):
            for tbl in sorted(EXPECTED_TABLES):
                try:
                    with conn.cursor() as cur:
                        cur.execute(f"SET LOCAL ROLE {denied_role}")
                        with pytest.raises(psycopg.errors.InsufficientPrivilege):
                            cur.execute(f"SELECT count(*) FROM public.{tbl}")
                finally:
                    conn.rollback()


def test_pg_trgm_in_extensions_schema_and_indexes() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.extname, n.nspname AS schema_name
            FROM pg_extension e
            JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'pg_trgm'
            """
        )
        ext = cur.fetchone()
        assert ext is not None, "pg_trgm extension not installed"
        assert ext["schema_name"] == "extensions", (
            f"pg_trgm must be in extensions schema, found {ext['schema_name']}"
        )

        # Verify extensions.similarity works
        cur.execute("SELECT extensions.similarity('קוטג 5%', 'קוטג 5% תנובה') AS sim")
        assert float(cur.fetchone()["sim"]) > 0.3

        # Verify all expected indexes exist and GIN indexes use extensions.gin_trgm_ops
        cur.execute(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public'
            """
        )
        indexes = {r["indexname"]: r["indexdef"] for r in cur.fetchall()}
        assert EXPECTED_INDEXES.issubset(indexes.keys()), (
            f"Missing indexes: {EXPECTED_INDEXES - indexes.keys()}"
        )
        assert "gin_trgm_ops" in indexes["idx_products_normalized_trgm"]
        assert "gin_trgm_ops" in indexes["idx_stores_name_city_trgm"]


def test_promotion_items_v2_override_columns_and_identity_pks() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'promotion_items'
            """
        )
        cols = {r["column_name"]: r["is_nullable"] for r in cur.fetchall()}
        for v2_col in (
            "min_qty",
            "max_qty",
            "discounted_price",
            "discount_rate",
            "reward_type",
            "min_purchase_amount",
        ):
            assert v2_col in cols, f"Missing v2 column promotion_items.{v2_col}"
            assert cols[v2_col] == "YES"

        # Verify identity columns on integer PK tables
        cur.execute(
            """
            SELECT c.relname, a.attidentity
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND a.attname = 'id' AND a.attnum > 0
            """
        )
        id_cols = {r["relname"]: r["attidentity"] for r in cur.fetchall()}
        for tbl in (
            "chains",
            "stores",
            "promotions",
            "shopping_list_items",
            "store_preferences",
            "sync_runs",
            "sync_chain_logs",
        ):
            assert id_cols.get(tbl) == "a", (
                f"public.{tbl}.id should be GENERATED ALWAYS AS IDENTITY"
            )


# ---------------------------------------------------------------------------
# 2. Idempotent Seeding & ScraperFactory Validation
# ---------------------------------------------------------------------------


def test_seeded_chains_match_scraper_factory_and_seed_is_idempotent() -> None:
    available = set(ScraperFactory.all_scrapers_name())
    assert len(SEED_CHAINS) == 18

    for chain in SEED_CHAINS:
        key = chain["scraper_key"]
        assert key in available, f"{key} is not a valid ScraperFactory key"
        cls = ScraperFactory.get(key)
        assert cls is not None

    with get_connection() as conn:
        # Re-running seed_all must insert 0 duplicates
        counts = seed_all(conn)
        assert counts["chains_inserted"] == 0
        assert counts["settings_inserted"] == 0

        with conn.cursor() as cur:
            cur.execute("SELECT scraper_key FROM public.chains")
            db_keys = {r["scraper_key"] for r in cur.fetchall()}
            assert db_keys == {c["scraper_key"] for c in SEED_CHAINS}


# ---------------------------------------------------------------------------
# 3. Static Config & Israeli Cities Dataset Verification
# ---------------------------------------------------------------------------


def test_vercel_json_and_env_example_compliance() -> None:
    vercel_cfg = json.loads((REPO_ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert "experimentalServices" not in vercel_cfg
    assert vercel_cfg.get("fluid") is True
    assert "services" in vercel_cfg
    assert vercel_cfg["services"]["frontend"]["root"] == "frontend"
    assert vercel_cfg["services"]["frontend"]["framework"] == "nextjs"
    backend_svc = vercel_cfg["services"]["backend"]
    assert backend_svc["root"] == "backend"
    assert backend_svc["entrypoint"] == "app.main:app"
    fn_cfg = backend_svc["functions"]["app/main.py"]
    assert fn_cfg["maxDuration"] == 300
    assert "memory" not in fn_cfg
    assert "excludeFiles" in fn_cfg
    assert "edge" not in json.dumps(vercel_cfg).lower()

    rewrites = vercel_cfg["rewrites"]
    assert rewrites[0] == {"source": "/api/(.*)", "destination": {"service": "backend"}}
    assert rewrites[1] == {"source": "/(.*)", "destination": {"service": "frontend"}}

    sched = vercel_cfg["schedules"]["daily-smart-sync"]
    assert sched["path"] == "/api/sync/scheduled"
    assert sched["requestMethod"] == "POST"
    assert sched["timezone"] == "Asia/Jerusalem"

    env_text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for required_var in (
        "DATABASE_URL=",
        "SUPABASE_URL=",
        "SUPABASE_PUBLISHABLE_KEY=",
        "SUPABASE_SECRET_KEY=",
        "CRON_SECRET=",
        "FAMILY_ACCESS_PIN=",
        "GOOGLE_MAPS_API_KEY=",
    ):
        assert required_var in env_text
    # No NEXT_PUBLIC_ secret assignments
    for line in env_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            assert not stripped.startswith("NEXT_PUBLIC_")


def test_israel_cities_dataset_integrity_and_lookups() -> None:
    cities = get_all_cities()
    assert len(cities) >= 110

    seen_cbs: set[str] = set()
    for city in cities:
        cbs = str(city["cbs_code"]).strip()
        assert cbs.isdigit()
        assert cbs not in seen_cbs, f"Duplicate cbs_code: {cbs}"
        seen_cbs.add(cbs)
        assert 29.4 <= float(city["lat"]) <= 33.4, f"Invalid lat for {city['name_he']}"
        assert 34.2 <= float(city["lng"]) <= 35.9, f"Invalid lng for {city['name_he']}"
        assert city["name_he"] and city["name_en"]

    # Check official Israel CBS locality codes explicitly (including all corrected entries)
    required_cbs = {
        "3000": "ירושלים",
        "5000": "תל אביב-יפו",
        "4000": "חיפה",
        "6400": "הרצליה",
        "8300": "ראשון לציון",
        "2530": "באר יעקב",
        "2710": "אום אל-פחם",
        "7500": "סח'נין",
        "6800": "קריית אתא",
        "2800": "קריית שמונה",
        "2650": "רמת השרון",
        "2560": "ערד",
        "1034": "קריית מלאכי",
        "1063": "מעלות-תרשיחא",
        "3616": "מעלה אדומים",
        "1161": "רהט",
        "9800": "בנימינה-גבעת עדה",
        "2720": "טירה",
        "6000": "באקה אל-גרבייה",
        "637": "ערערה",
        "1192": "ערערה בנגב",
        "489": "דבורייה",
        "537": "פוריידיס",
        "638": "קלנסווה",
    }
    for code, expected_he in required_cbs.items():
        match = lookup_city_by_cbs(code)
        assert match is not None, f"CBS code {code} missing"
        assert match["name_he"] == expected_he

    # Leading-zero CBS lookup, separate Ar'ara lookups, & address lookup
    assert lookup_city_by_cbs("0489")["name_he"] == "דבורייה"
    assert lookup_city_by_name("הרצל 15, תל אביב")["cbs_code"] == "5000"
    assert lookup_city_by_name("חיפה")["cbs_code"] == "4000"
    assert lookup_city_by_name("ערערה")["cbs_code"] == "637"
    assert lookup_city_by_name("ערערה בנגב")["cbs_code"] == "1192"
    assert any(c["cbs_code"] == "8300" for c in search_cities("ראשון"))

    # Hebrew niqqud, geresh, and gershayim normalization across lookup and search
    hebrew_variants = [
        ("ת״א", "5000"),
        ('ת"א', "5000"),
        ("פ״ת", "7900"),
        ("ראשל״צ", "8300"),
        ("חֵיפָה", "4000"),
        ("תֵּל אָבִיב", "5000"),
        ("סח׳נין", "7500"),
    ]
    for query, expected_cbs in hebrew_variants:
        looked_up = lookup_city_by_name(query)
        assert looked_up is not None, f"lookup_city_by_name failed for {query!r}"
        assert looked_up["cbs_code"] == expected_cbs, (
            f"lookup_city_by_name({query!r}) returned {looked_up['cbs_code']}, expected {expected_cbs}"
        )
        searched = search_cities(query)
        assert searched, f"search_cities returned empty for {query!r}"
        assert searched[0]["cbs_code"] == expected_cbs, (
            f"search_cities({query!r}) top match was {searched[0]['cbs_code']}, expected {expected_cbs}"
        )


# ---------------------------------------------------------------------------
# 4. PgBouncer-Safe Connection Pool Configuration
# ---------------------------------------------------------------------------


def test_connection_pool_kwargs_and_sslmode_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    supa_dsn = "postgresql://postgres.projref:secret@aws-0-eu-central-1.pooler.supabase.com:6543/postgres"
    supa_kwargs = build_pool_kwargs(supa_dsn)
    assert supa_kwargs["prepare_threshold"] is None
    assert supa_kwargs["sslmode"] == "require"
    assert supa_kwargs["row_factory"] is dict_row
    assert supa_kwargs["keepalives"] == 1

    local_dsn = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
    local_kwargs = build_pool_kwargs(local_dsn)
    assert local_kwargs["prepare_threshold"] is None
    assert local_kwargs["sslmode"] == "prefer"

    assert resolve_sslmode(local_dsn, explicit_sslmode="disable") == "disable"
    assert resolve_sslmode(f"{supa_dsn}?sslmode=verify-full") is None

    # Runtime DATABASE_SSLMODE change must cleanly recreate the pool
    monkeypatch.setenv("DATABASE_SSLMODE", "prefer")
    pool_prefer = get_pool()
    monkeypatch.setenv("DATABASE_SSLMODE", "disable")
    pool_disable = get_pool()
    assert pool_disable is not pool_prefer
    assert pool_prefer.closed is True
    monkeypatch.delenv("DATABASE_SSLMODE", raising=False)
    close_pool()


# ---------------------------------------------------------------------------
# 5. FastAPI Core Endpoints (/api/health, /api/chains, /api/settings)
# ---------------------------------------------------------------------------


def test_health_endpoint_ok(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["db_connected"] is True
    assert data["pin_required"] is False
    assert data["pin_authenticated"] is True
    assert data["stats"]["chains"] == 18
    for key in ("chains", "stores", "products", "store_prices", "active_promos"):
        assert isinstance(data["stats"][key], int)


def test_health_endpoint_503_does_not_leak_dsn(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_conn() -> Any:
        raise psycopg.OperationalError("connection refused to postgresql://user:SUPER_SECRET@host:6543/db")

    monkeypatch.setattr("app.main.get_connection", broken_conn)
    resp = client.get("/api/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "error"
    assert body["db_connected"] is False
    assert "SUPER_SECRET" not in resp.text
    assert "postgresql://" not in resp.text


def test_chains_list_and_patch_toggle_with_restore(client: TestClient) -> None:
    resp = client.get("/api/chains")
    assert resp.status_code == 200
    chains = resp.json()["chains"]
    assert len(chains) == 18
    king = next(c for c in chains if c["scraper_key"] == "KING_STORE")
    original_enabled = king["enabled"]
    initial_stores_count = king["stores_count"]
    assert initial_stores_count >= 0

    try:
        patch_resp = client.patch(f"/api/chains/{king['id']}", json={"enabled": not original_enabled})
        assert patch_resp.status_code == 200
        assert patch_resp.json()["enabled"] is (not original_enabled)
        assert patch_resp.json()["stores_count"] == initial_stores_count
    finally:
        restore_resp = client.patch(f"/api/chains/{king['id']}", json={"enabled": original_enabled})
        assert restore_resp.status_code == 200
        assert restore_resp.json()["enabled"] is original_enabled

    missing_resp = client.patch("/api/chains/9999999", json={"enabled": False})
    assert missing_resp.status_code == 404


def test_settings_get_put_auto_geocode_validation_and_restore(client: TestClient) -> None:
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    initial_data = initial.json()
    for key in DEFAULT_APP_SETTINGS:
        assert key in initial_data

    try:
        # Valid partial update + home_address auto-resolution via israel_cities.json
        upd = client.put(
            "/api/settings",
            json={
                "home_address": "הרצל 10, חיפה",
                "sync_radius_km": 15,
                "favorite_item_tolerance_nis": 3.5,
                "favorite_basket_tolerance_nis": 12.0,
            },
        )
        assert upd.status_code == 200
        upd_data = upd.json()
        assert upd_data["sync_radius_km"] == 15
        assert upd_data["favorite_item_tolerance_nis"] == 3.5
        assert upd_data["favorite_basket_tolerance_nis"] == 12.0
        assert "חיפה" in upd_data["geocoded_address"]
        assert pytest.approx(upd_data["home_lat"], abs=0.05) == 32.794
        assert pytest.approx(upd_data["home_lng"], abs=0.05) == 34.9896

        # Validation failures (422)
        assert client.put("/api/settings", json={"favorite_item_tolerance_nis": -1.0}).status_code == 422
        assert client.put("/api/settings", json={"favorite_basket_tolerance_nis": -0.5}).status_code == 422
        assert client.put("/api/settings", json={"sync_radius_km": 0}).status_code == 422
        assert client.put("/api/settings", json={"sync_radius_km": -5}).status_code == 422
        assert client.put("/api/settings", json={"sync_radius_km": 999}).status_code == 422
        assert client.put("/api/settings", json={"home_lat": 95.0}).status_code == 422

        # Explicit null rejection on non-nullable fields (422 without corrupting DB)
        for non_null_field in (
            "home_address",
            "sync_radius_km",
            "auto_sync_enabled",
            "favorite_priority_enabled",
            "favorite_item_tolerance_nis",
            "favorite_basket_tolerance_nis",
        ):
            null_resp = client.put("/api/settings", json={non_null_field: None})
            assert null_resp.status_code == 422, f"{non_null_field}=null must be rejected with 422"

        # DB values remain intact after rejected explicit nulls
        after_nulls = client.get("/api/settings").json()
        assert after_nulls["sync_radius_km"] == 15
        assert after_nulls["home_address"] == "הרצל 10, חיפה"
        assert after_nulls["favorite_item_tolerance_nis"] == 3.5

        # Raw JSON NaN / Infinity / -Infinity must return HTTP 422 (never 500)
        for raw_body in (
            '{"sync_radius_km": NaN}',
            '{"sync_radius_km": Infinity}',
            '{"sync_radius_km": -Infinity}',
            '{"home_lat": NaN}',
        ):
            raw_resp = client.put(
                "/api/settings",
                content=raw_body,
                headers={"Content-Type": "application/json"},
            )
            assert raw_resp.status_code == 422, f"Expected 422 for raw JSON {raw_body}"

        # Explicit null home_lat/home_lng clears coordinates when address is not being geocoded
        cleared = client.put("/api/settings", json={"home_lat": None, "home_lng": None})
        assert cleared.status_code == 200
        assert cleared.json()["home_lat"] is None
        assert cleared.json()["home_lng"] is None

        # Explicit null home_lat/home_lng WITH home_address triggers auto-geocoding
        regeocoded = client.put(
            "/api/settings",
            json={"home_address": "חיפה", "home_lat": None, "home_lng": None},
        )
        assert regeocoded.status_code == 200
        regeo_data = regeocoded.json()
        assert regeo_data["geocoded_address"] == "חיפה"
        assert pytest.approx(regeo_data["home_lat"], abs=0.01) == 32.794
        assert pytest.approx(regeo_data["home_lng"], abs=0.01) == 34.9896
    finally:
        # Restore exact initial defaults directly so DB stays spotless
        with get_connection() as conn:
            with conn.cursor() as cur:
                for key, val in DEFAULT_APP_SETTINGS.items():
                    cur.execute(
                        "UPDATE public.app_settings SET value = %s, updated_at = NOW() WHERE key = %s",
                        (Jsonb(val), key),
                    )
            conn.commit()


# ---------------------------------------------------------------------------
# 6. Optional FAMILY_ACCESS_PIN Guard
# ---------------------------------------------------------------------------


def test_family_access_pin_disabled_when_unset(client: TestClient) -> None:
    assert client.get("/api/chains").status_code == 200
    resp = client.post("/api/auth/pin", json={"pin": "anything"})
    assert resp.status_code == 200
    assert resp.json() == {"authenticated": True, "pin_required": False}


def test_family_access_pin_enforcement_cookie_and_forgery(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_pin = "482910"
    monkeypatch.setenv("FAMILY_ACCESS_PIN", secret_pin)

    with TestClient(app) as c:
        # Exempt route /api/health works and reports pin_required=True, pin_authenticated=False
        health_before = c.get("/api/health")
        assert health_before.status_code == 200
        assert health_before.json()["pin_required"] is True
        assert health_before.json()["pin_authenticated"] is False

        # Protected routes rejected with 401
        unauth_chains = c.get("/api/chains")
        assert unauth_chains.status_code == 401
        assert unauth_chains.json()["detail"] == "PIN required"
        assert c.get("/api/settings").status_code == 401

        # Wrong PIN -> 401
        bad_pin = c.post("/api/auth/pin", json={"pin": "000000"})
        assert bad_pin.status_code == 401
        assert bad_pin.json()["detail"] == "Invalid PIN"

        # Non-ASCII Hebrew PIN -> clean 401 (never TypeError / 500)
        hebrew_pin = c.post("/api/auth/pin", json={"pin": "אבגד"})
        assert hebrew_pin.status_code == 401
        assert hebrew_pin.json()["detail"] == "Invalid PIN"

        # Non-ASCII cookie (Hebrew helper check + raw non-ASCII HTTP Cookie header) -> clean 401
        assert verify_pin_cookie("אבגד", secret_pin) is False
        non_ascii_cookie_resp = c.get(
            "/api/chains",
            headers={b"cookie": f"{PIN_COOKIE_NAME}=אבגד".encode()},
        )
        assert non_ascii_cookie_resp.status_code == 401

        # Forged cookie -> 401
        c.cookies.set(PIN_COOKIE_NAME, "forged-invalid-signature")
        assert c.get("/api/chains").status_code == 401
        c.cookies.clear()

        # Valid PIN -> 200 + HttpOnly signed cookie (must NOT contain raw PIN)
        ok_pin = c.post("/api/auth/pin", json={"pin": secret_pin})
        assert ok_pin.status_code == 200
        assert ok_pin.json() == {"authenticated": True, "pin_required": True}
        set_cookie_header = ok_pin.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie_header
        assert "SameSite=lax" in set_cookie_header or "samesite=lax" in set_cookie_header.lower()
        assert secret_pin not in set_cookie_header

        # Authenticated requests succeed and /api/health reflects pin_authenticated=True
        assert c.get("/api/chains").status_code == 200
        assert c.get("/api/settings").status_code == 200
        health_after = c.get("/api/health")
        assert health_after.status_code == 200
        assert health_after.json()["pin_authenticated"] is True
