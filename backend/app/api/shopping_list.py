"""Persistent shopping list CRUD, bulk toggle, and K-branch basket optimizer API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from pydantic import BaseModel, Field, model_validator

from app.db.connection import get_db
from app.services.optimizer import optimize_shopping_list

router = APIRouter(prefix="/api/shopping-list", tags=["shopping-list"])


def _serialize_item(row: dict[str, Any]) -> dict[str, Any]:
    created = row.get("created_at")
    return {
        "id": int(row["id"]),
        "label": str(row["label"]),
        "match_type": str(row["match_type"]),
        "item_code": row["item_code"],
        "search_query": row["search_query"],
        "category": str(row["category"]),
        "quantity": float(row["quantity"]),
        "is_selected": bool(row["is_selected"]),
        "sort_order": int(row["sort_order"]),
        "created_at": created.isoformat() if isinstance(created, datetime) else None,
    }


class ShoppingListItemCreate(BaseModel):
    label: str = Field(..., min_length=1, max_length=250)
    match_type: Literal["barcode", "query"] = "query"
    item_code: str | None = Field(default=None, max_length=100)
    search_query: str | None = Field(default=None, max_length=250)
    category: str = Field(default="אחר", min_length=1, max_length=80)
    quantity: float = Field(default=1.0, gt=0.0, le=999.0, allow_inf_nan=False)
    is_selected: bool = True
    sort_order: int = 0

    @model_validator(mode="after")
    def validate_match_fields(self) -> ShoppingListItemCreate:
        self.label = self.label.strip()
        if not self.label:
            raise ValueError("label cannot be blank")
        if self.match_type == "barcode":
            if not (self.item_code and self.item_code.strip()):
                raise ValueError("item_code is required when match_type is 'barcode'")
            self.item_code = self.item_code.strip()
        else:
            self.search_query = (self.search_query or self.label).strip()
        return self


class ShoppingListItemUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=250)
    match_type: Literal["barcode", "query"] | None = None
    item_code: str | None = Field(default=None, max_length=100)
    search_query: str | None = Field(default=None, max_length=250)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    quantity: float | None = Field(default=None, gt=0.0, le=999.0, allow_inf_nan=False)
    is_selected: bool | None = None
    sort_order: int | None = None

    @model_validator(mode="after")
    def reject_explicit_null_non_nullables(self) -> ShoppingListItemUpdate:
        for fname in ("label", "match_type", "category", "quantity", "is_selected", "sort_order"):
            if fname in self.model_fields_set and getattr(self, fname) is None:
                raise ValueError(f"Field '{fname}' cannot be null")
        if self.label is not None:
            self.label = self.label.strip()
            if not self.label:
                raise ValueError("label cannot be blank")
        return self


class BulkToggleRequest(BaseModel):
    is_selected: bool
    item_ids: list[int] | None = None


class OptimizeRequest(BaseModel):
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    radius_km: float | None = Field(default=None, gt=0.0, le=500.0, allow_inf_nan=False)
    max_stores: int | None = Field(default=2, ge=1, le=20)
    include_club: bool = True


@router.get("")
def api_get_shopping_list(conn: Connection[Any] = Depends(get_db)) -> dict[str, Any]:
    """Return all persistent shopping list items ordered by category/sort_order/id."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id, label, match_type, item_code, search_query,
                category, quantity, is_selected, sort_order, created_at
            FROM public.shopping_list_items
            ORDER BY sort_order ASC, category ASC, id ASC
            """
        )
        rows = cur.fetchall()
    items = [_serialize_item(r) for r in rows]
    selected_count = sum(1 for it in items if it["is_selected"])
    return {
        "items": items,
        "selected_count": selected_count,
        "total_count": len(items),
    }


@router.post("/items", status_code=status.HTTP_201_CREATED)
def api_create_shopping_list_item(
    payload: ShoppingListItemCreate,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Add a new item to the persistent shopping list."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.shopping_list_items (
                label, match_type, item_code, search_query,
                category, quantity, is_selected, sort_order
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING
                id, label, match_type, item_code, search_query,
                category, quantity, is_selected, sort_order, created_at
            """,
            (
                payload.label,
                payload.match_type,
                payload.item_code,
                payload.search_query,
                payload.category,
                payload.quantity,
                payload.is_selected,
                payload.sort_order,
            ),
        )
        row = cur.fetchone()
    conn.commit()
    return _serialize_item(row)


@router.patch("/items/{item_id}")
def api_update_shopping_list_item(
    item_id: int,
    payload: ShoppingListItemUpdate,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Partially update an existing shopping list item."""
    fields_set = payload.model_fields_set
    allowed = ("label", "match_type", "item_code", "search_query", "category", "quantity", "is_selected", "sort_order")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, label, match_type, item_code, search_query,
                   category, quantity, is_selected, sort_order, created_at
            FROM public.shopping_list_items
            WHERE id = %s
            """,
            (item_id,),
        )
        existing = cur.fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Shopping list item {item_id} not found")

        updates = {f: getattr(payload, f) for f in allowed if f in fields_set}
        if not updates:
            return _serialize_item(existing)

        set_sql = ", ".join(f"{col} = %s" for col in updates)
        params = [*updates.values(), item_id]
        cur.execute(
            f"""
            UPDATE public.shopping_list_items
            SET {set_sql}
            WHERE id = %s
            RETURNING
                id, label, match_type, item_code, search_query,
                category, quantity, is_selected, sort_order, created_at
            """,
            params,
        )
        updated = cur.fetchone()
    conn.commit()
    return _serialize_item(updated)


@router.post("/bulk-toggle")
def api_bulk_toggle_shopping_list(
    payload: BulkToggleRequest,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Select or deselect all items (or a specified subset of item_ids)."""
    with conn.cursor() as cur:
        if payload.item_ids is not None:
            cur.execute(
                """
                UPDATE public.shopping_list_items
                SET is_selected = %s
                WHERE id = ANY(%s::bigint[])
                """,
                (payload.is_selected, payload.item_ids),
            )
        else:
            cur.execute(
                "UPDATE public.shopping_list_items SET is_selected = %s",
                (payload.is_selected,),
            )
        updated_count = int(cur.rowcount or 0)
    conn.commit()
    return {"updated_count": updated_count, "is_selected": payload.is_selected}


@router.delete("/items/{item_id}")
def api_delete_shopping_list_item(
    item_id: int,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Delete an item from the persistent shopping list."""
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM public.shopping_list_items WHERE id = %s RETURNING id",
            (item_id,),
        )
        row = cur.fetchone()
    conn.commit()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Shopping list item {item_id} not found")
    return {"deleted": True, "id": int(row["id"])}


@router.post("/optimize")
def api_optimize_shopping_list(
    payload: OptimizeRequest | None = None,
    conn: Connection[Any] = Depends(get_db),
) -> dict[str, Any]:
    """Run the K-branch multi-store shopping basket optimizer on selected items."""
    req = payload or OptimizeRequest()
    try:
        return optimize_shopping_list(
            conn,
            lat=req.lat,
            lng=req.lng,
            radius_km=req.radius_km,
            max_stores=req.max_stores,
            include_club=req.include_club,
        )
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
