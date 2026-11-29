"""Stateless, serverless-safe per-chain sync pipeline backed by Supabase PostgreSQL."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from psycopg import Connection

from app.api.settings import load_app_settings
from app.ingestion.geocoder import geocode_stores_in_db
from app.ingestion.scraper_runner import (
    CLOUD_BLOCKED_REASON_HE,
    CLOUD_BLOCKED_SCRAPER_KEYS,
    CerberusSession,
    cleanup_tmpdir,
    deduplicate_latest_files,
    download_price_and_promo_files,
    download_store_files,
    is_cerberus_key,
    is_cloud_blocked_key,
    make_run_chain_tmpdir,
)
from app.ingestion.xml_parser import (
    parse_prices_xml,
    parse_promos_xml,
    parse_stores_xml,
    resolve_store_db_id,
    upsert_products_and_prices,
    upsert_promotions,
    upsert_stores,
)
from app.services.geo import bounding_box, haversine_km

logger = logging.getLogger(__name__)

VALID_SYNC_MODES = frozenset({"smart_radius", "full", "hourly_delta"})
DEFAULT_SMART_RADIUS_MAX_STORES = 5
DEFAULT_FULL_MAX_STORES = 10
DEFAULT_NO_HOME_FALLBACK_STORES = 3
STORE_DOWNLOAD_CHUNK_SIZE = 2
STORES_CACHE_TTL_DAYS = 7
DELTA_SYNC_FRESHNESS_HOURS = 18


def _iso(dt: Any) -> str | None:
    if isinstance(dt, datetime):
        return dt.isoformat()
    return None


def _interleave_cerberus_chains(chains: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Spread non-Cerberus chains evenly between Cerberus chains to reduce 194.90.26.22 burst throttling."""
    cerb = [c for c in chains if is_cerberus_key(str(c["scraper_key"]))]
    other = [c for c in chains if not is_cerberus_key(str(c["scraper_key"]))]
    if not cerb or not other:
        return list(chains)

    ordered: list[dict[str, Any]] = []
    # Place 1 non-Cerberus chain before every ~ceil(len(cerb)/len(other)) Cerberus chains
    step = max(1, (len(cerb) + len(other) - 1) // len(other))
    c_idx = 0
    for o_chain in other:
        ordered.append(o_chain)
        for _ in range(step):
            if c_idx < len(cerb):
                ordered.append(cerb[c_idx])
                c_idx += 1
    while c_idx < len(cerb):
        ordered.append(cerb[c_idx])
        c_idx += 1
    return ordered


def init_sync_run(
    conn: Connection[Any],
    *,
    mode: str = "smart_radius",
    chain_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Open a new sync_run row and create pending sync_chain_logs for active chains."""
    if mode not in VALID_SYNC_MODES:
        raise ValueError(f"Unsupported sync mode: {mode}")

    with conn.cursor() as cur:
        if chain_ids:
            cur.execute(
                """
                SELECT id, chain_id, scraper_key, name_he
                FROM public.chains
                WHERE id = ANY(%s::bigint[]) AND enabled = TRUE
                ORDER BY id ASC
                """,
                (chain_ids,),
            )
            chains = cur.fetchall()
        else:
            cur.execute(
                """
                SELECT id, chain_id, scraper_key, name_he
                FROM public.chains
                WHERE enabled = TRUE
                  AND NOT (scraper_key = ANY(%s::text[]))
                ORDER BY id ASC
                """,
                (list(CLOUD_BLOCKED_SCRAPER_KEYS),),
            )
            chains = _interleave_cerberus_chains(cur.fetchall())

        if not chains:
            raise LookupError("No enabled chains available for sync")

        cur.execute(
            """
            INSERT INTO public.sync_runs (mode, status, chains_total, chains_done)
            VALUES (%s, 'running', %s, 0)
            RETURNING id, mode, status
            """,
            (mode, len(chains)),
        )
        run_row = cur.fetchone()
        run_id = int(run_row["id"])

        cur.executemany(
            """
            INSERT INTO public.sync_chain_logs (run_id, scraper_key, status)
            VALUES (%s, %s, 'pending')
            ON CONFLICT (run_id, scraper_key) DO NOTHING
            """,
            [(run_id, str(c["scraper_key"])) for c in chains],
        )
    conn.commit()

    return {
        "run_id": run_id,
        "mode": str(run_row["mode"]),
        "status": str(run_row["status"]),
        "chains": [
            {
                "id": int(c["id"]),
                "scraper_key": str(c["scraper_key"]),
                "name_he": str(c["name_he"]),
                "is_cerberus": is_cerberus_key(str(c["scraper_key"])),
            }
            for c in chains
        ],
    }


def _select_target_store_ids_for_chain(
    conn: Connection[Any],
    chain_db_id: int,
    chain_official_id: str | None,
    *,
    mode: str,
    home_lat: float | None,
    home_lng: float | None,
    sync_radius_km: float,
    max_stores: int | None = None,
) -> list[str] | None:
    """Choose target store_ids for a chain (skipping blacklisted stores in smart_radius mode)."""
    if mode == "full":
        cap_full = max_stores or DEFAULT_FULL_MAX_STORES
        return _fetch_non_blacklisted_store_ids(
            conn, chain_db_id, chain_official_id, limit=cap_full
        )

    # Smart Radius or Hourly Delta: filter stores near home_lat/home_lng & skip blacklisted
    cap = max_stores or DEFAULT_SMART_RADIUS_MAX_STORES
    if home_lat is not None and home_lng is not None:
        min_lat, max_lat, min_lng, max_lng = bounding_box(home_lat, home_lng, sync_radius_km)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.store_id, s.lat, s.lng
                FROM public.stores s
                JOIN public.chains c ON c.id = s.chain_db_id
                LEFT JOIN public.store_preferences sp
                  ON sp.chain_id = c.chain_id
                 AND sp.sub_chain_id = s.sub_chain_id
                 AND sp.store_id = s.store_id
                WHERE s.chain_db_id = %s
                  AND COALESCE(sp.status, 'normal') <> 'blacklisted'
                  AND s.lat BETWEEN %s AND %s
                  AND s.lng BETWEEN %s AND %s
                """,
                (chain_db_id, min_lat, max_lat, min_lng, max_lng),
            )
            candidates = cur.fetchall()

        within: list[tuple[float, str]] = []
        for row in candidates:
            dist = haversine_km(home_lat, home_lng, float(row["lat"]), float(row["lng"]))
            if dist <= sync_radius_km:
                within.append((dist, str(row["store_id"])))
        within.sort(key=lambda item: item[0])
        if within:
            return [sid for _, sid in within[:cap]]

    # Fallback when no home address is set (or no stores of this chain exist inside radius):
    # sync a small representative set of non-blacklisted geocoded stores so search/promos work immediately.
    fallback_cap = min(cap, DEFAULT_NO_HOME_FALLBACK_STORES)
    return _fetch_non_blacklisted_store_ids(conn, chain_db_id, chain_official_id, limit=fallback_cap)


def _fetch_non_blacklisted_store_ids(
    conn: Connection[Any],
    chain_db_id: int,
    chain_official_id: str | None,
    *,
    limit: int,
) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.store_id
            FROM public.stores s
            JOIN public.chains c ON c.id = s.chain_db_id
            LEFT JOIN public.store_preferences sp
              ON sp.chain_id = COALESCE(c.chain_id, %s)
             AND sp.sub_chain_id = s.sub_chain_id
             AND sp.store_id = s.store_id
            WHERE s.chain_db_id = %s
              AND COALESCE(sp.status, 'normal') <> 'blacklisted'
            ORDER BY (s.lat IS NULL) ASC, s.id ASC
            LIMIT %s
            """,
            (chain_official_id or "", chain_db_id, limit),
        )
        return [str(r["store_id"]) for r in cur.fetchall()]


def _ingest_files_for_chain(
    conn: Connection[Any],
    chain_db_id: int,
    chain_official_id: str,
    store_files: list[Path],
    price_files: list[Path],
    promo_files: list[Path],
) -> tuple[int, int, int]:
    """Parse downloaded XML/GZ files, batch-upsert into PostgreSQL, and unlink each file immediately."""
    stores_synced = 0
    prices_upserted = 0
    promos_upserted = 0

    store_files = deduplicate_latest_files(store_files, per_store=False)
    price_files = deduplicate_latest_files(price_files, per_store=True)
    promo_files = deduplicate_latest_files(promo_files, per_store=True)

    for sf in store_files:
        try:
            parsed_stores = parse_stores_xml(sf, default_chain_id=chain_official_id)
            if parsed_stores:
                stores_synced += upsert_stores(conn, chain_db_id, parsed_stores)
        finally:
            sf.unlink(missing_ok=True)

    if store_files:
        geocode_stores_in_db(conn, chain_db_id=chain_db_id, max_external_requests=5)
        conn.commit()

    for pf in price_files:
        try:
            parsed_price_file = parse_prices_xml(pf, default_chain_id=chain_official_id)
            if not parsed_price_file.items:
                continue
            store_db_id = resolve_store_db_id(
                conn,
                chain_db_id,
                parsed_price_file.sub_chain_id,
                parsed_price_file.store_id,
            )
            if store_db_id is None:
                continue
            prices_upserted += upsert_products_and_prices(conn, store_db_id, parsed_price_file.items)
            conn.commit()
        finally:
            pf.unlink(missing_ok=True)

    for prf in promo_files:
        try:
            parsed_promo_file = parse_promos_xml(prf, default_chain_id=chain_official_id)
            if not parsed_promo_file.promotions:
                continue
            store_db_id = resolve_store_db_id(
                conn,
                chain_db_id,
                parsed_promo_file.sub_chain_id,
                parsed_promo_file.store_id,
            )
            if store_db_id is None:
                continue
            promos_upserted += upsert_promotions(conn, store_db_id, parsed_promo_file.promotions)
            conn.commit()
        finally:
            prf.unlink(missing_ok=True)

    return stores_synced, prices_upserted, promos_upserted


async def sync_single_chain(
    conn: Connection[Any],
    run_id: int,
    scraper_key: str,
    *,
    max_stores: int | None = None,
    chain_timeout_sec: float = 240.0,
) -> dict[str, Any]:
    """Execute serverless-safe ingestion for a single chain inside /tmp with guaranteed cleanup."""
    started = time.monotonic()

    with conn.cursor() as cur:
        cur.execute("SELECT id, mode, status FROM public.sync_runs WHERE id = %s", (run_id,))
        run_row = cur.fetchone()
        if run_row is None:
            raise KeyError(f"Sync run {run_id} not found")

        cur.execute(
            """
            SELECT id, chain_id, scraper_key, name_he, last_synced_at
            FROM public.chains
            WHERE scraper_key = %s
            """,
            (scraper_key,),
        )
        chain_row = cur.fetchone()
        if chain_row is None:
            raise KeyError(f"Chain '{scraper_key}' not found")

        cur.execute(
            """
            INSERT INTO public.sync_chain_logs (run_id, scraper_key, status, updated_at)
            VALUES (%s, %s, 'running', NOW())
            ON CONFLICT (run_id, scraper_key) DO UPDATE
            SET status = 'running', error_message = NULL, updated_at = NOW()
            """,
            (run_id, scraper_key),
        )
    conn.commit()

    chain_db_id = int(chain_row["id"])
    chain_official_id = str(chain_row["chain_id"] or "")
    last_synced_at: datetime | None = chain_row["last_synced_at"]
    if isinstance(last_synced_at, datetime) and last_synced_at.tzinfo is None:
        last_synced_at = last_synced_at.replace(tzinfo=UTC)

    mode = str(run_row["mode"])
    settings = load_app_settings(conn)
    home_lat = settings.get("home_lat")
    home_lng = settings.get("home_lng")
    sync_radius_km = float(settings.get("sync_radius_km") or 25.0)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*)::INT AS cnt FROM public.stores WHERE chain_db_id = %s",
            (chain_db_id,),
        )
        existing_stores_count = int(cur.fetchone()["cnt"])

    now_utc = datetime.now(UTC)
    stores_fresh = (
        mode != "full"
        and existing_stores_count > 0
        and last_synced_at is not None
        and (now_utc - last_synced_at) <= timedelta(days=STORES_CACHE_TTL_DAYS)
    )

    work_dir = make_run_chain_tmpdir(run_id, scraper_key)
    stores_synced = 0
    prices_upserted = 0
    promos_upserted = 0
    status = "completed"
    error_message: str | None = None
    used_incremental_delta = False

    try:
        async with CerberusSession() as cerb_session:
            # Stage 1: Download & ingest nationwide Stores XML (or reuse fresh cached stores in DB)
            store_errs: list[str] = []
            if stores_fresh:
                stores_synced = existing_stores_count
            else:
                stores_dir = work_dir / "stores"
                try:
                    store_files, store_errs = await download_store_files(
                        scraper_key,
                        stores_dir,
                        timeout_sec=min(60.0, chain_timeout_sec),
                        cerberus_session=cerb_session,
                    )
                    if store_files:
                        s_count, _, _ = _ingest_files_for_chain(
                            conn,
                            chain_db_id,
                            chain_official_id,
                            store_files=store_files,
                            price_files=[],
                            promo_files=[],
                        )
                        stores_synced += s_count
                    elif existing_stores_count > 0:
                        stores_synced = existing_stores_count
                except TimeoutError:
                    if existing_stores_count > 0:
                        stores_synced = existing_stores_count
                        store_errs.append("הורדת קובץ סניפים התעכבה — נעשה שימוש בסניפים השמורים")
                    else:
                        raise
                finally:
                    cleanup_tmpdir(stores_dir)

            # Stage 2: Determine target store IDs (radius-filtered & non-blacklisted in smart_radius mode)
            target_store_ids = _select_target_store_ids_for_chain(
                conn,
                chain_db_id,
                chain_official_id,
                mode=mode,
                home_lat=float(home_lat) if home_lat is not None else None,
                home_lng=float(home_lng) if home_lng is not None else None,
                sync_radius_km=sync_radius_km,
                max_stores=max_stores,
            )

            # Stage 3: Decide full catalog vs fast incremental hourly delta
            effective_mode = mode
            if mode == "hourly_delta":
                used_incremental_delta = True
            elif (
                mode == "smart_radius"
                and last_synced_at is not None
                and (now_utc - last_synced_at) <= timedelta(hours=DELTA_SYNC_FRESHNESS_HOURS)
                and target_store_ids
            ):
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT COUNT(DISTINCT s.store_id)::INT AS covered
                        FROM public.stores s
                        JOIN public.store_prices sp ON sp.store_db_id = s.id
                        WHERE s.chain_db_id = %s
                          AND s.store_id = ANY(%s::text[])
                        """,
                        (chain_db_id, target_store_ids),
                    )
                    covered = int(cur.fetchone()["covered"])
                if covered >= max(1, len(target_store_ids) // 2):
                    effective_mode = "hourly_delta"
                    used_incremental_delta = True

            # Download & ingest Prices and Promos in 2-store chunks with per-chunk timeout isolation
            data_errs: list[str] = []
            if stores_synced == 0 and not target_store_ids:
                chunks: list[list[str] | None] = []
            elif target_store_ids:
                chunks = [
                    target_store_ids[i : i + STORE_DOWNLOAD_CHUNK_SIZE]
                    for i in range(0, len(target_store_ids), STORE_DOWNLOAD_CHUNK_SIZE)
                ]
            else:
                chunks = [None]

            for chunk_idx, store_chunk in enumerate(chunks):
                remaining_timeout = chain_timeout_sec - (time.monotonic() - started)
                if remaining_timeout < 15.0:
                    if prices_upserted > 0 or promos_upserted > 0:
                        data_errs.append("הושלם חלקית במסגרת מגבלת הזמן")
                    break
                chunk_dir = work_dir / f"data_{chunk_idx}"
                try:
                    chunk_limit = (len(store_chunk) * 2) if store_chunk else 4
                    price_files, promo_files, c_errs = await download_price_and_promo_files(
                        scraper_key,
                        chunk_dir,
                        mode=effective_mode,
                        target_store_ids=store_chunk,
                        max_files_per_type=chunk_limit,
                        timeout_sec=min(75.0, remaining_timeout),
                        cerberus_session=cerb_session,
                    )
                    data_errs.extend(c_errs)

                    _, p_count, pr_count = _ingest_files_for_chain(
                        conn,
                        chain_db_id,
                        chain_official_id,
                        store_files=[],
                        price_files=price_files,
                        promo_files=promo_files,
                    )
                    prices_upserted += p_count
                    promos_upserted += pr_count
                except TimeoutError:
                    conn.rollback()
                    if prices_upserted > 0 or promos_upserted > 0:
                        data_errs.append("חלק מהסניפים התעכבו (Timeout) — שאר הסניפים נשמרו")
                        logger.warning(
                            "Chunk %s timed out for %s (run %s); keeping %s already-saved prices",
                            chunk_idx,
                            scraper_key,
                            run_id,
                            prices_upserted,
                        )
                        break
                    raise
                finally:
                    cleanup_tmpdir(chunk_dir)

        all_errs = [*store_errs, *data_errs]
        nothing_fetched = prices_upserted == 0 and promos_upserted == 0
        if stores_synced == 0 and nothing_fetched:
            status = "failed"
            error_message = (
                "; ".join(all_errs)[:500]
                if all_errs
                else 'פורטל הרשת לא החזיר קבצים (ייתכן חסימה משרתי ענן בחו"ל או עומס זמני)'
            )
        elif stores_fresh and not used_incremental_delta and nothing_fetched:
            status = "failed"
            error_message = (
                "; ".join(all_errs)[:500]
                if all_errs
                else 'פורטל הרשת לא החזיר קבצי מחירים (ייתכן עומס זמני — ניתן לנסות שוב)'
            )
        elif all_errs:
            error_message = "; ".join(all_errs)[:500]

        if prices_upserted >= 200:
            with conn.cursor() as cur:
                cur.execute("ANALYZE public.products")
                cur.execute("ANALYZE public.store_prices")
            conn.commit()

    except TimeoutError:
        conn.rollback()
        if prices_upserted > 0 or promos_upserted > 0:
            status = "completed"
            error_message = "חלק מהסניפים התעכבו (Timeout) — שאר הסניפים נשמרו"
        else:
            status = "failed"
            error_message = "זמן ההורדה מהרשת הסתיים (Timeout) — ניתן לנסות שוב"
        logger.warning("Chain sync timed out for %s (run %s)", scraper_key, run_id)
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        status = "failed"
        error_message = f"{type(exc).__name__}: {exc}"[:500]
        logger.warning("Chain sync failed for %s (run %s): %s", scraper_key, run_id, error_message)
    finally:
        cleanup_tmpdir(work_dir)

    duration_ms = int((time.monotonic() - started) * 1000)

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.sync_chain_logs
            SET status = %s,
                stores_synced = %s,
                prices_upserted = %s,
                promos_upserted = %s,
                error_message = %s,
                duration_ms = %s,
                updated_at = NOW()
            WHERE run_id = %s AND scraper_key = %s
            """,
            (
                status,
                stores_synced,
                prices_upserted,
                promos_upserted,
                error_message,
                duration_ms,
                run_id,
                scraper_key,
            ),
        )

        if status == "completed":
            cur.execute(
                """
                UPDATE public.chains
                SET last_synced_at = NOW(), last_error = %s
                WHERE id = %s
                """,
                (error_message, chain_db_id),
            )
        else:
            cur.execute(
                """
                UPDATE public.chains
                SET last_error = %s
                WHERE id = %s
                """,
                (error_message, chain_db_id),
            )

        # Keep sync_runs counters updated live after each chain finishes
        cur.execute(
            """
            UPDATE public.sync_runs r
            SET chains_done = sub.done_cnt,
                stores_count = sub.s_sum,
                prices_count = sub.p_sum,
                promos_count = sub.pr_sum
            FROM (
                SELECT
                    COUNT(*) FILTER (WHERE status IN ('completed', 'failed'))::INT AS done_cnt,
                    COALESCE(SUM(stores_synced), 0)::INT AS s_sum,
                    COALESCE(SUM(prices_upserted), 0)::INT AS p_sum,
                    COALESCE(SUM(promos_upserted), 0)::INT AS pr_sum
                FROM public.sync_chain_logs
                WHERE run_id = %s
            ) sub
            WHERE r.id = %s
            """,
            (run_id, run_id),
        )
    conn.commit()

    return {
        "run_id": run_id,
        "scraper_key": scraper_key,
        "status": status,
        "stores_synced": stores_synced,
        "prices_upserted": prices_upserted,
        "promos_upserted": promos_upserted,
        "duration_ms": duration_ms,
        "error_message": error_message,
        "used_delta": used_incremental_delta,
    }


def prune_expired_promotions(conn: Connection[Any]) -> int:
    """Delete expired promotions (and cascaded promotion_items) to stay within DB storage limits."""
    with conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM public.promotions
            WHERE end_date IS NOT NULL AND end_date < NOW()
            """
        )
        return int(cur.rowcount or 0)


