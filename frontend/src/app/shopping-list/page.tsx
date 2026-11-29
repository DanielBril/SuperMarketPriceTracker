"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type ShoppingListItem } from "@/lib/api";
import { useLocation } from "@/hooks/useLocation";
import { ShoppingListEditor } from "@/components/ShoppingListEditor";
import { OptimizationPlanView } from "@/components/OptimizationPlanView";

export default function ShoppingListPage() {
  const { location, radiusKm, setRadiusKm } = useLocation();
  const [items, setItems] = useState<ShoppingListItem[]>([]);
  const [loading, setLoading] = useState(true);

  const loadList = useCallback(() => {
    setLoading(true);
    api
      .getShoppingList()
      .then((res) => setItems(res.items))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadList();
  }, [loadList]);

  const selectedCount = items.filter((i) => i.is_selected).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900">
          רשימת קניות חכמה ופיצול סניפים
        </h1>
        <p className="text-base text-slate-600">
          סמנו בלחיצה מה קונים הפעם, בחרו מקסימום סניפים לסיבוב וגלו בדיוק איפה לקנות כל מוצר
        </p>
      </div>

      {/* Desktop 2-Column Layout, Mobile Clean Stacked Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-6">
          <ShoppingListEditor items={items} loading={loading} onRefresh={loadList} />
        </div>
        <div className="lg:col-span-6">
          <OptimizationPlanView
            selectedCount={selectedCount}
            location={location}
            radiusKm={radiusKm}
            onChangeRadius={setRadiusKm}
          />
        </div>
      </div>
    </div>
  );
}
