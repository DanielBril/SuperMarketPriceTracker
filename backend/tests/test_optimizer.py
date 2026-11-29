"""Unit tests for the K-branch shopping basket optimizer (K=1,2,3 exact, K>=4 Greedy+1-Swap, Unlimited, Favorites)."""

from __future__ import annotations

from decimal import Decimal

from app.services.optimizer import (
    BasketItemSpec,
    CandidateStore,
    ItemStoreOffer,
    solve_basket_optimization,
)


def _offer(code: str, price: str) -> ItemStoreOffer:
    d = Decimal(price)
    return ItemStoreOffer(
        matched_item_code=code,
        matched_name=f"Item {code}",
        regular_total=d,
        effective_total=d,
        effective_unit_price=d,
        applied_promo=None,
        available_promos=[],
    )


def _store(sid: int, name: str, *, fav: bool = False, dist: float = 1.0) -> CandidateStore:
    return CandidateStore(
        store_db_id=sid,
        chain_name="Chain",
        store_name=name,
        city="תל אביב-יפו",
        address="הרצל 1",
        lat=32.08,
        lng=34.78,
        distance_km=dist,
        is_favorite=fav,
    )


def test_optimizer_k1_vs_k2_savings_and_missing_items() -> None:
    stores = {
        1: _store(1, "Store A"),
        2: _store(2, "Store B"),
    }
    items = [
        BasketItemSpec(1, "חלב", "barcode", "1001", None, Decimal(1)),
        BasketItemSpec(2, "שמן זית", "barcode", "1002", None, Decimal(1)),
        BasketItemSpec(3, "מוצר נדיר", "query", None, "נדיר", Decimal(1)),
    ]
    # Store 1: item1=5, item2=40 (total 45); Store 2: item1=15, item2=20 (total 35)
    # Split K=2: item1@Store1 (5) + item2@Store2 (20) = 25 -> saves 10 NIS vs best single store (35)!
    matrix = {
        1: {1: _offer("1001", "5.00"), 2: _offer("1002", "40.00")},
        2: {1: _offer("1001", "15.00"), 2: _offer("1002", "20.00")},
    }

    res_k1 = solve_basket_optimization(stores, items, matrix, max_stores=1, favorite_priority_enabled=False)
    assert res_k1["stores_used"] == 1
    assert res_k1["total_cost"] == 35.0
    assert res_k1["items_found"] == 2
    assert len(res_k1["missing_items"]) == 1
    assert res_k1["missing_items"][0]["list_item_id"] == 3

    res_k2 = solve_basket_optimization(stores, items, matrix, max_stores=2, favorite_priority_enabled=False)
    assert res_k2["stores_used"] == 2
    assert res_k2["total_cost"] == 25.0
    assert res_k2["single_best_store_total"] == 35.0
    assert res_k2["savings_nis"] == 10.0
    assert res_k2["savings_pct"] == 28.6
    assert len(res_k2["missing_items"]) == 1


def test_optimizer_k3_picks_2_stores_when_3rd_is_redundant() -> None:
    stores = {1: _store(1, "S1"), 2: _store(2, "S2"), 3: _store(3, "S3")}
    items = [
        BasketItemSpec(1, "A", "barcode", "1", None, Decimal(1)),
        BasketItemSpec(2, "B", "barcode", "2", None, Decimal(1)),
    ]
    matrix = {
        1: {1: _offer("1", "10.00"), 2: _offer("2", "30.00")},
        2: {1: _offer("1", "30.00"), 2: _offer("2", "10.00")},
        3: {1: _offer("1", "10.00"), 2: _offer("2", "25.00")},
    }
    res = solve_basket_optimization(stores, items, matrix, max_stores=3, favorite_priority_enabled=False)
    assert res["stores_used"] == 2
    assert res["total_cost"] == 20.0


def test_optimizer_favorite_tolerance_and_transparent_diff_note() -> None:
    stores = {
        1: _store(1, "Cheapest", fav=False),
        2: _store(2, "My Favorite", fav=True),
    }
    items = [
        BasketItemSpec(1, "חלב", "barcode", "1", None, Decimal(1)),
        BasketItemSpec(2, "גבינה", "barcode", "2", None, Decimal(1)),
    ]
    # Cheapest total = 50.00; Favorite total = 56.00 (diff = 6.00 <= 10.00 basket tolerance)
    matrix = {
        1: {1: _offer("1", "20.00"), 2: _offer("2", "30.00")},
        2: {1: _offer("1", "23.00"), 2: _offer("2", "33.00")},
    }

    res_fav = solve_basket_optimization(
        stores,
        items,
        matrix,
        max_stores=1,
        favorite_priority_enabled=True,
        favorite_basket_tolerance_nis=Decimal("10.00"),
    )
    assert res_fav["stores_used"] == 1
    assert res_fav["plan_by_store"][0]["store_db_id"] == 2
    # Displayed price is ALWAYS the real 56.00, NEVER discounted by tolerance!
    assert res_fav["total_cost"] == 56.0
    assert res_fav["favorite_priority_applied"] is True
    assert res_fav["plan_by_store"][0]["favorite_diff_nis"] == 6.0
    assert "6.00" in (res_fav["plan_by_store"][0]["favorite_diff_note"] or "")

    # When tolerance is lower (e.g. 3.00 < 6.00 diff), cheapest store wins
    res_tight = solve_basket_optimization(
        stores,
        items,
        matrix,
        max_stores=1,
        favorite_priority_enabled=True,
        favorite_basket_tolerance_nis=Decimal("3.00"),
    )
    assert res_tight["plan_by_store"][0]["store_db_id"] == 1
    assert res_tight["total_cost"] == 50.0


def test_optimizer_k4_greedy_plus_1swap_and_unlimited() -> None:
    # 5 stores, 5 items: each store specializes in one item for 5 NIS (others 25 NIS)
    stores = {i: _store(i, f"Store {i}") for i in range(1, 6)}
    items = [BasketItemSpec(i, f"Item {i}", "barcode", str(i), None, Decimal(1)) for i in range(1, 6)]
    matrix = {
        s: {i: _offer(str(i), "5.00" if s == i else "25.00") for i in range(1, 6)}
        for s in range(1, 6)
    }

    # K=4 should pick 4 specialized stores: 4*5 + 1*25 = 45.00
    res_k4 = solve_basket_optimization(stores, items, matrix, max_stores=4, favorite_priority_enabled=False)
    assert res_k4["stores_used"] == 4
    assert res_k4["total_cost"] == 45.0

    # Unlimited (K=None) picks all 5 specialized stores: 5*5 = 25.00
    res_unlim = solve_basket_optimization(stores, items, matrix, max_stores=None, favorite_priority_enabled=False)
    assert res_unlim["stores_used"] == 5
    assert res_unlim["total_cost"] == 25.0