def complete_sync_run(conn: Connection[Any], run_id: int) -> dict[str, Any]:
    """Finalize a sync run, auto-prune expired promotions, and compute final status."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, chains_total FROM public.sync_runs WHERE id = %s", (run_id,))
        run_row = cur.fetchone()
        if run_row is None:
            raise KeyError(f"Sync run {run_id} not found")

        expired_pruned = prune_expired_promotions(conn)

        cur.execute(
            """
            SELECT
                COUNT(*)::INT AS total_logs,
                COUNT(*) FILTER (WHERE status = 'completed')::INT AS completed_cnt,
                COUNT(*) FILTER (WHERE status = 'failed')::INT AS failed_cnt,
                COUNT(*) FILTER (WHERE status IN ('completed', 'failed'))::INT AS done_cnt,
                COALESCE(SUM(stores_synced), 0)::INT AS stores_sum,
                COALESCE(SUM(prices_upserted), 0)::INT AS prices_sum,
                COALESCE(SUM(promos_upserted), 0)::INT AS promos_sum
            FROM public.sync_chain_logs
            WHERE run_id = %s
            """,
            (run_id,),
        )
        agg = cur.fetchone()
        completed_cnt = int(agg["completed_cnt"])
        failed_cnt = int(agg["failed_cnt"])
        done_cnt = int(agg["done_cnt"])
        total = max(int(run_row["chains_total"]), int(agg["total_logs"]))

        if completed_cnt == 0 and failed_cnt > 0:
            final_status = "failed"
        elif failed_cnt > 0 or completed_cnt < total:
            final_status = "partial"
        else:
            final_status = "completed"

        cur.execute(
            """
            UPDATE public.sync_runs
            SET status = %s,
                chains_done = %s,
                stores_count = %s,
                prices_count = %s,
                promos_count = %s,
                finished_at = NOW()
            WHERE id = %s
            RETURNING finished_at
            """,
            (
                final_status,
                done_cnt,
                int(agg["stores_sum"]),
                int(agg["prices_sum"]),
                int(agg["promos_sum"]),
                run_id,
            ),
        )
        fin_row = cur.fetchone()
    conn.commit()

    return {
        "run_id": run_id,
        "status": final_status,
        "chains_total": total,
        "chains_done": done_cnt,
        "stores_count": int(agg["stores_sum"]),
        "prices_count": int(agg["prices_sum"]),
        "promos_count": int(agg["promos_sum"]),
        "expired_promos_pruned": expired_pruned,
        "finished_at": _iso(fin_row["finished_at"]),
    }


def get_sync_status(conn: Connection[Any]) -> dict[str, Any]:
    """Return latest sync run, its per-chain logs, and current DB statistics."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id, mode, status, started_at, finished_at,
                chains_total, chains_done, stores_count, prices_count, promos_count
            FROM public.sync_runs
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """
        )
        latest = cur.fetchone()

        chain_logs: list[dict[str, Any]] = []
        latest_run_dict: dict[str, Any] | None = None

        if latest is not None:
            latest_run_dict = {
                "id": int(latest["id"]),
                "mode": str(latest["mode"]),
                "status": str(latest["status"]),
                "started_at": _iso(latest["started_at"]),
                "finished_at": _iso(latest["finished_at"]),
                "chains_total": int(latest["chains_total"]),
                "chains_done": int(latest["chains_done"]),
                "stores_count": int(latest["stores_count"]),
                "prices_count": int(latest["prices_count"]),
                "promos_count": int(latest["promos_count"]),
            }

        cur.execute(
            """
            SELECT
                c.id AS chain_id,
                c.scraper_key,
                c.name_he,
                COALESCE(l.status, 'pending') AS status,
                COALESCE(l.stores_synced, 0) AS stores_synced,
                COALESCE(l.prices_upserted, 0) AS prices_upserted,
                COALESCE(l.promos_upserted, 0) AS promos_upserted,
                l.error_message,
                l.duration_ms,
                l.updated_at
            FROM public.chains c
            LEFT JOIN LATERAL (
                SELECT
                    status,
                    stores_synced,
                    prices_upserted,
                    promos_upserted,
                    error_message,
                    duration_ms,
                    updated_at
                FROM public.sync_chain_logs
                WHERE scraper_key = c.scraper_key
                ORDER BY updated_at DESC, id DESC
                LIMIT 1
            ) l ON TRUE
            WHERE c.enabled = TRUE
            ORDER BY (c.scraper_key = ANY(%s::text[])) ASC, c.id ASC
            """,
            (list(CLOUD_BLOCKED_SCRAPER_KEYS),),
        )
        for row in cur.fetchall():
            sk = str(row["scraper_key"])
            blocked = is_cloud_blocked_key(sk)
            chain_logs.append(
                {
                    "chain_id": int(row["chain_id"]),
                    "scraper_key": sk,
                    "name_he": str(row["name_he"]),
                    "status": str(row["status"]),
                    "stores_synced": int(row["stores_synced"]),
                    "prices_upserted": int(row["prices_upserted"]),
                    "promos_upserted": int(row["promos_upserted"]),
                    "error_message": None if blocked else row["error_message"],
                    "duration_ms": row["duration_ms"],
                    "updated_at": _iso(row["updated_at"]),
                    "cloud_unavailable": blocked,
                    "unavailable_reason": CLOUD_BLOCKED_REASON_HE if blocked else None,
                    "is_cerberus": is_cerberus_key(sk),
                }
            )

        cur.execute(
            """
            SELECT
                (
                    SELECT COUNT(*)::INT
                    FROM public.chains
                    WHERE enabled = TRUE
                      AND NOT (scraper_key = ANY(%s::text[]))
                ) AS chains_enabled,
                (SELECT COUNT(*)::INT FROM public.stores) AS stores,
                (SELECT COUNT(*)::INT FROM public.products) AS products,
                (SELECT COUNT(*)::INT FROM public.store_prices) AS store_prices,
                (
                    SELECT COUNT(*)::INT
                    FROM public.promotions
                    WHERE (start_date IS NULL OR start_date <= NOW())
                      AND (end_date IS NULL OR end_date >= NOW())
                ) AS active_promos
            """,
            (list(CLOUD_BLOCKED_SCRAPER_KEYS),),
        )
        stats_row = cur.fetchone()

    return {
        "latest_run": latest_run_dict,
        "chain_logs": chain_logs,
        "db_stats": {
            "chains_enabled": int(stats_row["chains_enabled"]),
            "stores": int(stats_row["stores"]),
            "products": int(stats_row["products"]),
            "store_prices": int(stats_row["store_prices"]),
            "active_promos": int(stats_row["active_promos"]),
        },
    }


async def run_scheduled_sync(
    conn: Connection[Any],
    *,
    mode: str = "smart_radius",
    max_stores_per_chain: int | None = None,
) -> dict[str, Any]:
    """Execute a complete scheduled sync run across all enabled chains."""
    init_res = init_sync_run(conn, mode=mode)
    run_id = int(init_res["run_id"])
    for chain in init_res["chains"]:
        await sync_single_chain(
            conn,
            run_id,
            chain["scraper_key"],
            max_stores=max_stores_per_chain,
            chain_timeout_sec=60.0,
        )
    comp = complete_sync_run(conn, run_id)
    return {
        "run_id": run_id,
        "mode": mode,
        "status": comp["status"],
        "chains_done": comp["chains_done"],
        "chains_total": comp["chains_total"],
        "expired_promos_pruned": comp["expired_promos_pruned"],
    }
