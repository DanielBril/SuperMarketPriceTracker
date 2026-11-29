"""Serverless-safe wrapper around il-supermarket-scraper strictly using /tmp with minimal disk footprint."""

from __future__ import annotations

import asyncio
import ftplib
import logging
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

TMP_DUMPS_ROOT = Path("/tmp/dumps")
TMP_CACHE_ROOT = Path("/tmp/il_scraper_cache")
CERBERUS_BASE_URL = "https://url.retail.publishedprices.co.il"
_CSRF_META_RE = re.compile(
    r"""<meta\s+name=["']csrftoken["']\s+content=["']([^"']+)["']""",
    re.IGNORECASE,
)
_CSRF_INPUT_RE = re.compile(
    r"""name=["']csrftoken["'][^>]*value=["']([^"']+)["']""",
    re.IGNORECASE,
)

# MultiPageWeb chains paginate hundreds of HTML pages when store_id=None;
# querying per store_id fetches 1 page per store and is orders of magnitude faster.
_MULTIPAGE_CHAINS: frozenset[str] = frozenset(
    {
        "SHUFERSAL",
        "SUPER_PHARM",
        "HAZI_HINAM",
        "CITY_MARKET_SHOPS",
    }
)

# Chains hosted on the shared Cerberus portal (https://url.retail.publishedprices.co.il / 194.90.26.22)
CERBERUS_SCRAPER_KEYS: frozenset[str] = frozenset(
    {
        "RAMI_LEVY",
        "YOHANANOF",
        "OSHER_AD",
        "TIV_TAAM",
        "SALACH_DABACH",
        "STOP_MARKET",
        "FRESH_MARKET_AND_SUPER_DOSH",
        "POLIZER",
        "KESHET",
    }
)

# Chains whose official portals currently drop overseas/cloud IPs or block automated probing via WAF
CLOUD_BLOCKED_SCRAPER_KEYS: frozenset[str] = frozenset(
    {
        "VICTORY_NEW_SOURCE",
        "MAHSANI_ASHUK_NEW_SOURCE",
        "YAYNO_BITAN_AND_CARREFOUR",
        "SUPER_PHARM",
        "NETIV_HASED",
        "HAZI_HINAM",
    }
)

CLOUD_BLOCKED_REASON_HE = 'לא זמין כרגע לשליפה אוטומטית (חסימת IP מחו"ל / הגנת אתר)'


def is_cerberus_key(scraper_key: str) -> bool:
    return scraper_key in CERBERUS_SCRAPER_KEYS


def is_cloud_blocked_key(scraper_key: str) -> bool:
    return scraper_key in CLOUD_BLOCKED_SCRAPER_KEYS


def _prevent_readonly_logging_file() -> None:
    """Prevent il_supermarket_scarper from opening FileHandler('logging.log') in read-only /var/task."""
    il_logger = logging.getLogger("Logger")
    if not il_logger.handlers:
        il_logger.setLevel(logging.WARNING)
        il_logger.addHandler(logging.StreamHandler(sys.stdout))
    else:
        for handler in list(il_logger.handlers):
            if isinstance(handler, logging.FileHandler):
                il_logger.removeHandler(handler)
                try:
                    handler.close()
                except OSError:
                    pass


def sweep_stale_tmp_dumps(*, max_age_sec: float = 300.0) -> None:
    """Remove leftover /tmp/dumps/* run directories from timed-out invocations on warm containers."""
    if not TMP_DUMPS_ROOT.exists():
        return
    now = time.time()
    try:
        for entry in TMP_DUMPS_ROOT.iterdir():
            try:
                if now - entry.stat().st_mtime > max_age_sec:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError:
        pass


