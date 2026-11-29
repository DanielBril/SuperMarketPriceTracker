# SuperMarketPriceTracker (סופר-חכם)

Responsive Hebrew RTL web application (Desktop + Mobile + PWA) for comparing Israeli supermarket prices, discovering active branch promotions, and optimizing multi-branch family shopping lists using official **Israeli Price Transparency Law** XML feeds.

Built natively for **Vercel Services** (Next.js 15 frontend + FastAPI Python 3.12 backend on Fluid Compute) and **Supabase PostgreSQL** (`pg_trgm` GIN search + strict Row Level Security).

---

## Architecture

```text
Vercel Project (single vercel.json, Fluid Compute)
├── frontend/  (Next.js 15 App Router, React 19, TypeScript, Tailwind CSS, Heebo RTL + PWA)
│   └── Same-origin /api/* rewrite ──► backend
└── backend/   (FastAPI, Pydantic v2, Python 3.12, psycopg[binary,pool])
    ├── Supabase PostgreSQL (Transaction Pooler :6543, prepare_threshold=None, pg_trgm, RLS)
    └── il-supermarket-scraper (ephemeral /tmp/dumps/<run_id>/ with immediate cleanup)
        + streaming lxml v1/v2 XML parser + Nominatim/Google cached geocoder
```

### Key Features
- **Single Product Search (`/`)**: Instant `pg_trgm` Hebrew autocomplete, GPS + manual city selector + `5 / 15 / 25 / All` km radius filter, active promo effective pricing, golden-glow favorite highlights + shortcut banner, quick ⭐ favorite / 🚫 blacklist buttons with Undo toast, Waze & Google Maps links.
- **Hot Promotions (`/promotions`)**: Ranks nearby non-blacklisted branches by `promo_score` (20%+ hot deals count, top-20 avg discount, favorite bonus) with Top-4 deal previews, plus per-branch search & sorting (`discount_pct`, `savings_nis`, `price`) filtering `<5%`, `>85%`, and expired noise.
- **Persistent Shopping List & K-Branch Optimizer (`/shopping-list`)**: DB-persisted list across devices, 8 Hebrew categories, 1-tap trip selection, exact barcode or free-text query matching (essential for produce/weighted items), exact subset solver for `K <= 3`, Greedy Marginal Gain + 1-Swap Local Search for `K >= 4`, unlimited mode, configurable favorite tolerance, transparent missing-items box, interactive in-store checklists, and WhatsApp share/copy export.
- **Serverless Per-Chain Sync & Settings (`/sync`)**: Stateless pipeline (`POST /api/sync/init` -> `POST /api/sync/runs/{id}/chain/{key}` -> `POST /api/sync/runs/{id}/complete`) defaulting to **Smart Radius Sync** + automatic expired-promo pruning, Favorites & Blacklist manager, tolerance controls, home address auto-geocoding, and per-chain toggles across 18 verified chains (including `KING_STORE`, `SHUFERSAL`, `RAMI_LEVY`, `YOHANANOF`, `OSHER_AD`, `VICTORY_NEW_SOURCE`, `MAHSANI_ASHUK_NEW_SOURCE`, `YAYNO_BITAN_AND_CARREFOUR`, `TIV_TAAM`, `SALACH_DABACH`, `SUPER_PHARM`, etc.).

---

## Environment Variables

Copy `.env.example` to `.env.local` (or run `neon deploy` to pull Neon variables automatically) and configure the same variables in Vercel Project Settings (**never** prefix secrets with `NEXT_PUBLIC_`):

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes | Pooled PostgreSQL URI — Neon `-pooler` connection string (recommended) or Supabase Transaction Pooler (`port 6543`). `prepare_threshold=None` is enforced in `backend/app/db/connection.py`. |
| `DATABASE_URL_UNPOOLED` | Migrations | Direct (non-pooled) PostgreSQL URI used only when applying DDL schema migrations. |
| `DATABASE_SSLMODE` | No | Optional override (`require` auto-applied for remote hosts, `prefer` for localhost). |
| `CRON_SECRET` | Prod | Random token (>=16 chars) guarding `POST`/`GET /api/sync/scheduled` via `Authorization: Bearer <CRON_SECRET>`. |
| `FAMILY_ACCESS_PIN` | No | Optional family PIN; when set, guards `/api/*` with a signed `HttpOnly` cookie (exempts `/api/health`, `/api/auth/pin`, `/api/sync/scheduled`). Leave empty to disable. |
| `GOOGLE_MAPS_API_KEY` | No | Optional Google Geocoding API key (falls back to OpenStreetMap Nominatim + `backend/app/data/israel_cities.json`). |

