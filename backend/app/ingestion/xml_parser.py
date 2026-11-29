"""Streaming resilient XML parser (v1 & 2026 v2) and batched PostgreSQL upserts."""

from __future__ import annotations

import codecs
import gzip
import io
import logging
import re
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, BinaryIO
from zoneinfo import ZoneInfo

from lxml import etree
from psycopg import Connection

from app.db.cities import lookup_city_by_cbs, lookup_city_by_name

logger = logging.getLogger(__name__)

ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")

_NIQQUD_RE = re.compile(r"[\u0591-\u05C7]")
_QUOTES_RE = re.compile(r"""["'״׳`‘’“”]+""")
_PCT_SPACE_RE = re.compile(r"\s+%")
_PUNCT_SPACE_RE = re.compile(r"[,;/()\[\]{}|]+")
_MULTI_SPACE_RE = re.compile(r"\s+")
_NUM_UNIT_GLUE_RE = re.compile(r"(\d+(?:\.\d+)?)(גרם|גר|מל|קג|ליטר|יח)\b")
_UNIT_SYNONYMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\w)(?:גרם|גר|ג)(?!\w)"), "גרם"),
    (re.compile(r"(?<!\w)מל(?!\w)"), "מל"),
    (re.compile(r"(?<!\w)קג(?!\w)"), "קג"),
    (re.compile(r"(?<!\w)(?:ליטר|ל)(?!\w)"), "ליטר"),
)
_XML_ENCODING_RE = re.compile(rb'encoding\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_XML_DECL_ENCODING_REPLACE_RE = re.compile(
    rb'(<\?xml[^>]*encoding\s*=\s*["\'])([^"\']+)(["\'])',
    re.IGNORECASE,
)

_UNKNOWN_CITY_VALUES = frozenset({"", "unknown", "לא ידוע", "ללא", "none", "null", "-", "0"})


def normalize_hebrew_text(text: str | None) -> str:
    """Normalize Hebrew/Latin product or query text consistently for pg_trgm search.

    Pipeline:
    1. Strip Unicode Hebrew niqqud & cantillation marks.
    2. Strip quotes, geresh, gershayim, apostrophes (e.g. קוטג' -> קוטג, מע"מ -> מעמ).
    3. Normalize percent spacing (3 % -> 3%).
    4. Normalize punctuation to spaces and split glued number+unit (500גרם -> 500 גרם).
    5. Normalize Hebrew unit synonyms (גר'/גר/ג' -> גרם, מ"ל -> מל, ק"ג -> קג, ל' -> ליטר).
    6. Lowercase Latin characters and collapse whitespace.
    """
    if not text:
        return ""
    s = _NIQQUD_RE.sub("", text)
    s = _QUOTES_RE.sub("", s)
    s = _PCT_SPACE_RE.sub("%", s)
    s = _PUNCT_SPACE_RE.sub(" ", s)
    s = s.lower()
    s = _NUM_UNIT_GLUE_RE.sub(r"\1 \2", s)
    for pattern, replacement in _UNIT_SYNONYMS:
        s = pattern.sub(replacement, s)
    s = _MULTI_SPACE_RE.sub(" ", s).strip()
    return s


def normalize_numeric_id(raw: str | int | None, *, default: str = "") -> str:
    """Normalize numeric chain/subchain/store IDs by removing leading zeros cleanly."""
    if raw is None:
        return default
    cleaned = str(raw).strip()
    if not cleaned:
        return default
    if cleaned.isdigit():
        stripped = cleaned.lstrip("0")
        return stripped if stripped else "0"
    return cleaned


def is_sentinel_item_code(code: str | None) -> bool:
    """Return True if item_code is empty or an all-zero sentinel (e.g. '0000000000000')."""
    if not code:
        return True
    cleaned = code.strip()
    if not cleaned:
        return True
    return set(cleaned) == {"0"}


def canonical_item_code(raw_code: str | None, chain_id: str, is_weighted: bool) -> str | None:
    """Build canonical product item_code: shared EAN for packaged, chain-prefixed for weighted/short."""
    if is_sentinel_item_code(raw_code):
        return None
    code = str(raw_code).strip()
    # Weighted items or short/non-EAN internal retailer codes are prefixed by chain_id
    if is_weighted or len(code) < 8 or not code.isdigit():
        prefix = (chain_id or "chain").strip()
        return f"{prefix}:{code}"
    return code


def parse_decimal(raw: str | None, *, max_abs: Decimal | None = None) -> Decimal | None:
    """Safely parse a numeric string into Decimal, ignoring garbage like 'לא ידוע'."""
    if raw is None:
        return None
    cleaned = raw.strip().replace(",", "")
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if not val.is_finite():
        return None
    if max_abs is not None and abs(val) > max_abs:
        return None
    return val


def parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return int(Decimal(cleaned))
    except (InvalidOperation, ValueError):
        return None


def parse_bool_flag(raw: str | None) -> bool:
    if not raw:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "y"}