def configure_tmp_scraper_environment() -> None:
    """Redirect all il-supermarket-scraper write paths to /tmp for Vercel Read-Only FS safety."""
    # Trap #5 (MUST run before ANY `import il_supermarket_scarper`!): block logging.log FileHandler
    _prevent_readonly_logging_file()

    TMP_DUMPS_ROOT.mkdir(parents=True, exist_ok=True)
    TMP_CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    os.environ["XML_STORE_PATH"] = str(TMP_DUMPS_ROOT)

    try:
        from il_supermarket_scarper.utils.files import file_cache

        file_cache._CACHE_DIR = str(TMP_CACHE_ROOT)
    except Exception:  # noqa: BLE001
        logger.debug("Could not patch il_supermarket_scarper file_cache._CACHE_DIR")

    try:
        ftplib.FTP.trust_server_pasv_ipv4_address = True
        ftplib.FTP_TLS.trust_server_pasv_ipv4_address = True
    except Exception:  # noqa: BLE001
        logger.debug("Could not set ftplib trust_server_pasv_ipv4_address")


@dataclass(slots=True)
class DownloadedChainFiles:
    scraper_key: str
    work_dir: Path
    store_files: list[Path] = field(default_factory=list)
    price_files: list[Path] = field(default_factory=list)
    promo_files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def extract_file_store_and_timestamp(filename: str) -> tuple[str | None, str]:
    """Parse normalized (store_id, sortable_timestamp) from Israeli price-transparency filenames.

    Supports both:
    - 2026 v2: PriceFull7290058140886-001-055-20261129-121500.gz
    - Classic v1: PriceFull7290696200003-004-202611290600.gz
    - Stores: Stores7290058140886-000-20261129-050500.xml
    """
    stem = Path(filename).name
    for _ in range(2):
        lower = stem.lower()
        if lower.endswith(".gz"):
            stem = stem[:-3]
        elif lower.endswith((".zip", ".xml")):
            stem = stem[:-4]
        else:
            break

    is_store_file = stem.lower().startswith("store")
    parts = stem.split("-")

    # 2026 v2: ...-<YYYYMMDD>-<HHMMSS>
    if (
        len(parts) >= 4
        and parts[-2].isdigit()
        and len(parts[-2]) == 8
        and parts[-1].isdigit()
        and 4 <= len(parts[-1]) <= 6
    ):
        ts = parts[-2] + parts[-1].ljust(6, "0")
        if is_store_file:
            return None, ts
        sid_raw = parts[-3]
        sid = (sid_raw.lstrip("0") or "0") if sid_raw.isdigit() else sid_raw
        return sid, ts

    # Classic v1: ...-<store>-<YYYYMMDDHHMM[SS]>
    if len(parts) >= 3 and parts[-1].isdigit() and 8 <= len(parts[-1]) <= 14:
        ts = parts[-1].ljust(14, "0")
        if is_store_file:
            return None, ts
        sid_raw = parts[-2]
        sid = (sid_raw.lstrip("0") or "0") if sid_raw.isdigit() else sid_raw
        return sid, ts

    return None, stem


def deduplicate_latest_files(paths: list[Path], *, per_store: bool = True) -> list[Path]:
    """Keep only the single newest file overall (per_store=False) or per store_id, unlinking older copies."""
    if len(paths) <= 1:
        return list(paths)

    if not per_store:
        ranked = sorted(
            paths,
            key=lambda p: (extract_file_store_and_timestamp(p.name)[1], p.name),
            reverse=True,
        )
        winner = ranked[0]
        for loser in ranked[1:]:
            loser.unlink(missing_ok=True)
        return [winner]

    grouped: dict[str, list[Path]] = {}
    for p in paths:
        sid, _ = extract_file_store_and_timestamp(p.name)
        group_key = sid if sid is not None else p.name
        grouped.setdefault(group_key, []).append(p)

    winners: list[Path] = []
    for group_paths in grouped.values():
        ranked = sorted(
            group_paths,
            key=lambda p: (extract_file_store_and_timestamp(p.name)[1], p.name),
            reverse=True,
        )
        winners.append(ranked[0])
        for loser in ranked[1:]:
            loser.unlink(missing_ok=True)

    return sorted(winners, key=lambda p: p.name)


