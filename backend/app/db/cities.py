"""Loader and fast lookup helpers for Israeli cities and CBS locality codes."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "israel_cities.json"

_INTRA_WORD_MARKS_RE = re.compile(r"""["'״׳`‘’“”\u0591-\u05C7]+""")
_SEPARATOR_RE = re.compile(r"[,.\-/()]+")
_SPACE_RE = re.compile(r"\s+")


def _normalize_city_text(text: str) -> str:
    cleaned = _INTRA_WORD_MARKS_RE.sub("", text.strip().lower())
    cleaned = _SEPARATOR_RE.sub(" ", cleaned)
    return _SPACE_RE.sub(" ", cleaned).strip()


@lru_cache(maxsize=1)
def get_all_cities() -> tuple[dict[str, Any], ...]:
    """Load the static Israeli cities dataset from israel_cities.json."""
    with DATA_PATH.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return tuple(raw)


@lru_cache(maxsize=1)
def _build_indexes() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
    by_cbs: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    all_terms: list[tuple[str, dict[str, Any]]] = []

    for city in get_all_cities():
        cbs = str(city["cbs_code"]).strip().lstrip("0") or "0"
        by_cbs[cbs] = city
        by_cbs[str(city["cbs_code"]).strip()] = city

        terms = [city["name_he"], city["name_en"], *city.get("aliases", [])]
        for term in terms:
            norm = _normalize_city_text(str(term))
            if norm:
                by_name.setdefault(norm, city)
                all_terms.append((norm, city))

    # Sort longest terms first so compound city names (e.g. "ראשון לציון") match before substrings
    all_terms.sort(key=lambda item: len(item[0]), reverse=True)
    return by_cbs, by_name, all_terms


def lookup_city_by_cbs(cbs_code: str | int) -> dict[str, Any] | None:
    """Resolve an Israeli CBS numeric locality code (סמל יישוב) to city metadata."""
    by_cbs, _, _ = _build_indexes()
    raw = str(cbs_code).strip()
    if not raw:
        return None
    if raw in by_cbs:
        return by_cbs[raw]
    stripped = raw.lstrip("0")
    return by_cbs.get(stripped)


def lookup_city_by_name(query: str) -> dict[str, Any] | None:
    """Match a Hebrew/English city name, alias, CBS code, or street address containing a city name."""
    raw = (query or "").strip()
    if not raw:
        return None

    # Pure digits -> try CBS locality code first
    if raw.isdigit():
        match = lookup_city_by_cbs(raw)
        if match:
            return match

    _, by_name, all_terms = _build_indexes()
    norm_q = _normalize_city_text(raw)
    if not norm_q:
        return None

    if norm_q in by_name:
        return by_name[norm_q]

    # Check comma-separated address segments (e.g. "הרצל 15, תל אביב") from right to left
    for part in reversed([p.strip() for p in raw.split(",") if p.strip()]):
        norm_part = _normalize_city_text(part)
        if norm_part in by_name:
            return by_name[norm_part]

    # Boundary-aware substring match against known city names & aliases (longest first)
    padded_q = f" {norm_q} "
    for term, city in all_terms:
        if len(term) >= 2 and f" {term} " in padded_q:
            return city

    return None


def search_cities(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search Israeli cities by prefix or substring across Hebrew, English, aliases, or CBS code."""
    raw = (query or "").strip()
    if not raw:
        return []

    if raw.isdigit():
        exact_cbs = lookup_city_by_cbs(raw)
        if exact_cbs:
            return [exact_cbs]

    norm_q = _normalize_city_text(raw)
    if not norm_q:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    seen_cbs: set[str] = set()

    for city in get_all_cities():
        cbs = str(city["cbs_code"])
        if cbs in seen_cbs:
            continue
        terms = [city["name_he"], city["name_en"], *city.get("aliases", [])]
        best_rank: int | None = None
        for term in terms:
            norm_term = _normalize_city_text(str(term))
            if not norm_term:
                continue
            if norm_term == norm_q:
                rank = 0
            elif norm_term.startswith(norm_q):
                rank = 1
            elif norm_q in norm_term:
                rank = 2
            else:
                continue
            if best_rank is None or rank < best_rank:
                best_rank = rank
        if best_rank is not None:
            seen_cbs.add(cbs)
            scored.append((best_rank, city))

    scored.sort(key=lambda item: (item[0], item[1]["name_he"]))
    return [city for _, city in scored[: max(1, limit)]]