def parse_timestamp(date_str: str | None, time_str: str | None = None) -> datetime | None:
    """Parse Israeli XML timestamps (ISO 8601, date+time pairs, or plain dates) into UTC."""
    raw_date = (date_str or "").strip()
    raw_time = (time_str or "").strip()
    if not raw_date:
        return None

    # Normalize trailing Z or fractional precision issues
    candidates: list[str] = []
    if "T" in raw_date or " " in raw_date:
        candidates.append(raw_date)
    elif raw_time:
        candidates.append(f"{raw_date} {raw_time}")
        candidates.append(f"{raw_date}T{raw_time}")
    candidates.append(raw_date)

    formats = (
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
    )

    for candidate in candidates:
        iso_candidate = candidate[:-1] + "+00:00" if candidate.endswith("Z") else candidate
        try:
            dt = datetime.fromisoformat(iso_candidate)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ISRAEL_TZ)
            return dt.astimezone(UTC)
        except ValueError:
            pass
        for fmt in formats:
            try:
                dt = datetime.strptime(candidate, fmt)
                return dt.replace(tzinfo=ISRAEL_TZ).astimezone(UTC)
            except ValueError:
                continue
    return None


def normalize_discount_rate(raw_rate: Decimal | None) -> Decimal | None:
    """Normalize XML DiscountRate: basis points (>100, e.g. 2500 -> 25.00) or percentage."""
    if raw_rate is None or raw_rate <= 0:
        return None
    rate = raw_rate
    if rate > Decimal(100):
        rate = (rate / Decimal(100)).quantize(Decimal("0.01"))
    if rate <= 0 or rate > Decimal(100):
        return None
    return rate.quantize(Decimal("0.01"))


def parse_club_only(club_values: list[str]) -> bool:
    """Return True if any ClubID value indicates a loyalty/credit-card club restriction."""
    for raw in club_values:
        cleaned = (raw or "").strip()
        if not cleaned:
            continue
        # "0" or "0 - ..." or empty means open to all customers
        if cleaned == "0" or cleaned.startswith(("0 ", "0-")):
            continue
        if cleaned.isdigit() and int(cleaned) == 0:
            continue
        return True
    return False