def _classify_downloaded_files(directory: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Classify downloaded XML/GZ/ZIP files into (store_files, price_files, promo_files)."""
    store_files: list[Path] = []
    price_files: list[Path] = []
    promo_files: list[Path] = []

    if not directory.exists():
        return store_files, price_files, promo_files

    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        name_lower = path.name.lower()
        if name_lower.endswith((".txt", ".json", ".log")) or "cookies" in name_lower:
            continue
        if "store" in name_lower:
            store_files.append(path)
        elif "promo" in name_lower:
            promo_files.append(path)
        elif "price" in name_lower:
            price_files.append(path)

    return store_files, price_files, promo_files


def _build_scraper_instance(scraper_key: str, work_dir: Path) -> Any:
    """Instantiate an il_supermarket_scarper engine with all paths under /tmp and extract_gz=False."""
    configure_tmp_scraper_environment()

    from il_supermarket_scarper import ScraperFactory
    from il_supermarket_scarper.utils.databases.json_file import JsonDataBase
    from il_supermarket_scarper.utils.files.file_output import DiskFileOutput

    storage_dir = work_dir / "files"
    status_dir = work_dir / "status"
    storage_dir.mkdir(parents=True, exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)

    scraper_cls = ScraperFactory.get(scraper_key)
    # CRITICAL for Vercel's 512MB /tmp limit:
    # extract_gz=False keeps downloads compressed (~0.5-1.5MB instead of 20-40MB uncompressed XML).
    # xml_parser.py natively decompresses .gz / .zip by magic bytes while streaming.
    scraper = scraper_cls(
        file_output=DiskFileOutput(storage_path=str(storage_dir), extract_gz=False),
        status_database=JsonDataBase(database_name=scraper_key, base_path=str(status_dir)),
    )
    # Trap #1: scraper.assigned_cookie defaults to a relative filename in CWD
    cookie_name = Path(getattr(scraper, "assigned_cookie", f"{scraper_key}_cookies.txt")).name
    scraper.assigned_cookie = str(work_dir / cookie_name)
    return scraper


def _is_cerberus_scraper(scraper: Any) -> bool:
    """Detect Cerberus chains (Rami Levy, Yohananof, Osher Ad, Tiv Taam, etc.)."""
    if getattr(scraper, "ftp_host", "") == "url.retail.publishedprices.co.il":
        return True
    return any(cls.__name__ == "Cerberus" for cls in type(scraper).__mro__)


def _extract_cerberus_csrf(html: str) -> str:
    match = _CSRF_META_RE.search(html) or _CSRF_INPUT_RE.search(html)
    return match.group(1) if match else ""


def _cerberus_select_latest_entries(
    entries: list[dict[str, Any]],
    *,
    prefix: str,
    exclude_prefix: str | None = None,
    target_store_ids: set[str] | None = None,
    per_store: bool = True,
    max_entries: int | None = None,
) -> list[str]:
    """Select strictly the newest filename overall or per store_id from Cerberus JSON dir entries."""
    prefix_l = prefix.lower()
    excl_l = exclude_prefix.lower() if exclude_prefix else None

    candidates: list[tuple[str | None, str, str, str]] = []
    for item in entries:
        fname = str(item.get("value") or item.get("name") or "").strip()
        if not fname:
            continue
        lower = fname.lower()
        if lower.endswith((".txt", ".json", ".log")) or not lower.startswith(prefix_l):
            continue
        if excl_l and lower.startswith(excl_l):
            continue

        sid, ts = extract_file_store_and_timestamp(fname)
        if target_store_ids is not None and (sid is None or sid not in target_store_ids):
            continue
        mtime = str(item.get("time") or "")
        candidates.append((sid, ts, mtime, fname))

    if not candidates:
        return []

    if not per_store:
        candidates.sort(key=lambda c: (c[1], c[2], c[3]), reverse=True)
        return [candidates[0][3]]

    best_by_store: dict[str, tuple[str, str, str]] = {}
    for sid, ts, mtime, fname in candidates:
        key = sid if sid is not None else fname
        rank = (ts, mtime, fname)
        prev = best_by_store.get(key)
        if prev is None or rank > prev:
            best_by_store[key] = rank

    ranked = sorted(best_by_store.values(), key=lambda r: (r[0], r[1], r[2]), reverse=True)
    if max_entries is not None and max_entries > 0:
        ranked = ranked[:max_entries]
    return [r[2] for r in ranked]


async def _cerberus_login(client: httpx.AsyncClient, username: str, password: str) -> str:
    """Authenticate against Cerberus HTTPS portal (port 443) and return active CSRF token."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            r1 = await client.get(f"{CERBERUS_BASE_URL}/login")
            r1.raise_for_status()
            csrf1 = _extract_cerberus_csrf(r1.text)
            r2 = await client.post(
                f"{CERBERUS_BASE_URL}/login/user",
                data={
                    "username": username,
                    "password": password,
                    "csrftoken": csrf1,
                    "r": "",
                },
            )
            r2.raise_for_status()
            csrf2 = _extract_cerberus_csrf(r2.text) or csrf1
            if not csrf2:
                raise RuntimeError("Cerberus HTTPS login did not return a CSRF token")
            return csrf2
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < 2:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("Cerberus HTTPS login failed")


async def _cerberus_list_dir(
    client: httpx.AsyncClient,
    csrf_token: str,
    *,
    search_query: str,
    max_items: int = 200,
) -> list[dict[str, Any]]:
    """Query Cerberus DataTables JSON directory listing over HTTPS with transient retry."""
    for attempt in range(2):
        try:
            resp = await client.post(
                f"{CERBERUS_BASE_URL}/file/json/dir",
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": f"{CERBERUS_BASE_URL}/file",
                },
                data={
                    "cd": "/",
                    "csrftoken": csrf_token,
                    "sEcho": "1",
                    "iDisplayStart": "0",
                    "iDisplayLength": str(max_items),
                    "sSearch": search_query,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            aa_data = payload.get("aaData", [])
            return aa_data if isinstance(aa_data, list) else []
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == 0:
                await asyncio.sleep(0.8)
                continue
            raise
    return []


async def _cerberus_download_file(
    client: httpx.AsyncClient,
    filename: str,
    dest_dir: Path,
) -> Path:
    """Stream-download a single file from Cerberus HTTPS portal directly to /tmp (compressed)."""
    safe_name = Path(filename).name
    dest_path = dest_dir / safe_name
    url = f"{CERBERUS_BASE_URL}/file/d/{quote(safe_name)}"
    for attempt in range(2):
        try:
            async with client.stream(
                "GET",
                url,
                headers={"Accept-Encoding": "identity"},
            ) as resp:
                resp.raise_for_status()
                with dest_path.open("wb") as fh:
                    async for chunk in resp.aiter_raw(chunk_size=32768):
                        fh.write(chunk)
            return dest_path
        except (httpx.TimeoutException, httpx.TransportError):
            dest_path.unlink(missing_ok=True)
            if attempt == 0:
                await asyncio.sleep(0.8)
                continue
            raise
    return dest_path


def _make_cerberus_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        verify=False,
        follow_redirects=True,
        timeout=httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0),
        headers={"User-Agent": "Mozilla/5.0 (compatible; SuperMarketPriceTracker/1.0)"},
    )


