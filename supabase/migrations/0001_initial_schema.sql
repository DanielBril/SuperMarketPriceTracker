-- =============================================================================
-- SuperMarketPriceTracker — Initial Schema Migration (0001_initial_schema.sql)
-- PostgreSQL 16+ / Supabase compatible, idempotent, zero-advisor-warning RLS
-- =============================================================================

-- 1. Extensions (installed in `extensions` schema to satisfy Supabase advisor 0014)
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions;

-- 2. Tables (11 public tables)

-- 2.1 Chains
CREATE TABLE IF NOT EXISTS public.chains (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chain_id TEXT UNIQUE,
    scraper_key TEXT UNIQUE NOT NULL,
    name_he TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_synced_at TIMESTAMPTZ,
    last_error TEXT
);

-- 2.2 Stores
CREATE TABLE IF NOT EXISTS public.stores (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chain_db_id BIGINT NOT NULL REFERENCES public.chains(id) ON DELETE CASCADE,
    store_id TEXT NOT NULL,
    sub_chain_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    city TEXT,
    address TEXT,
    zip_code TEXT,
    lat DOUBLE PRECISION,
    lng DOUBLE PRECISION,
    geocode_precision TEXT NOT NULL DEFAULT 'missing'
        CHECK (geocode_precision IN ('exact', 'city', 'missing')),
    UNIQUE (chain_db_id, sub_chain_id, store_id)
);

-- 2.3 Products
CREATE TABLE IF NOT EXISTS public.products (
    item_code TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    manufacturer TEXT,
    quantity NUMERIC(10,3),
    unit_of_measure TEXT,
    is_weighted BOOLEAN NOT NULL DEFAULT FALSE,
    normalized_text TEXT NOT NULL
);

-- 2.4 Store Prices
CREATE TABLE IF NOT EXISTS public.store_prices (
    store_db_id BIGINT NOT NULL REFERENCES public.stores(id) ON DELETE CASCADE,
    item_code TEXT NOT NULL REFERENCES public.products(item_code) ON DELETE CASCADE,
    price NUMERIC(10,2) NOT NULL,
    unit_price NUMERIC(10,2),
    item_name_in_store TEXT,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (store_db_id, item_code)
);

-- 2.5 Promotions
CREATE TABLE IF NOT EXISTS public.promotions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    store_db_id BIGINT NOT NULL REFERENCES public.stores(id) ON DELETE CASCADE,
    promotion_id TEXT NOT NULL,
    description TEXT,
    start_date TIMESTAMPTZ,
    end_date TIMESTAMPTZ,
    min_qty NUMERIC(10,3),
    max_qty NUMERIC(10,3),
    discounted_price NUMERIC(10,2),
    discount_rate NUMERIC(6,2),
    reward_type INTEGER,
    club_only BOOLEAN NOT NULL DEFAULT FALSE,
    min_purchase_amount NUMERIC(10,2),
    UNIQUE (store_db_id, promotion_id)
);

-- 2.6 Promotion Items (includes nullable 2026 XML v2 item-level pricing overrides)
CREATE TABLE IF NOT EXISTS public.promotion_items (
    promotion_db_id BIGINT NOT NULL REFERENCES public.promotions(id) ON DELETE CASCADE,
    item_code TEXT NOT NULL,
    min_qty NUMERIC(10,3),
    max_qty NUMERIC(10,3),
    discounted_price NUMERIC(10,2),
    discount_rate NUMERIC(6,2),
    reward_type INTEGER,
    min_purchase_amount NUMERIC(10,2),
    PRIMARY KEY (promotion_db_id, item_code)
);

-- 2.7 Shopping List Items
CREATE TABLE IF NOT EXISTS public.shopping_list_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label TEXT NOT NULL,
    match_type TEXT NOT NULL CHECK (match_type IN ('barcode', 'query')),
    item_code TEXT,
    search_query TEXT,
    category TEXT NOT NULL DEFAULT 'אחר',
    quantity NUMERIC(10,2) NOT NULL DEFAULT 1 CHECK (quantity > 0),
    is_selected BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2.8 Store Preferences (keyed by official chain/subchain/store IDs to survive re-syncs)