def _local_tag(tag: Any) -> str:
    """Return lowercased XML tag local name without namespace prefix."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        tag = tag.rsplit("}", 1)[1]
    return tag.lower()


def _child_text_map(elem: etree._Element) -> dict[str, str]:
    """Collect direct child element text mapped by lowercased tag name."""
    out: dict[str, str] = {}
    for child in elem:
        name = _local_tag(child.tag)
        if name and name not in out:
            text = (child.text or "").strip()
            if text:
                out[name] = text
    return out


def _detect_and_transcode_to_utf8(raw_bytes: bytes) -> bytes:
    """Detect BOM / XML declaration / Hebrew legacy encoding and return clean UTF-8 bytes."""
    if not raw_bytes:
        return b""

    if raw_bytes.startswith(codecs.BOM_UTF16_LE):
        decoded = raw_bytes.decode("utf-16", errors="replace")
        utf8_bytes = decoded.encode("utf-8")
        return _XML_DECL_ENCODING_REPLACE_RE.sub(rb"\1UTF-8\3", utf8_bytes, count=1)

    if raw_bytes.startswith(codecs.BOM_UTF16_BE):
        decoded = raw_bytes.decode("utf-16", errors="replace")
        utf8_bytes = decoded.encode("utf-8")
        return _XML_DECL_ENCODING_REPLACE_RE.sub(rb"\1UTF-8\3", utf8_bytes, count=1)

    if raw_bytes.startswith(codecs.BOM_UTF8):
        return raw_bytes[len(codecs.BOM_UTF8) :]

    # Inspect XML header declaration (first 256 bytes)
    head = raw_bytes[:256]
    enc_match = _XML_ENCODING_RE.search(head)
    if enc_match:
        declared = enc_match.group(1).decode("ascii", errors="ignore").strip().lower()
        if declared in {"windows-1255", "cp1255", "iso-8859-8", "iso-8859-8-i", "hebrew"}:
            py_enc = "cp1255" if declared in {"windows-1255", "cp1255", "hebrew"} else "iso-8859-8"
            decoded = raw_bytes.decode(py_enc, errors="replace")
            utf8_bytes = decoded.encode("utf-8")
            return _XML_DECL_ENCODING_REPLACE_RE.sub(rb"\1UTF-8\3", utf8_bytes, count=1)
        if declared in {"utf-16", "utf-16le", "utf-16be"}:
            decoded = raw_bytes.decode(declared, errors="replace")
            utf8_bytes = decoded.encode("utf-8")
            return _XML_DECL_ENCODING_REPLACE_RE.sub(rb"\1UTF-8\3", utf8_bytes, count=1)

    # Probe UTF-8 validity on first 16KB; if invalid, fall back to Windows-1255
    sample = raw_bytes[:16384]
    try:
        sample.decode("utf-8")
        return raw_bytes
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("cp1255", errors="replace")
        utf8_bytes = decoded.encode("utf-8")
        return _XML_DECL_ENCODING_REPLACE_RE.sub(rb"\1UTF-8\3", utf8_bytes, count=1)


def _read_uncompressed_bytes(source: Path | str | bytes | BinaryIO) -> bytes:
    """Read XML bytes from a path, raw bytes, or file-like object, decompressing .gz/.zip by magic bytes."""
    if isinstance(source, (str, Path)):
        raw = Path(source).read_bytes()
    elif isinstance(source, bytes):
        raw = source
    else:
        raw = source.read()

    if not raw:
        return b""

    # Magic-byte detection: gzip (\x1f\x8b) or zip (PK)
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    elif raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            xml_names = [n for n in names if n.lower().endswith(".xml")]
            target = xml_names[0] if xml_names else (names[0] if names else None)
            raw = zf.read(target) if target else b""

    return _detect_and_transcode_to_utf8(raw)


@contextmanager
def open_xml_stream(source: Path | str | bytes | BinaryIO) -> Iterator[io.BytesIO]:
    """Yield a clean UTF-8 BytesIO stream suitable for streaming lxml.etree.iterparse."""
    data = _read_uncompressed_bytes(source)
    stream = io.BytesIO(data)
    try:
        yield stream
    finally:
        stream.close()


# =============================================================================
# Parsed Data Structures
# =============================================================================


@dataclass(slots=True)
class ParsedStore:
    chain_id: str
    sub_chain_id: str
    store_id: str
    name: str
    city: str | None = None
    address: str | None = None
    zip_code: str | None = None
    lat: float | None = None
    lng: float | None = None
    geocode_precision: str = "missing"


@dataclass(slots=True)
class ParsedPriceItem:
    item_code: str
    canonical_name: str
    normalized_text: str
    manufacturer: str | None
    quantity: Decimal | None
    unit_of_measure: str | None
    is_weighted: bool
    price: Decimal
    unit_price: Decimal | None
    item_name_in_store: str
    updated_at: datetime


@dataclass(slots=True)
class ParsedPriceFile:
    chain_id: str
    sub_chain_id: str
    store_id: str
    items: list[ParsedPriceItem] = field(default_factory=list)


@dataclass(slots=True)
class ParsedPromoItemOverride:
    item_code: str
    min_qty: Decimal | None = None
    max_qty: Decimal | None = None
    discounted_price: Decimal | None = None
    discount_rate: Decimal | None = None
    reward_type: int | None = None
    min_purchase_amount: Decimal | None = None


@dataclass(slots=True)
class ParsedPromotion:
    promotion_id: str
    description: str | None
    start_date: datetime | None
    end_date: datetime | None
    min_qty: Decimal | None
    max_qty: Decimal | None
    discounted_price: Decimal | None
    discount_rate: Decimal | None
    reward_type: int | None
    club_only: bool
    min_purchase_amount: Decimal | None
    items: list[ParsedPromoItemOverride] = field(default_factory=list)


@dataclass(slots=True)
class ParsedPromoFile:
    chain_id: str
    sub_chain_id: str
    store_id: str
    promotions: list[ParsedPromotion] = field(default_factory=list)


# =============================================================================
# Streaming Parsers
# =============================================================================


def _resolve_store_city(raw_city: str | None, store_name: str | None, address: str | None) -> tuple[str | None, float | None, float | None, str]:
    """Resolve raw <City> (Hebrew text or numeric CBS code) and return (city_he, lat, lng, precision)."""
    cleaned = (raw_city or "").strip()
    if cleaned.lower() in _UNKNOWN_CITY_VALUES:
        cleaned = ""

    # 1. Numeric CBS locality code (e.g. "3000" -> ירושלים)
    if cleaned.isdigit():
        match = lookup_city_by_cbs(cleaned)
        if match:
            return match["name_he"], float(match["lat"]), float(match["lng"]), "city"
        return None, None, None, "missing"

    # 2. Direct Hebrew/English city lookup
    if cleaned:
        match = lookup_city_by_name(cleaned)
        if match:
            return match["name_he"], float(match["lat"]), float(match["lng"]), "city"
        return cleaned, None, None, "missing"

    # 3. Fallback: try inferring city from address or store name
    for candidate in (address, store_name):
        if candidate:
            match = lookup_city_by_name(candidate)
            if match:
                return match["name_he"], float(match["lat"]), float(match["lng"]), "city"

    return None, None, None, "missing"


def parse_stores_xml(source: Path | str | bytes | BinaryIO, default_chain_id: str = "") -> list[ParsedStore]:
    """Stream-parse an Israeli Stores XML file (handles v1, v2, UTF-16-LE, CBS city codes)."""
    stores: list[ParsedStore] = []
    seen_keys: set[tuple[str, str]] = set()
    chain_id = default_chain_id.strip()
    current_sub_chain_id = ""

    with open_xml_stream(source) as stream:
        if stream.getbuffer().nbytes == 0:
            return []
        context = etree.iterparse(stream, events=("start", "end"), recover=True)
        for event, elem in context:
            tag = _local_tag(elem.tag)
            if event == "end":
                if tag == "chainid":
                    val = (elem.text or "").strip()
                    if val:
                        chain_id = val
                elif tag == "subchainid":
                    # Only treat SubChainID outside <Store> as the current subchain section header
                    parent_tag = _local_tag(elem.getparent().tag) if elem.getparent() is not None else ""
                    if parent_tag != "store":
                        current_sub_chain_id = normalize_numeric_id(elem.text, default="")
                elif tag == "store":
                    fields = _child_text_map(elem)
                    store_id = normalize_numeric_id(fields.get("storeid"), default="")
                    if not store_id:
                        elem.clear()
                        continue

                    sub_id = normalize_numeric_id(fields.get("subchainid"), default=current_sub_chain_id)
                    if sub_id == "0":
                        sub_id = ""

                    name = (
                        fields.get("storename")
                        or fields.get("bikoretno")
                        or f"סניף {store_id}"
                    ).strip()
                    address = fields.get("address")
                    if address and address.strip().lower() in _UNKNOWN_CITY_VALUES:
                        address = None
                    zip_code = fields.get("zipcode")
                    if zip_code and zip_code.strip().lower() in _UNKNOWN_CITY_VALUES:
                        zip_code = None

                    city, lat, lng, precision = _resolve_store_city(fields.get("city"), name, address)

                    dedup_key = (sub_id, store_id)
                    if dedup_key not in seen_keys:
                        seen_keys.add(dedup_key)
                        stores.append(
                            ParsedStore(
                                chain_id=chain_id or default_chain_id,
                                sub_chain_id=sub_id,
                                store_id=store_id,
                                name=name,
                                city=city,
                                address=address,
                                zip_code=zip_code,
                                lat=lat,
                                lng=lng,
                                geocode_precision=precision,
                            )
                        )
                    elem.clear()

    return stores


def parse_prices_xml(source: Path | str | bytes | BinaryIO, default_chain_id: str = "") -> ParsedPriceFile:
    """Stream-parse an Israeli Price / PriceFull XML file (v1 & 2026 v2)."""
    chain_id = default_chain_id.strip()
    sub_chain_id = ""
    store_id = ""
    items_by_code: dict[str, ParsedPriceItem] = {}
    now_utc = datetime.now(UTC)

    with open_xml_stream(source) as stream:
        if stream.getbuffer().nbytes == 0:
            return ParsedPriceFile(chain_id=chain_id, sub_chain_id=sub_chain_id, store_id=store_id)
        context = etree.iterparse(stream, events=("end",), recover=True)
        for _event, elem in context:
            tag = _local_tag(elem.tag)
            if tag == "chainid" and not chain_id:
                val = (elem.text or "").strip()
                if val:
                    chain_id = val
            elif tag == "subchainid" and not sub_chain_id:
                val = normalize_numeric_id(elem.text, default="")
                sub_chain_id = "" if val == "0" else val
            elif tag == "storeid" and not store_id:
                store_id = normalize_numeric_id(elem.text, default="")
            elif tag == "item":
                fields = _child_text_map(elem)
                item_status = fields.get("itemstatus", "1").strip()
                price = parse_decimal(fields.get("itemprice"), max_abs=Decimal("99999999.99"))
                if price is None or price <= 0 or (item_status == "0" and price <= 0):
                    elem.clear()
                    continue

                is_weighted = parse_bool_flag(fields.get("bisweighted"))
                code = canonical_item_code(fields.get("itemcode"), chain_id or default_chain_id, is_weighted)
                item_name = (fields.get("itemname") or "").strip()
                if not code or not item_name:
                    elem.clear()
                    continue

                manufacturer = (
                    fields.get("manufacturename")
                    or fields.get("manufacturername")
                    or None
                )
                quantity = parse_decimal(fields.get("quantity"), max_abs=Decimal("9999999.999"))
                unit_of_measure = fields.get("unitofmeasure") or fields.get("unitqty") or None
                unit_price = parse_decimal(fields.get("unitofmeasureprice"), max_abs=Decimal("99999999.99"))
                updated_at = (
                    parse_timestamp(fields.get("priceupdatetime"))
                    or parse_timestamp(fields.get("priceupdatedate"))
                    or now_utc
                )

                items_by_code[code] = ParsedPriceItem(
                    item_code=code,
                    canonical_name=item_name,
                    normalized_text=normalize_hebrew_text(item_name),
                    manufacturer=manufacturer,
                    quantity=quantity,
                    unit_of_measure=unit_of_measure,
                    is_weighted=is_weighted,
                    price=price.quantize(Decimal("0.01")),
                    unit_price=unit_price.quantize(Decimal("0.01")) if unit_price is not None and unit_price >= 0 else None,
                    item_name_in_store=item_name,
                    updated_at=updated_at,
                )
                elem.clear()

    return ParsedPriceFile(
        chain_id=chain_id or default_chain_id,
        sub_chain_id=sub_chain_id,
        store_id=store_id,
        items=list(items_by_code.values()),
    )


def _extract_promo_club_values(promo_elem: etree._Element) -> list[str]:
    values: list[str] = []
    for child in promo_elem:
        ctag = _local_tag(child.tag)
        if ctag == "clubid" and child.text:
            values.append(child.text.strip())
        elif ctag == "clubs":
            for sub in child:
                if _local_tag(sub.tag) == "clubid" and sub.text:
                    values.append(sub.text.strip())
    return values


def _extract_v2_promo_items(
    promo_elem: etree._Element,
    chain_id: str,
) -> list[ParsedPromoItemOverride]:
    """Extract 2026 XML v2 <Groups><Group><PromotionItems><PromotionItem> entries."""
    items_map: dict[str, ParsedPromoItemOverride] = {}
    for child in promo_elem:
        if _local_tag(child.tag) != "groups":
            continue
        for group in child:
            if _local_tag(group.tag) != "group":
                continue
            group_fields = _child_text_map(group)
            group_min_purchase = parse_decimal(
                group_fields.get("minpurchaseamount"),
                max_abs=Decimal("99999999.99"),
            )
            for gchild in group:
                if _local_tag(gchild.tag) != "promotionitems":
                    continue
                for pitem in gchild:
                    if _local_tag(pitem.tag) not in {"promotionitem", "item"}:
                        continue
                    pf = _child_text_map(pitem)
                    is_weighted = parse_bool_flag(pf.get("bisweighted"))
                    code = canonical_item_code(pf.get("itemcode"), chain_id, is_weighted)
                    if not code:
                        continue
                    disc_price = parse_decimal(pf.get("discountedprice"), max_abs=Decimal("99999999.99"))
                    if disc_price is not None and disc_price <= 0:
                        disc_price = None
                    disc_rate = normalize_discount_rate(parse_decimal(pf.get("discountrate")))
                    min_qty = parse_decimal(pf.get("minqty"), max_abs=Decimal("9999999.999"))
                    max_qty = parse_decimal(pf.get("maxqty"), max_abs=Decimal("9999999.999"))
                    if max_qty is not None and max_qty <= 0:
                        max_qty = None
                    reward_type = parse_int(pf.get("rewardtype"))
                    min_purch = (
                        parse_decimal(pf.get("minpurchaseamount"), max_abs=Decimal("99999999.99"))
                        or group_min_purchase
                    )
                    items_map[code] = ParsedPromoItemOverride(
                        item_code=code,
                        min_qty=min_qty,
                        max_qty=max_qty,
                        discounted_price=disc_price.quantize(Decimal("0.01")) if disc_price is not None else None,
                        discount_rate=disc_rate,
                        reward_type=reward_type,
                        min_purchase_amount=min_purch.quantize(Decimal("0.01")) if min_purch is not None and min_purch > 0 else None,
                    )
    return list(items_map.values())


def _extract_v1_promo_items(
    promo_elem: etree._Element,
    chain_id: str,
) -> list[ParsedPromoItemOverride]:
    """Extract legacy XML v1 <PromotionItems><Item><ItemCode> entries."""
    items_map: dict[str, ParsedPromoItemOverride] = {}
    for child in promo_elem:
        if _local_tag(child.tag) != "promotionitems":
            continue
        for item_el in child:
            if _local_tag(item_el.tag) not in {"item", "promotionitem"}:
                continue
            pf = _child_text_map(item_el)
            is_weighted = parse_bool_flag(pf.get("bisweighted")) or pf.get("itemtype") == "0"
            code = canonical_item_code(pf.get("itemcode"), chain_id, is_weighted)
            if not code:
                continue
            items_map[code] = ParsedPromoItemOverride(item_code=code)
    return list(items_map.values())


def parse_promos_xml(source: Path | str | bytes | BinaryIO, default_chain_id: str = "") -> ParsedPromoFile:
    """Stream-parse an Israeli Promo / PromoFull XML file (both legacy v1 and 2026 v2 schemas)."""
    chain_id = default_chain_id.strip()
    sub_chain_id = ""
    store_id = ""
    promos_by_id: dict[str, ParsedPromotion] = {}

    with open_xml_stream(source) as stream:
        if stream.getbuffer().nbytes == 0:
            return ParsedPromoFile(chain_id=chain_id, sub_chain_id=sub_chain_id, store_id=store_id)
        context = etree.iterparse(stream, events=("end",), recover=True)
        for _event, elem in context:
            tag = _local_tag(elem.tag)
            if tag == "chainid" and not chain_id:
                val = (elem.text or "").strip()
                if val:
                    chain_id = val
            elif tag == "subchainid" and not sub_chain_id:
                val = normalize_numeric_id(elem.text, default="")
                sub_chain_id = "" if val == "0" else val
            elif tag == "storeid" and not store_id:
                store_id = normalize_numeric_id(elem.text, default="")
            elif tag == "promotion":
                fields = _child_text_map(elem)
                promo_id = (fields.get("promotionid") or "").strip()
                if not promo_id:
                    elem.clear()
                    continue

                effective_chain_id = chain_id or default_chain_id
                v2_items = _extract_v2_promo_items(elem, effective_chain_id)
                items = v2_items if v2_items else _extract_v1_promo_items(elem, effective_chain_id)
                if not items:
                    elem.clear()
                    continue

                start_date = (
                    parse_timestamp(fields.get("promotionstartdatetime"))
                    or parse_timestamp(fields.get("promotionstartdate"), fields.get("promotionstarthour"))
                )
                end_date = (
                    parse_timestamp(fields.get("promotionenddatetime"))
                    or parse_timestamp(fields.get("promotionenddate"), fields.get("promotionendhour"))
                )
                min_qty = parse_decimal(fields.get("minqty"), max_abs=Decimal("9999999.999"))
                max_qty = parse_decimal(fields.get("maxqty"), max_abs=Decimal("9999999.999"))
                if max_qty is not None and max_qty <= 0:
                    max_qty = None
                disc_price = parse_decimal(fields.get("discountedprice"), max_abs=Decimal("99999999.99"))
                if disc_price is not None and disc_price <= 0:
                    disc_price = None
                disc_rate = normalize_discount_rate(parse_decimal(fields.get("discountrate")))
                reward_type = parse_int(fields.get("rewardtype"))
                min_purchase = parse_decimal(fields.get("minpurchaseamount"), max_abs=Decimal("99999999.99"))
                if min_purchase is not None and min_purchase <= 0:
                    min_purchase = None

                club_only = parse_club_only(_extract_promo_club_values(elem))

                promos_by_id[promo_id] = ParsedPromotion(
                    promotion_id=promo_id,
                    description=fields.get("promotiondescription"),
                    start_date=start_date,
                    end_date=end_date,
                    min_qty=min_qty,
                    max_qty=max_qty,
                    discounted_price=disc_price.quantize(Decimal("0.01")) if disc_price is not None else None,
                    discount_rate=disc_rate,
                    reward_type=reward_type,
                    club_only=club_only,
                    min_purchase_amount=min_purchase.quantize(Decimal("0.01")) if min_purchase is not None else None,
                    items=items,
                )
                elem.clear()

    return ParsedPromoFile(
        chain_id=chain_id or default_chain_id,
        sub_chain_id=sub_chain_id,
        store_id=store_id,
        promotions=list(promos_by_id.values()),
    )


# =============================================================================
# Batched PostgreSQL Upserts (Supabase / PgBouncer-Safe)
# =============================================================================


def resolve_store_db_id(
    conn: Connection[Any],
    chain_db_id: int,
    sub_chain_id: str,
    store_id: str,
) -> int | None:
    """Resolve (chain_db_id, sub_chain_id, store_id) to stores.id, handling SubChainID=000 fallback."""
    norm_sub = "" if normalize_numeric_id(sub_chain_id, default="") in {"", "0"} else normalize_numeric_id(sub_chain_id)
    norm_store = normalize_numeric_id(store_id, default="")
    if not norm_store:
        return None

    with conn.cursor() as cur:
        # 1. Exact match on (chain_db_id, sub_chain_id, store_id)
        cur.execute(
            """
            SELECT id
            FROM public.stores
            WHERE chain_db_id = %s
              AND sub_chain_id = %s
              AND store_id = %s
            LIMIT 1
            """,
            (chain_db_id, norm_sub, norm_store),
        )
        row = cur.fetchone()
        if row:
            return int(row["id"])

        # 2. Fallback when Promo/Price XML uses SubChainID=000 or different zero-padding
        cur.execute(
            """
            SELECT id
            FROM public.stores
            WHERE chain_db_id = %s
              AND (store_id = %s OR LTRIM(store_id, '0') = %s)
            ORDER BY CASE WHEN sub_chain_id = %s THEN 0 ELSE 1 END, id ASC
            LIMIT 1
            """,
            (chain_db_id, norm_store, norm_store, norm_sub),
        )
        row = cur.fetchone()
        return int(row["id"]) if row else None


def upsert_stores(
    conn: Connection[Any],
    chain_db_id: int,
    stores: list[ParsedStore],
) -> int:
    """Batch upsert stores while preserving already-geocoded exact coordinates."""
    if not stores:
        return 0

    deduped: dict[tuple[str, str], ParsedStore] = {}
    for st in stores:
        key = (st.sub_chain_id, st.store_id)
        deduped[key] = st

    rows = [
        (
            chain_db_id,
            st.store_id,
            st.sub_chain_id,
            st.name,
            st.city,
            st.address,
            st.zip_code,
            st.lat,
            st.lng,
            st.geocode_precision,
        )
        for st in deduped.values()
    ]

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.stores (
                chain_db_id, store_id, sub_chain_id, name, city, address, zip_code,
                lat, lng, geocode_precision
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (chain_db_id, sub_chain_id, store_id) DO UPDATE
            SET name = EXCLUDED.name,
                city = COALESCE(EXCLUDED.city, public.stores.city),
                address = COALESCE(EXCLUDED.address, public.stores.address),
                zip_code = COALESCE(EXCLUDED.zip_code, public.stores.zip_code),
                lat = CASE
                    WHEN public.stores.geocode_precision = 'exact' AND public.stores.lat IS NOT NULL
                        THEN public.stores.lat
                    WHEN public.stores.lat IS NOT NULL AND EXCLUDED.lat IS NULL
                        THEN public.stores.lat
                    ELSE EXCLUDED.lat
                END,
                lng = CASE
                    WHEN public.stores.geocode_precision = 'exact' AND public.stores.lng IS NOT NULL
                        THEN public.stores.lng
                    WHEN public.stores.lng IS NOT NULL AND EXCLUDED.lng IS NULL
                        THEN public.stores.lng
                    ELSE EXCLUDED.lng
                END,
                geocode_precision = CASE
                    WHEN public.stores.geocode_precision = 'exact' AND public.stores.lat IS NOT NULL
                        THEN 'exact'
                    WHEN public.stores.lat IS NOT NULL AND EXCLUDED.lat IS NULL
                        THEN public.stores.geocode_precision
                    ELSE EXCLUDED.geocode_precision
                END
            """,
            rows,
        )
    return len(rows)


