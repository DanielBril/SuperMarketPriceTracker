"use client";

import { useEffect, useState } from "react";
import { Check, Minus, Plus, Trash2 } from "lucide-react";
import { api, type ProductSuggestion, type ShoppingListItem } from "@/lib/api";
import { ProductImage } from "@/components/ProductImage";

export const SHOPPING_CATEGORIES = [
  "חלב וביצים",
  "ירקות ופירות",
  "בשר ודגים",
  "לחם ומאפים",
  "מזווה",
  "משקאות",
  "ניקיון ופארם",
  "אחר",
] as const;

interface Props {
  items: ShoppingListItem[];
  loading: boolean;
  onRefresh: () => void;
}

export function ShoppingListEditor({ items, loading, onRefresh }: Props) {
  const [newLabel, setNewLabel] = useState("");
  const [newCategory, setNewCategory] = useState<string>("אחר");
  const [suggestions, setSuggestions] = useState<ProductSuggestion[]>([]);
  const [showOnlySelected, setShowOnlySelected] = useState(false);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    const trimmed = newLabel.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      return;
    }
    const timer = setTimeout(() => {
      api
        .suggestProducts(trimmed, 6)
        .then((r) => setSuggestions(r.suggestions))
        .catch(() => setSuggestions([]));
    }, 200);
    return () => clearTimeout(timer);
  }, [newLabel]);

  const handleAddFreeText = async (e: React.FormEvent) => {
    e.preventDefault();
    const label = newLabel.trim();
    if (!label) return;
    setAdding(true);
    try {
      await api.addShoppingListItem({
        label,
        match_type: "query",
        search_query: label,
        category: newCategory,
        quantity: 1,
        is_selected: true,
      });
      setNewLabel("");
      setSuggestions([]);
      onRefresh();
    } finally {
      setAdding(false);
    }
  };

  const handleAddBarcode = async (sug: ProductSuggestion) => {
    setAdding(true);
    try {
      await api.addShoppingListItem({
        label: sug.canonical_name,
        match_type: "barcode",
        item_code: sug.item_code,
        category: newCategory,
        quantity: 1,
        is_selected: true,
      });
      setNewLabel("");
      setSuggestions([]);
      onRefresh();
    } finally {
      setAdding(false);
    }
  };

  const handleToggleItem = async (item: ShoppingListItem) => {
    await api.updateShoppingListItem(item.id, { is_selected: !item.is_selected });
    onRefresh();
  };

  const handleQuantity = async (item: ShoppingListItem, delta: number) => {
    const nextQty = Math.max(1, Math.round((item.quantity + delta) * 10) / 10);
    await api.updateShoppingListItem(item.id, { quantity: nextQty });
    onRefresh();
  };

  const handleDelete = async (id: number) => {
    await api.deleteShoppingListItem(id);
    onRefresh();
  };

  const handleBulkToggle = async (selectAll: boolean) => {
    await api.bulkToggleShoppingList(selectAll);
    onRefresh();
  };

  const visibleItems = showOnlySelected ? items.filter((i) => i.is_selected) : items;

  // Group by category preserving canonical order
  const grouped = new Map<string, ShoppingListItem[]>();
  for (const cat of SHOPPING_CATEGORIES) {
    const catItems = visibleItems.filter((i) => i.category === cat);
    if (catItems.length > 0) grouped.set(cat, catItems);
  }
  const otherCats = visibleItems.filter(
    (i) => !SHOPPING_CATEGORIES.includes(i.category as (typeof SHOPPING_CATEGORIES)[number])
  );
  if (otherCats.length > 0) {
    grouped.set("נוספים", otherCats);
  }

  return (
    <section
      aria-label="ניהול רשימת הקניות הקבועה"
      className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-5 space-y-4"
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h2 className="text-xl font-extrabold text-slate-900">
          רשימת הקניות הקבועה ({items.length})
        </h2>
        <span className="text-sm font-bold text-[#15803D] bg-green-50 px-3 py-1 rounded-full">
          מסומנים לקנייה היום: {items.filter((i) => i.is_selected).length}
        </span>
      </div>

      {/* Quick Add Form */}
      <form onSubmit={handleAddFreeText} className="space-y-2.5 relative">
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            id="shopping-list-add-input"
            type="text"
            value={newLabel}
            onChange={(e) => setNewLabel(e.target.value)}
            placeholder="הוסיפו מוצר (למשל: מלפפונים, חלב 3%...)"
            className="flex-1 min-h-[50px] px-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
          />
          <select
            aria-label="קטגוריה"
            value={newCategory}
            onChange={(e) => setNewCategory(e.target.value)}
            className="min-h-[50px] px-3 rounded-xl border-2 border-slate-300 bg-white text-base font-medium"
          >
            {SHOPPING_CATEGORIES.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
          <button
            id="shopping-list-add-btn"
            type="submit"
            disabled={adding || !newLabel.trim()}
            className="min-h-[50px] px-5 rounded-xl bg-[#15803D] hover:bg-[#166534] disabled:opacity-50 text-white font-bold text-base inline-flex items-center justify-center gap-1.5 shrink-0"
          >
            <Plus className="w-5 h-5" />
            <span>הוסף</span>
          </button>
        </div>

        {/* Barcode Autocomplete Dropdown */}
        {suggestions.length > 0 && (
          <ul className="absolute z-30 w-full bg-white rounded-xl border border-slate-200 shadow-xl divide-y divide-slate-100 max-h-60 overflow-y-auto">
            {suggestions.map((sug) => (
              <li key={sug.item_code}>
                <button
                  type="button"
                  onClick={() => handleAddBarcode(sug)}
                  className="w-full min-h-[56px] px-3 py-2 text-right hover:bg-green-50 flex items-center justify-between gap-2"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <ProductImage
                      itemCode={sug.item_code}
                      alt={sug.canonical_name}
                      cachedImageUrl={sug.image_url}
                      size="sm"
                    />
                    <span className="font-bold text-slate-900 text-sm sm:text-base truncate">
                      {sug.canonical_name}
                    </span>
                  </div>
                  <span className="text-xs font-bold text-[#15803D] shrink-0">
                    + מוצר מדויק
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>

      {/* Bulk Action Bar */}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => handleBulkToggle(true)}
          className="min-h-[48px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-sm font-bold"
        >
          סמן הכל
        </button>
        <button
          type="button"
          onClick={() => handleBulkToggle(false)}
          className="min-h-[48px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-sm font-bold"
        >
          נקה בחירה
        </button>
        <button
          type="button"
          aria-pressed={showOnlySelected}
          onClick={() => setShowOnlySelected((v) => !v)}
          className={`min-h-[48px] px-3.5 rounded-xl text-sm font-bold transition-colors ${
            showOnlySelected
              ? "bg-green-100 text-[#15803D] border border-green-300"
              : "bg-slate-100 text-slate-800 hover:bg-slate-200"
          }`}
        >
          הצג רק מסומנים
        </button>
      </div>

      {/* Items List */}
      {loading && items.length === 0 ? (
        <div className="py-8 text-center text-slate-500 font-semibold">טוען רשימה...</div>
      ) : visibleItems.length === 0 ? (
        <div className="py-8 text-center text-slate-500 text-base">
          {items.length === 0
            ? "הרשימה הקבועה עדיין ריקה — הוסיפו את המוצרים שאתם קונים בכל שבוע!"
            : "אין פריטים מסומנים כרגע."}
        </div>
      ) : (
        <div className="space-y-4">
          {Array.from(grouped.entries()).map(([category, catItems]) => (
            <div key={category} className="space-y-2">
              <h3 className="text-sm font-extrabold text-slate-500 px-1">{category}</h3>
              <ul className="space-y-2">
                {catItems.map((item) => (
                  <li
                    key={item.id}
                    data-list-item-id={item.id}
                    className={`rounded-xl border p-2.5 sm:p-3 flex items-center justify-between gap-2 transition-all ${
                      item.is_selected
                        ? "bg-white border-green-200 shadow-sm"
                        : "bg-slate-50/80 border-slate-200 opacity-60"
                    }`}
                  >
                    {/* Large 48px+ 1-Tap Selection Toggle */}
                    <button
                      type="button"
                      onClick={() => handleToggleItem(item)}
                      aria-pressed={item.is_selected}
                      className="flex items-center gap-3 min-h-[48px] flex-1 text-right min-w-0"
                    >
                      <span
                        className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 border-2 transition-colors ${
                          item.is_selected
                            ? "bg-[#15803D] border-[#15803D] text-white"
                            : "bg-white border-slate-300"
                        }`}
                      >
                        {item.is_selected && <Check className="w-4 h-4 stroke-[3]" />}
                      </span>
                      {item.item_code && (
                        <ProductImage
                          itemCode={item.item_code}
                          alt={item.label}
                          size="sm"
                        />
                      )}
                      <div className="min-w-0">
                        <div className="text-base font-bold text-slate-900 truncate">
                          {item.label}
                        </div>
                        <div className="text-xs text-slate-500">
                          {item.match_type === "barcode" ? "מוצר מדויק" : "חיפוש כללי לזול ביותר"}
                        </div>
                      </div>
                    </button>

                    {/* Quantity [-] N [+] + Delete */}
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        aria-label="הפחת כמות"
                        onClick={() => handleQuantity(item, -1)}
                        className="w-11 h-11 rounded-xl bg-slate-100 hover:bg-slate-200 flex items-center justify-center text-slate-800"
                      >
                        <Minus className="w-4 h-4" />
                      </button>
                      <span className="w-8 text-center font-extrabold text-base text-slate-900">
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        aria-label="הגדל כמות"
                        onClick={() => handleQuantity(item, 1)}
                        className="w-11 h-11 rounded-xl bg-slate-100 hover:bg-slate-200 flex items-center justify-center text-slate-800"
                      >
                        <Plus className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        aria-label="מחק פריט"
                        onClick={() => handleDelete(item.id)}
                        className="w-11 h-11 rounded-xl hover:bg-red-50 text-slate-400 hover:text-red-600 flex items-center justify-center mr-1"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