CREATE TABLE IF NOT EXISTS public.store_preferences (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chain_id TEXT NOT NULL,
    sub_chain_id TEXT NOT NULL DEFAULT '',
    store_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('favorite', 'blacklisted')),
    note TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (chain_id, sub_chain_id, store_id)
);

-- 2.9 Sync Runs
CREATE TABLE IF NOT EXISTS public.sync_runs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('smart_radius', 'full', 'hourly_delta')),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    chains_total INTEGER NOT NULL DEFAULT 0,
    chains_done INTEGER NOT NULL DEFAULT 0,
    stores_count INTEGER NOT NULL DEFAULT 0,
    prices_count INTEGER NOT NULL DEFAULT 0,
    promos_count INTEGER NOT NULL DEFAULT 0
);

-- 2.10 Sync Chain Logs
CREATE TABLE IF NOT EXISTS public.sync_chain_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES public.sync_runs(id) ON DELETE CASCADE,
    scraper_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    stores_synced INTEGER NOT NULL DEFAULT 0,
    prices_upserted INTEGER NOT NULL DEFAULT 0,
    promos_upserted INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    duration_ms INTEGER,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, scraper_key)
);

-- 2.11 App Settings
CREATE TABLE IF NOT EXISTS public.app_settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Indexes (FK coverage, Bounding Box, GIN trigram Hebrew search, active promos, prefs)
CREATE INDEX IF NOT EXISTS idx_stores_chain_db_id
    ON public.stores (chain_db_id);

CREATE INDEX IF NOT EXISTS idx_stores_lat_lng
    ON public.stores (lat, lng);