def upsert_products_and_prices(
    conn: Connection[Any],
    store_db_id: int,
    items: list[ParsedPriceItem],
    *,
    batch_size: int = 1000,
) -> int:
    """Batch upsert products and store_prices using PostgreSQL UNNEST for high throughput."""
    if not items:
        return 0

    deduped = {item.item_code: item for item in items}
    item_list = list(deduped.values())
    total_upserted = 0

    with conn.cursor() as cur:
        for start in range(0, len(item_list), batch_size):
            chunk = item_list[start : start + batch_size]

            codes = [it.item_code for it in chunk]
            names = [it.canonical_name for it in chunk]
            manufacturers = [it.manufacturer for it in chunk]
            quantities = [it.quantity for it in chunk]
            units = [it.unit_of_measure for it in chunk]
            weighted_flags = [it.is_weighted for it in chunk]
            norm_texts = [it.normalized_text for it in chunk]

            cur.execute(
                """
                INSERT INTO public.products (
                    item_code, canonical_name, manufacturer, quantity,
                    unit_of_measure, is_weighted, normalized_text
                )
                SELECT *
                FROM UNNEST(
                    %s::text[], %s::text[], %s::text[], %s::numeric[],
                    %s::text[], %s::boolean[], %s::text[]
                )
                ON CONFLICT (item_code) DO UPDATE
                SET canonical_name = EXCLUDED.canonical_name,
                    manufacturer = COALESCE(EXCLUDED.manufacturer, public.products.manufacturer),
                    quantity = COALESCE(EXCLUDED.quantity, public.products.quantity),
                    unit_of_measure = COALESCE(EXCLUDED.unit_of_measure, public.products.unit_of_measure),
                    is_weighted = EXCLUDED.is_weighted,
                    normalized_text = EXCLUDED.normalized_text
                WHERE public.products.canonical_name IS DISTINCT FROM EXCLUDED.canonical_name
                   OR public.products.normalized_text IS DISTINCT FROM EXCLUDED.normalized_text
                   OR (
                       EXCLUDED.manufacturer IS NOT NULL
                       AND public.products.manufacturer IS DISTINCT FROM EXCLUDED.manufacturer
                   )
                   OR (
                       EXCLUDED.quantity IS NOT NULL
                       AND public.products.quantity IS DISTINCT FROM EXCLUDED.quantity
                   )
                   OR (
                       EXCLUDED.unit_of_measure IS NOT NULL
                       AND public.products.unit_of_measure IS DISTINCT FROM EXCLUDED.unit_of_measure
                   )
                """,
                (codes, names, manufacturers, quantities, units, weighted_flags, norm_texts),
            )

            store_ids = [store_db_id] * len(chunk)
            prices = [it.price for it in chunk]
            unit_prices = [it.unit_price for it in chunk]
            store_names = [it.item_name_in_store for it in chunk]
            updated_ats = [it.updated_at for it in chunk]

            cur.execute(
                """
                INSERT INTO public.store_prices (
                    store_db_id, item_code, price, unit_price, item_name_in_store, updated_at
                )
                SELECT *
                FROM UNNEST(
                    %s::bigint[], %s::text[], %s::numeric[], %s::numeric[],
                    %s::text[], %s::timestamptz[]
                )
                ON CONFLICT (store_db_id, item_code) DO UPDATE
                SET price = EXCLUDED.price,
                    unit_price = EXCLUDED.unit_price,
                    item_name_in_store = EXCLUDED.item_name_in_store,
                    updated_at = EXCLUDED.updated_at
                WHERE public.store_prices.price IS DISTINCT FROM EXCLUDED.price
                   OR public.store_prices.unit_price IS DISTINCT FROM EXCLUDED.unit_price
                   OR public.store_prices.item_name_in_store IS DISTINCT FROM EXCLUDED.item_name_in_store
                   OR public.store_prices.updated_at IS DISTINCT FROM EXCLUDED.updated_at
                """,
                (store_ids, codes, prices, unit_prices, store_names, updated_ats),
            )
            total_upserted += len(chunk)

    return total_upserted


