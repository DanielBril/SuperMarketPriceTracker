"""Store search and persistent store preferences (Favorites & Blacklist)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import Connection

from app.ingestion.xml_parser import normalize_hebrew_text
from app.services.geo import bounding_box, haversine_km

VALID_PREF_STATUSES = frozenset({"favorite", "blacklisted", "normal"})


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if isinstance(dt, datetime) else None


def search_stores(
    conn: Connection[Any],
    *,
    q: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = None,
    include_blacklisted: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Search stores by Hebrew/English query and optional radius, returning preference status."""
    conditions: list[str] = []
    params: list[Any] = []

    if not include_blacklisted:
        conditions.append("COALESCE(sp.status, 'normal') <> 'blacklisted'")

    if lat is not None and lng is not None and radius_km is not None:
        min_lat, max_lat, min_lng, max_lng = bounding_box(lat, lng, radius_km)
        conditions.append("s.lat BETWEEN %s AND %s AND s.lng BETWEEN %s AND %s")
        params.extend([min_lat, max_lat, min_lng, max_lng])

    raw_q = (q or "").strip()
    if raw_q:
        norm_q = normalize_hebrew_text(raw_q)
        like_raw = f"%{raw_q}%"
        like_norm = f"%{norm_q}%" if norm_q else like_raw
        conditions.append(
            """(
                s.name ILIKE %s
                OR COALESCE(s.city, '') ILIKE %s
                OR COALESCE(s.address, '') ILIKE %s
                OR c.name_he ILIKE %s
                OR s.store_id ILIKE %s
                OR (s.name || ' ' || COALESCE(s.city, '')) ILIKE %s
            )"""
        )
        params.extend([like_raw, like_raw, like_raw, like_raw, like_raw, like_norm])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = f"""
        SELECT
            s.id AS store_db_id,
            COALESCE(c.chain_id, '') AS chain_id,
            c.name_he AS chain_name,
            s.sub_chain_id,
            s.store_id,
            s.name,
            s.city,
            s.address,
            s.lat,
            s.lng,
            COALESCE(sp.status, 'normal') AS preference_status
        FROM public.stores s
        JOIN public.chains c ON c.id = s.chain_db_id
        LEFT JOIN public.store_preferences sp
          ON sp.chain_id = c.chain_id
         AND sp.sub_chain_id = s.sub_chain_id
         AND sp.store_id = s.store_id
        {where_sql}
        ORDER BY
            CASE COALESCE(sp.status, 'normal') WHEN 'favorite' THEN 0 ELSE 1 END,
            c.name_he ASC,
            s.name ASC
        LIMIT %s
    """
    params.append(max(limit * 3, 250))

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        st_lat = float(row["lat"]) if row["lat"] is not None else None
        st_lng = float(row["lng"]) if row["lng"] is not None else None
        distance_km: float | None = None
        if lat is not None and lng is not None and st_lat is not None and st_lng is not None:
            distance_km = round(haversine_km(lat, lng, st_lat, st_lng), 2)
            if radius_km is not None and distance_km > radius_km:
                continue
        elif radius_km is not None and lat is not None and lng is not None:
            continue

        results.append(
            {
                "store_db_id": int(row["store_db_id"]),
                "chain_id": str(row["chain_id"]),
                "chain_name": str(row["chain_name"]),
                "sub_chain_id": str(row["sub_chain_id"]),
                "store_id": str(row["store_id"]),
                "name": str(row["name"]),
                "city": row["city"],
                "address": row["address"],
                "lat": st_lat,
                "lng": st_lng,
                "distance_km": distance_km,
                "preference_status": str(row["preference_status"]),
            }
        )

    if lat is not None and lng is not None:
        results.sort(
            key=lambda r: (
                0 if r["preference_status"] == "favorite" else 1,
                r["distance_km"] if r["distance_km"] is not None else 999999.0,
                r["chain_name"],
                r["name"],
            )
        )

    return results[:limit]


def get_store_preferences(conn: Connection[Any]) -> dict[str, list[dict[str, Any]]]:
    """Return all favorited and blacklisted stores, preserving records even across re-syncs."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id AS store_db_id,
                sp.chain_id,
                COALESCE(c.name_he, sp.chain_id) AS chain_name,
                sp.sub_chain_id,
                sp.store_id,
                COALESCE(s.name, 'סניף ' || sp.store_id) AS name,
                s.city,
                s.address,
                sp.status,
                sp.note,
                sp.updated_at
            FROM public.store_preferences sp
            LEFT JOIN public.chains c ON c.chain_id = sp.chain_id
            LEFT JOIN public.stores s
              ON s.chain_db_id = c.id
             AND s.sub_chain_id = sp.sub_chain_id
             AND s.store_id = sp.store_id
            ORDER BY sp.updated_at DESC, sp.id DESC
            """
        )
        rows = cur.fetchall()

    favorites: list[dict[str, Any]] = []
    blacklisted: list[dict[str, Any]] = []
    for row in rows:
        entry = {
            "store_db_id": int(row["store_db_id"]) if row["store_db_id"] is not None else None,
            "chain_id": str(row["chain_id"]),
            "chain_name": str(row["chain_name"]),
            "sub_chain_id": str(row["sub_chain_id"]),
            "store_id": str(row["store_id"]),
            "name": str(row["name"]),
            "city": row["city"],
            "address": row["address"],
            "note": row["note"],
            "updated_at": _iso(row["updated_at"]),
        }
        if row["status"] == "favorite":
            favorites.append(entry)
        elif row["status"] == "blacklisted":
            blacklisted.append(entry)

    return {"favorites": favorites, "blacklisted": blacklisted}


def set_store_preference(
    conn: Connection[Any],
    store_db_id: int,
    status: str,
    note: str | None = None,
) -> dict[str, Any]:
    """Set or reset a store's preference status keyed by official (chain_id, sub_chain_id, store_id)."""
    if status not in VALID_PREF_STATUSES:
        raise ValueError(f"Invalid preference status: {status}")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id, COALESCE(c.chain_id, c.scraper_key) AS chain_id, s.sub_chain_id, s.store_id
            FROM public.stores s
            JOIN public.chains c ON c.id = s.chain_db_id
            WHERE s.id = %s
            """,
            (store_db_id,),
        )
        store = cur.fetchone()
        if store is None:
            raise KeyError(f"Store {store_db_id} not found")

        chain_id = str(store["chain_id"])
        sub_chain_id = str(store["sub_chain_id"])
        official_store_id = str(store["store_id"])

        updated_at: datetime | None = None
        if status == "normal":
            cur.execute(
                """
                DELETE FROM public.store_preferences
                WHERE chain_id = %s AND sub_chain_id = %s AND store_id = %s
                """,
                (chain_id, sub_chain_id, official_store_id),
            )
            note_out = None
        else:
            cur.execute(
                """
                INSERT INTO public.store_preferences (
                    chain_id, sub_chain_id, store_id, status, note, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, NOW())
                ON CONFLICT (chain_id, sub_chain_id, store_id) DO UPDATE
                SET status = EXCLUDED.status,
                    note = EXCLUDED.note,
                    updated_at = NOW()
                RETURNING updated_at
                """,
                (chain_id, sub_chain_id, official_store_id, status, note),
            )
            row = cur.fetchone()
            updated_at = row["updated_at"] if row else None
            note_out = note

    conn.commit()
    return {
        "store_db_id": store_db_id,
        "status": status,
        "note": note_out,
        "updated_at": _iso(updated_at),
    }