CREATE INDEX IF NOT EXISTS idx_stores_name_city_trgm
    ON public.stores USING GIN ((name || ' ' || COALESCE(city, '')) extensions.gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_products_normalized_trgm
    ON public.products USING GIN (normalized_text extensions.gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_store_prices_item_price
    ON public.store_prices (item_code, price);

CREATE INDEX IF NOT EXISTS idx_promotions_store_end_date
    ON public.promotions (store_db_id, end_date);

CREATE INDEX IF NOT EXISTS idx_promotions_end_date
    ON public.promotions (end_date);

CREATE INDEX IF NOT EXISTS idx_promotion_items_item_code
    ON public.promotion_items (item_code);

CREATE INDEX IF NOT EXISTS idx_store_preferences_status
    ON public.store_preferences (status);

CREATE INDEX IF NOT EXISTS idx_sync_runs_started_at
    ON public.sync_runs (started_at DESC);

-- 4. Row Level Security (Zero-finding Supabase advisor pattern on all 11 public tables)
-- Backend connects server-side via DATABASE_URL; PUBLIC, anon & authenticated have zero grants,
-- while service_role receives explicit schema, table, and sequence grants.

-- chains
ALTER TABLE public.chains ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.chains FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "chains_service_role_all" ON public.chains;
CREATE POLICY "chains_service_role_all"
    ON public.chains FOR ALL TO service_role USING (true) WITH CHECK (true);

-- stores
ALTER TABLE public.stores ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.stores FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "stores_service_role_all" ON public.stores;
CREATE POLICY "stores_service_role_all"
    ON public.stores FOR ALL TO service_role USING (true) WITH CHECK (true);

-- products
ALTER TABLE public.products ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.products FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "products_service_role_all" ON public.products;
CREATE POLICY "products_service_role_all"
    ON public.products FOR ALL TO service_role USING (true) WITH CHECK (true);

-- store_prices
ALTER TABLE public.store_prices ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.store_prices FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "store_prices_service_role_all" ON public.store_prices;
CREATE POLICY "store_prices_service_role_all"
    ON public.store_prices FOR ALL TO service_role USING (true) WITH CHECK (true);

-- promotions
ALTER TABLE public.promotions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.promotions FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "promotions_service_role_all" ON public.promotions;
CREATE POLICY "promotions_service_role_all"
    ON public.promotions FOR ALL TO service_role USING (true) WITH CHECK (true);

-- promotion_items
ALTER TABLE public.promotion_items ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.promotion_items FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "promotion_items_service_role_all" ON public.promotion_items;
CREATE POLICY "promotion_items_service_role_all"
    ON public.promotion_items FOR ALL TO service_role USING (true) WITH CHECK (true);

-- shopping_list_items
ALTER TABLE public.shopping_list_items ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.shopping_list_items FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "shopping_list_items_service_role_all" ON public.shopping_list_items;
CREATE POLICY "shopping_list_items_service_role_all"
    ON public.shopping_list_items FOR ALL TO service_role USING (true) WITH CHECK (true);

-- store_preferences
ALTER TABLE public.store_preferences ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.store_preferences FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "store_preferences_service_role_all" ON public.store_preferences;
CREATE POLICY "store_preferences_service_role_all"
    ON public.store_preferences FOR ALL TO service_role USING (true) WITH CHECK (true);

-- sync_runs
ALTER TABLE public.sync_runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.sync_runs FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "sync_runs_service_role_all" ON public.sync_runs;
CREATE POLICY "sync_runs_service_role_all"
    ON public.sync_runs FOR ALL TO service_role USING (true) WITH CHECK (true);

-- sync_chain_logs
ALTER TABLE public.sync_chain_logs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.sync_chain_logs FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "sync_chain_logs_service_role_all" ON public.sync_chain_logs;
CREATE POLICY "sync_chain_logs_service_role_all"
    ON public.sync_chain_logs FOR ALL TO service_role USING (true) WITH CHECK (true);

-- app_settings
ALTER TABLE public.app_settings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.app_settings FROM PUBLIC, anon, authenticated;
DROP POLICY IF EXISTS "app_settings_service_role_all" ON public.app_settings;
CREATE POLICY "app_settings_service_role_all"
    ON public.app_settings FOR ALL TO service_role USING (true) WITH CHECK (true);

GRANT USAGE ON SCHEMA public, extensions TO service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;

-- 5. Idempotent Seed Data: 18 verified il-supermarket-scraper==1.1.3 chains
INSERT INTO public.chains (chain_id, scraper_key, name_he, enabled) VALUES
    ('7290058108879', 'KING_STORE', 'קינג סטור', TRUE),
    ('7290027600007', 'SHUFERSAL', 'שופרסל', TRUE),
    ('7290058140886', 'RAMI_LEVY', 'רמי לוי', TRUE),
    ('7290803800003', 'YOHANANOF', 'יוחננוף', TRUE),
    ('7290103152017', 'OSHER_AD', 'אושר עד', TRUE),
    ('7290696200003', 'VICTORY_NEW_SOURCE', 'ויקטורי', TRUE),
    ('7290661400001', 'MAHSANI_ASHUK_NEW_SOURCE', 'מחסני השוק', TRUE),
    ('7290055700007', 'YAYNO_BITAN_AND_CARREFOUR', 'קרפור / יינות ביתן', TRUE),
    ('7290873255550', 'TIV_TAAM', 'טיב טעם', TRUE),
    ('7290526500006', 'SALACH_DABACH', 'סאלח דבאח', TRUE),
    ('7290172900007', 'SUPER_PHARM', 'סופר-פארם', TRUE),
    ('7290639000004', 'STOP_MARKET', 'סטופ מרקט', TRUE),
    ('7290876100000', 'FRESH_MARKET_AND_SUPER_DOSH', 'פרשמרקט', TRUE),
    ('7291059100008', 'POLIZER', 'פוליצר', TRUE),
    ('7290058160839', 'NETIV_HASED', 'נתיב החסד', TRUE),
    ('7290058148776', 'SHUK_AHIR', 'שוק העיר', TRUE),
    ('7290785400000', 'KESHET', 'קשת טעמים', TRUE),
    ('7290700100008', 'HAZI_HINAM', 'חצי חינם', TRUE)
ON CONFLICT (scraper_key) DO NOTHING;

-- 6. Idempotent Seed Data: Default App Settings
INSERT INTO public.app_settings (key, value) VALUES
    ('home_lat', 'null'::jsonb),
    ('home_lng', 'null'::jsonb),
    ('home_address', '""'::jsonb),
    ('sync_radius_km', '25'::jsonb),
    ('auto_sync_enabled', 'false'::jsonb),
    ('favorite_priority_enabled', 'true'::jsonb),
    ('favorite_item_tolerance_nis', '2.5'::jsonb),
    ('favorite_basket_tolerance_nis', '10.0'::jsonb)
ON CONFLICT (key) DO NOTHING;