class CerberusSession:
    """Reusable HTTPS session for one Cerberus chain sync (1 login + cached directory listing)."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._csrf: str = ""
        self._creds: tuple[str, str] | None = None
        self._cached_full_entries: list[dict[str, Any]] | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._csrf = ""
        self._creds = None
        self._cached_full_entries = None

    async def ensure_logged_in(
        self, username: str, password: str
    ) -> tuple[httpx.AsyncClient, str]:
        if self._client is not None and self._csrf and self._creds == (username, password):
            return self._client, self._csrf
        if self._client is not None:
            await self._client.aclose()
        self._client = _make_cerberus_client()
        self._csrf = await _cerberus_login(self._client, username, password)
        self._creds = (username, password)
        self._cached_full_entries = None
        return self._client, self._csrf

    async def get_full_dir_entries(
        self, username: str, password: str
    ) -> list[dict[str, Any]]:
        """Fetch PriceFull + PromoFull listings once per chain sync and reuse across chunks."""
        if self._cached_full_entries is not None and self._creds == (username, password):
            return self._cached_full_entries
        client, csrf = await self.ensure_logged_in(username, password)
        entries: list[dict[str, Any]] = []
        for q in ("PriceFull", "PromoFull"):
            entries.extend(
                await _cerberus_list_dir(client, csrf, search_query=q, max_items=500)
            )
        self._cached_full_entries = entries
        return entries


async def _download_cerberus_store_files(
    scraper: Any,
    work_dir: Path,
    *,
    timeout_sec: float,
    cerberus_session: CerberusSession | None = None,
) -> tuple[list[Path], list[str]]:
    """Download the latest Stores XML/GZ file over Cerberus HTTPS (avoids FTP PASV blocks)."""
    storage_dir = work_dir / "files"
    storage_dir.mkdir(parents=True, exist_ok=True)
    username = str(getattr(scraper, "ftp_username", ""))
    password = str(getattr(scraper, "ftp_password", ""))

    async def _run_with_session(session: CerberusSession) -> tuple[list[Path], list[str]]:
        client, csrf = await session.ensure_logged_in(username, password)
        entries = await _cerberus_list_dir(client, csrf, search_query="Stores", max_items=50)
        selected = _cerberus_select_latest_entries(
            entries,
            prefix="stores",
            per_store=False,
        )
        if not selected:
            return [], []
        saved = await _cerberus_download_file(client, selected[0], storage_dir)
        return [saved], []

    async def _run() -> tuple[list[Path], list[str]]:
        if cerberus_session is not None:
            return await _run_with_session(cerberus_session)
        async with CerberusSession() as owned:
            return await _run_with_session(owned)

    return await asyncio.wait_for(_run(), timeout=timeout_sec)


async def _download_cerberus_price_and_promo_files(
    scraper: Any,
    work_dir: Path,
    *,
    mode: str,
    numeric_ids: list[int],
    max_files_per_type: int | None,
    timeout_sec: float,
    cerberus_session: CerberusSession | None = None,
) -> tuple[list[Path], list[Path], list[str]]:
    """Download strictly the latest Price/Promo files per target store over Cerberus HTTPS."""
    storage_dir = work_dir / "files"
    storage_dir.mkdir(parents=True, exist_ok=True)
    username = str(getattr(scraper, "ftp_username", ""))
    password = str(getattr(scraper, "ftp_password", ""))

    if mode == "hourly_delta":
        price_prefix, price_excl = "price", "pricefull"
        promo_prefix, promo_excl = "promo", "promofull"
    else:
        price_prefix, price_excl = "pricefull", None
        promo_prefix, promo_excl = "promofull", None

    target_set: set[str] | None = {str(sid) for sid in numeric_ids} if numeric_ids else None
    errors: list[str] = []

    async def _run_with_session(
        session: CerberusSession,
    ) -> tuple[list[Path], list[Path], list[str]]:
        price_paths: list[Path] = []
        promo_paths: list[Path] = []
        client, csrf = await session.ensure_logged_in(username, password)
        all_entries: list[dict[str, Any]] = []

        if mode == "hourly_delta" and numeric_ids:
            current_year = time.gmtime().tm_year
            for sid in numeric_ids:
                padded = str(sid).zfill(3)
                store_entries = await _cerberus_list_dir(
                    client,
                    csrf,
                    search_query=f"-{padded}-{current_year}",
                    max_items=100,
                )
                if not store_entries and len(padded) == 3:
                    store_entries = await _cerberus_list_dir(
                        client,
                        csrf,
                        search_query=f"-{str(sid).zfill(4)}-{current_year}",
                        max_items=100,
                    )
                all_entries.extend(store_entries)
        elif mode != "hourly_delta":
            # Cached once per chain sync so multi-chunk downloads never re-query /file/json/dir!
            all_entries = await session.get_full_dir_entries(username, password)
        else:
            for q in ("Price", "Promo"):
                all_entries.extend(
                    await _cerberus_list_dir(client, csrf, search_query=q, max_items=500)
                )

        per_type_cap = max_files_per_type or (len(numeric_ids) if numeric_ids else 5)
        selected_prices = _cerberus_select_latest_entries(
            all_entries,
            prefix=price_prefix,
            exclude_prefix=price_excl,
            target_store_ids=target_set,
            per_store=True,
            max_entries=per_type_cap,
        )
        selected_promos = _cerberus_select_latest_entries(
            all_entries,
            prefix=promo_prefix,
            exclude_prefix=promo_excl,
            target_store_ids=target_set,
            per_store=True,
            max_entries=per_type_cap,
        )

        for fname in selected_prices:
            try:
                price_paths.append(await _cerberus_download_file(client, fname, storage_dir))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Download {fname}: {exc}")

        for fname in selected_promos:
            try:
                promo_paths.append(await _cerberus_download_file(client, fname, storage_dir))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Download {fname}: {exc}")

        return price_paths, promo_paths, errors

    async def _run() -> tuple[list[Path], list[Path], list[str]]:
        if cerberus_session is not None:
            return await _run_with_session(cerberus_session)
        async with CerberusSession() as owned:
            return await _run_with_session(owned)

    return await asyncio.wait_for(_run(), timeout=timeout_sec)


async def _run_scrape_iter(
    scraper: Any,
    *,
    files_types: list[str],
    store_id: int | None = None,
    file_name_regex: str | None = None,
    limit: int | None = None,
) -> list[str]:
    """Consume scraper.scrape(...) async generator safely and collect any item errors."""
    errors: list[str] = []
    async for result in scraper.scrape(
        files_types=files_types,
        store_id=store_id,
        file_name_regex=file_name_regex,
        limit=limit,
    ):
        err = getattr(result, "error", None)
        if err:
            errors.append(str(err))
    return errors


async def download_store_files(
    scraper_key: str,
    work_dir: Path,
    *,
    timeout_sec: float = 45.0,
    cerberus_session: CerberusSession | None = None,
) -> tuple[list[Path], list[str]]:
    """Download the latest Stores XML/GZ file for a single chain into work_dir under /tmp."""
    configure_tmp_scraper_environment()
    from il_supermarket_scarper import FileTypesFilters

    scraper = _build_scraper_instance(scraper_key, work_dir)

    if _is_cerberus_scraper(scraper):
        return await _download_cerberus_store_files(
            scraper,
            work_dir,
            timeout_sec=timeout_sec,
            cerberus_session=cerberus_session,
        )

    errors = await asyncio.wait_for(
        _run_scrape_iter(
            scraper,
            files_types=[FileTypesFilters.STORE_FILE.name],
            limit=1,
        ),
        timeout=timeout_sec,
    )
    store_files, _, _ = _classify_downloaded_files(work_dir / "files")
    return deduplicate_latest_files(store_files, per_store=False), errors


async def download_price_and_promo_files(
    scraper_key: str,
    work_dir: Path,
    *,
    mode: str = "smart_radius",
    target_store_ids: list[str] | None = None,
    max_files_per_type: int | None = None,
    timeout_sec: float = 120.0,
    cerberus_session: CerberusSession | None = None,
) -> tuple[list[Path], list[Path], list[str]]:
    """Download compressed Price(Full) and Promo(Full) files for a chain into work_dir under /tmp."""
    configure_tmp_scraper_environment()
    from il_supermarket_scarper import FileTypesFilters

    if mode == "hourly_delta":
        price_type = FileTypesFilters.PRICE_FILE.name
        promo_type = FileTypesFilters.PROMO_FILE.name
    else:
        price_type = FileTypesFilters.PRICE_FULL_FILE.name
        promo_type = FileTypesFilters.PROMO_FULL_FILE.name

    scraper = _build_scraper_instance(scraper_key, work_dir)
    errors: list[str] = []

    numeric_ids: list[int] = []
    if target_store_ids:
        for sid in target_store_ids:
            cleaned = str(sid).strip().lstrip("0")
            if cleaned.isdigit() and int(cleaned) > 0:
                val = int(cleaned)
                if val not in numeric_ids:
                    numeric_ids.append(val)

    if _is_cerberus_scraper(scraper):
        return await _download_cerberus_price_and_promo_files(
            scraper,
            work_dir,
            mode=mode,
            numeric_ids=numeric_ids,
            max_files_per_type=max_files_per_type,
            timeout_sec=timeout_sec,
            cerberus_session=cerberus_session,
        )

    async def _execute() -> None:
        if numeric_ids and scraper_key in _MULTIPAGE_CHAINS:
            # Query each target store_id directly on MultiPageWeb portals (1 page per store)
            for sid_int in numeric_ids:
                for ftype in (price_type, promo_type):
                    try:
                        sub_errors = await asyncio.wait_for(
                            _run_scrape_iter(
                                scraper,
                                files_types=[ftype],
                                store_id=sid_int,
                                limit=1,
                            ),
                            timeout=min(25.0, timeout_sec),
                        )
                        errors.extend(sub_errors)
                    except TimeoutError:
                        errors.append(f"Timeout downloading store {sid_int} ({ftype})")
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"Store {sid_int} ({ftype}): {exc}")
        elif numeric_ids:
            # Single-pass multi-store regex filter per file type so price duplicates never starve promos
            alt = "|".join(re.escape(str(sid)) for sid in numeric_ids)
            regex = rf"-0*(?:{alt})-"
            per_type_limit = max_files_per_type if max_files_per_type else len(numeric_ids) * 2
            for ftype in (price_type, promo_type):
                sub_errors = await _run_scrape_iter(
                    scraper,
                    files_types=[ftype],
                    file_name_regex=regex,
                    limit=per_type_limit,
                )
                errors.extend(sub_errors)
        else:
            # Full or capped sync without store filter
            for ftype in (price_type, promo_type):
                sub_errors = await _run_scrape_iter(
                    scraper,
                    files_types=[ftype],
                    limit=max_files_per_type,
                )
                errors.extend(sub_errors)

    await asyncio.wait_for(_execute(), timeout=timeout_sec)
    _, price_files, promo_files = _classify_downloaded_files(work_dir / "files")
    return (
        deduplicate_latest_files(price_files, per_store=True),
        deduplicate_latest_files(promo_files, per_store=True),
        errors,
    )


def make_run_chain_tmpdir(run_id: int | str, scraper_key: str) -> Path:
    """Create an isolated temporary working directory strictly inside /tmp/dumps/<run_id>/<key>/."""
    sweep_stale_tmp_dumps()
    safe_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", scraper_key)
    path = TMP_DUMPS_ROOT / str(run_id) / safe_key
    path.mkdir(parents=True, exist_ok=True)
    return path


def cleanup_tmpdir(path: Path) -> None:
    """Immediately delete a temporary directory under /tmp/dumps to avoid filling Vercel's 512MB /tmp."""
    try:
        resolved = path.resolve()
        root_resolved = TMP_DUMPS_ROOT.resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            shutil.rmtree(resolved, ignore_errors=True)
            parent = resolved.parent
            if parent != root_resolved and root_resolved in parent.parents:
                try:
                    parent.rmdir()
                except OSError:
                    pass
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