---

## Database Setup & Migrations (Neon / Supabase / Local PostgreSQL)

All 11 tables, `extensions.pg_trgm` GIN indexes, B-Tree indexes, conditional Supabase RLS policies (safely skipped on Neon/standard Postgres), 18 seeded chains, and default `app_settings` live in:

- `supabase/migrations/0001_initial_schema.sql`

### Apply to Neon Cloud (Recommended)
```bash
neon deploy
set -a && source .env.local && set +a
psql "$DATABASE_URL_UNPOOLED" -f supabase/migrations/0001_initial_schema.sql
```

### Apply to Supabase Cloud
```bash
supabase link --project-ref <your-project-ref>
supabase db push
```
Then run Supabase Security & Performance Advisors (`get_advisors`) to verify zero RLS/extension warnings.

### Local Docker PostgreSQL 16 (Supabase Parity)
```bash
docker run -d --name smpt-pg-dev \
  -e POSTGRES_PASSWORD=postgres \
  -p 54322:5432 postgres:16

# Create Supabase-parity roles & apply migration
psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" -c \
  "DO \$\$ BEGIN
     IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF;
     IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
     IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
   END \$\$;"

psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" \
  -f supabase/migrations/0001_initial_schema.sql
```

---

## Local Development

### Option A: `vercel dev` (Recommended when Vercel CLI is linked)
```bash
vercel dev
```

### Option B: Standalone FastAPI + Next.js
```bash
# Terminal 1 — Backend (Python 3.12 required by il-supermarket-scraper==1.1.3)
cd backend
pip install -r requirements.txt
DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:54322/postgres" \
  uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Frontend (auto-rewrites /api/* to http://127.0.0.1:8000 locally)
cd frontend
npm install
npm run dev
```

---

## Testing & Verification Commands

```bash
# Backend unit + DB integration suite (XML parser, promo pricing, hot deals, blacklist/favorites, optimizer)
cd backend
DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:54322/postgres" pytest -v
ruff check .

# Frontend TypeScript + production Next.js build
cd frontend
npm run build
```

---

## Production Deployment (Vercel + Supabase)

1. Provision/link your Supabase project and apply `supabase/migrations/0001_initial_schema.sql`.
2. Link the repo in Vercel and configure env vars (`DATABASE_URL` using Transaction Pooler port `6543`, `CRON_SECRET`, and optional `FAMILY_ACCESS_PIN` / `GOOGLE_MAPS_API_KEY`):
   ```bash
   vercel env add DATABASE_URL production
   vercel env add CRON_SECRET production
   vercel --prod
   ```
3. Verify `/api/health` on the production URL returns `"status": "ok"` and `"db_connected": true`, then open `/sync` and run **"משוך ועדכן נתונים עכשיו"** in Smart Radius mode.

---

## Maintenance Notes (Antigravity / AI Agents)
- **Python Version Pin**: Keep `backend/.python-version` at `3.12` and `requires-python = ">=3.12,<3.13"` (`il-supermarket-scraper==1.1.3` does not support Python 3.13+).
- **Vercel Read-Only FS**: All scraper temp files, cookies, and caches must stay under `/tmp/dumps/<run_id>/` and `/tmp/il_scraper_cache` with `cleanup_tmpdir` in `finally:`.
- **No Edge Runtime / No Client Secrets**: Never add `runtime = "edge"` and never expose `DATABASE_URL`, `SUPABASE_SECRET_KEY`, `CRON_SECRET`, or `FAMILY_ACCESS_PIN` in `NEXT_PUBLIC_*`.
- **Store Preferences Persistence**: `store_preferences` is keyed by `(chain_id, sub_chain_id, store_id)`, never `stores.id`, so Favorites and Blacklists survive re-syncs.