def upsert_promotions(
    conn: Connection[Any],
    store_db_id: int,
    promotions: list[ParsedPromotion],
    *,
    batch_size: int = 500,
) -> int:
    """Batch upsert promotions and their v1/v2 promotion_items for a single store."""
    if not promotions:
        return 0

    now_utc = datetime.now(UTC)
    # Skip already-expired promotions on ingest to keep DB lean
    active_promos = [
        p for p in promotions if p.end_date is None or p.end_date >= now_utc
    ]
    if not active_promos:
        return 0

    deduped = {p.promotion_id: p for p in active_promos}
    promo_list = list(deduped.values())
    promo_id_to_db_id: dict[str, int] = {}

    with conn.cursor() as cur:
        for start in range(0, len(promo_list), batch_size):
            chunk = promo_list[start : start + batch_size]
            cur.execute(
                """
                INSERT INTO public.promotions (
                    store_db_id, promotion_id, description, start_date, end_date,
                    min_qty, max_qty, discounted_price, discount_rate, reward_type,
                    club_only, min_purchase_amount
                )
                SELECT *
                FROM UNNEST(
                    %s::bigint[], %s::text[], %s::text[], %s::timestamptz[], %s::timestamptz[],
                    %s::numeric[], %s::numeric[], %s::numeric[], %s::numeric[], %s::integer[],
                    %s::boolean[], %s::numeric[]
                )
                ON CONFLICT (store_db_id, promotion_id) DO UPDATE
                SET description = EXCLUDED.description,
                    start_date = EXCLUDED.start_date,
                    end_date = EXCLUDED.end_date,
                    min_qty = EXCLUDED.min_qty,
                    max_qty = EXCLUDED.max_qty,
                    discounted_price = EXCLUDED.discounted_price,
                    discount_rate = EXCLUDED.discount_rate,
                    reward_type = EXCLUDED.reward_type,
                    club_only = EXCLUDED.club_only,
                    min_purchase_amount = EXCLUDED.min_purchase_amount
                RETURNING id, promotion_id
                """,
                (
                    [store_db_id] * len(chunk),
                    [p.promotion_id for p in chunk],
                    [p.description for p in chunk],
                    [p.start_date for p in chunk],
                    [p.end_date for p in chunk],
                    [p.min_qty for p in chunk],
                    [p.max_qty for p in chunk],
                    [p.discounted_price for p in chunk],
                    [p.discount_rate for p in chunk],
                    [p.reward_type for p in chunk],
                    [p.club_only for p in chunk],
                    [p.min_purchase_amount for p in chunk],
                ),
            )
            for row in cur.fetchall():
                promo_id_to_db_id[str(row["promotion_id"])] = int(row["id"])

        # Collect all promotion_items with per-item v2 override columns
        all_pi_rows: list[tuple[int, str, Decimal | None, Decimal | None, Decimal | None, Decimal | None, int | None, Decimal | None]] = []
        touched_promo_db_ids: list[int] = []
        for promo in promo_list:
            promo_db_id = promo_id_to_db_id.get(promo.promotion_id)
            if promo_db_id is None:
                continue
            touched_promo_db_ids.append(promo_db_id)
            seen_items: set[str] = set()
            for ov in promo.items:
                if ov.item_code in seen_items:
                    continue
                seen_items.add(ov.item_code)
                all_pi_rows.append(
                    (
                        promo_db_id,
                        ov.item_code,
                        ov.min_qty,
                        ov.max_qty,
                        ov.discounted_price,
                        ov.discount_rate,
                        ov.reward_type,
                        ov.min_purchase_amount,
                    )
                )

        if touched_promo_db_ids:
            # Replace items for refreshed promotions cleanly so stale item links don't linger
            cur.execute(
                "DELETE FROM public.promotion_items WHERE promotion_db_id = ANY(%s::bigint[])",
                (touched_promo_db_ids,),
            )

        for start in range(0, len(all_pi_rows), 2000):
            chunk_pi = all_pi_rows[start : start + 2000]
            cur.execute(
                """
                INSERT INTO public.promotion_items (
                    promotion_db_id, item_code, min_qty, max_qty,
                    discounted_price, discount_rate, reward_type, min_purchase_amount
                )
                SELECT *
                FROM UNNEST(
                    %s::bigint[], %s::text[], %s::numeric[], %s::numeric[],
                    %s::numeric[], %s::numeric[], %s::integer[], %s::numeric[]
                )
                ON CONFLICT (promotion_db_id, item_code) DO UPDATE
                SET min_qty = EXCLUDED.min_qty,
                    max_qty = EXCLUDED.max_qty,
                    discounted_price = EXCLUDED.discounted_price,
                    discount_rate = EXCLUDED.discount_rate,
                    reward_type = EXCLUDED.reward_type,
                    min_purchase_amount = EXCLUDED.min_purchase_amount
                """,
                (
                    [r[0] for r in chunk_pi],
                    [r[1] for r in chunk_pi],
                    [r[2] for r in chunk_pi],
                    [r[3] for r in chunk_pi],
                    [r[4] for r in chunk_pi],
                    [r[5] for r in chunk_pi],
                    [r[6] for r in chunk_pi],
                    [r[7] for r in chunk_pi],
                ),
            )

    return len(promo_list)
