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
from typing import Any

logger = logging.getLogger(__name__)

TMP_DUMPS_ROOT = Path("/tmp/dumps")
TMP_CACHE_ROOT = Path("/tmp/il_scraper_cache")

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

    # Cerberus FTP servers (Rami Levy, Yohananof, etc.) sometimes return private PASV IPs
    # behind NAT when accessed from cloud VMs; trusting the server host avoids PASV timeouts.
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
) -> tuple[list[Path], list[str]]:
    """Download the latest Stores XML/GZ file for a single chain into work_dir under /tmp."""
    configure_tmp_scraper_environment()
    from il_supermarket_scarper import FileTypesFilters

    scraper = _build_scraper_instance(scraper_key, work_dir)
    errors = await asyncio.wait_for(
        _run_scrape_iter(
            scraper,
            files_types=[FileTypesFilters.STORE_FILE.name],
            limit=1,
        ),
        timeout=timeout_sec,
    )
    store_files, _, _ = _classify_downloaded_files(work_dir / "files")
    return store_files, errors


async def download_price_and_promo_files(
    scraper_key: str,
    work_dir: Path,
    *,
    mode: str = "smart_radius",
    target_store_ids: list[str] | None = None,
    max_files_per_type: int | None = None,
    timeout_sec: float = 120.0,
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
    return price_files, promo_files, errors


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
