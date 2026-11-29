"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowDown, CheckCircle2, Info, RefreshCw, Sparkles, Undo2 } from "lucide-react";
import {
  api,
  formatNis,
  type ProductSearchResponse,
  type ProductSearchResultItem,
  type ProductSuggestion,
} from "@/lib/api";
import { useLocation } from "@/hooks/useLocation";
import { LocationRadiusBar } from "@/components/LocationRadiusBar";
import { ProductSearchInput } from "@/components/ProductSearchInput";
import { PriceResultCard } from "@/components/PriceResultCard";
import { ProductDetailModal, type ProductModalData } from "@/components/ProductDetailModal";

interface ToastState {
  message: string;
  undoStoreId?: number;
  undoPreviousStatus?: "favorite" | "normal";
}

export default function ProductSearchPage() {
  const {
    location,
    radiusKm,
    setLocation,
    setRadiusKm,
    requestGps,
    gpsLoading,
    gpsError,
  } = useLocation();

  const [queryText, setQueryText] = useState("");
  const [activeCode, setActiveCode] = useState<string | null>(null);
  const [activeQuery, setActiveQuery] = useState<string | null>(null);
  const [includeClub, setIncludeClub] = useState(true);
  const [prioritizeFavs, setPrioritizeFavs] = useState(true);
  const [onePerChain, setOnePerChain] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ProductSearchResponse | null>(null);
  const [selectedItem, setSelectedItem] = useState<ProductSearchResultItem | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  useEffect(() => {
    api
      .getSettings()
      .then((s) => setPrioritizeFavs(Boolean(s.favorite_priority_enabled)))
      .catch(() => {});
  }, []);

  const showToast = useCallback((next: ToastState) => {
    setToast(next);
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const runSearch = useCallback(
    async (opts: { q?: string | null; item_code?: string | null }) => {
      const qVal = opts.q?.trim() || undefined;
      const codeVal = opts.item_code?.trim() || undefined;
      if (!qVal && !codeVal) return;

      setLoading(true);
      setError(null);
      try {
        const res = await api.searchProducts({
          q: codeVal ? undefined : qVal,
          item_code: codeVal,
          lat: location.lat,
          lng: location.lng,
          radius_km: radiusKm,
          include_club: includeClub,
          prioritize_favorites: prioritizeFavs,
        });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "שגיאה בחיפוש המוצר");
      } finally {
        setLoading(false);
      }
    },
    [includeClub, location.lat, location.lng, prioritizeFavs, radiusKm]
  );

  // Re-run active search automatically whenever radius, location, or toggles change
  useEffect(() => {
    if (activeCode || activeQuery) {
      runSearch({ q: activeQuery, item_code: activeCode });
    }
  }, [activeCode, activeQuery, runSearch]);

  const handleSelectSuggestion = (sug: ProductSuggestion) => {
    setQueryText(sug.canonical_name);
    setActiveCode(sug.item_code);
    setActiveQuery(sug.canonical_name);
  };

  const handleSubmitSearch = (q: string) => {
    setActiveCode(null);
    setActiveQuery(q);
  };

  const handleCompareBarcode = (item: ProductSearchResultItem) => {
    setQueryText(item.item_name);
    setActiveCode(item.item_code);
    setActiveQuery(item.item_name);
  };

  const handleAddToList = async (item: ProductSearchResultItem) => {
    try {
      await api.addShoppingListItem({
        label: item.item_name,
        match_type: "barcode",
        item_code: item.item_code,
        category: "אחר",
        quantity: 1,
        is_selected: true,
      });
      showToast({ message: `"${item.item_name}" נוסף לרשימת הקניות הקבועה` });
    } catch {
      showToast({ message: "לא ניתן היה להוסיף לרשימת הקניות" });
    }
  };

  const handleToggleFavorite = async (item: ProductSearchResultItem) => {
    const nextStatus = item.is_favorite ? "normal" : "favorite";
    try {
      await api.setStorePreference(item.store_db_id, nextStatus);
      showToast({
        message:
          nextStatus === "favorite"
            ? `⭐ ${item.chain_name} (${item.store_name}) סומן כמועדף`
            : `${item.store_name} הוסר מהמועדפים`,
      });
      runSearch({ q: activeQuery, item_code: activeCode });
    } catch {
      showToast({ message: "שגיאה בעדכון העדפת הסניף" });
    }
  };

  const handleBlacklist = async (item: ProductSearchResultItem) => {
    const prevStatus: "favorite" | "normal" = item.is_favorite ? "favorite" : "normal";
    // Optimistically remove card immediately
    setData((prev) =>
      prev
        ? {
            ...prev,
            results: prev.results.filter((r) => r.store_db_id !== item.store_db_id),
          }
        : prev
    );
    try {
      await api.setStorePreference(item.store_db_id, "blacklisted");
      showToast({
        message: `🚫 ${item.chain_name} (${item.store_name}) הוסתר ברשימה השחורה`,
        undoStoreId: item.store_db_id,
        undoPreviousStatus: prevStatus,
      });
      runSearch({ q: activeQuery, item_code: activeCode });
    } catch {
      runSearch({ q: activeQuery, item_code: activeCode });
    }
  };

  const handleUndoBlacklist = async () => {
    if (!toast?.undoStoreId) return;
    const sid = toast.undoStoreId;
    const restoreTo = toast.undoPreviousStatus || "normal";
    setToast(null);
    await api.setStorePreference(sid, restoreTo);
    runSearch({ q: activeQuery, item_code: activeCode });
  };

  const { displayedResults, extraBranchesByStoreId, hasMixedBarcodes, displayedCheapestPrice } =
    useMemo(() => {
      const all = data?.results || [];
      const countsByChain = new Map<string, number>();
      for (const r of all) {
        const key = r.chain_id || r.chain_name;
        countsByChain.set(key, (countsByChain.get(key) || 0) + 1);
      }

      const extraMap = new Map<number, number>();
      let list = all;
      if (onePerChain) {
        const closestByChain = new Map<string, ProductSearchResultItem>();
        for (const r of all) {
          const key = r.chain_id || r.chain_name;
          const prev = closestByChain.get(key);
          if (!prev) {
            closestByChain.set(key, r);
            continue;
          }
          const dCurr = r.distance_km;
          const dPrev = prev.distance_km;
          let isCloser = false;
          if (dCurr !== null && dPrev !== null) {
            if (dCurr !== dPrev) {
              isCloser = dCurr < dPrev;
            } else if (r.effective_price !== prev.effective_price) {
              isCloser = r.effective_price < prev.effective_price;
            } else if (r.is_favorite !== prev.is_favorite) {
              isCloser = r.is_favorite;
            }
          } else if (dCurr !== null && dPrev === null) {
            isCloser = true;
          } else if (dCurr === null && dPrev === null) {
            if (r.effective_price !== prev.effective_price) {
              isCloser = r.effective_price < prev.effective_price;
            } else if (r.is_favorite !== prev.is_favorite) {
              isCloser = r.is_favorite;
            }
          }
          if (isCloser) {
            closestByChain.set(key, r);
          }
        }

        const grouped = Array.from(closestByChain.values());
        for (const r of grouped) {
          const key = r.chain_id || r.chain_name;
          extraMap.set(r.store_db_id, (countsByChain.get(key) || 1) - 1);
        }

        if (grouped.length > 0) {
          const minPrice = Math.min(...grouped.map((r) => r.effective_price));
          const tolerance = data?.favorite_item_tolerance_nis ?? 2.5;
          grouped.sort((a, b) => {
            const rankA =
              prioritizeFavs && a.is_favorite && a.effective_price - minPrice <= tolerance
                ? a.effective_price - tolerance
                : a.effective_price;
            const rankB =
              prioritizeFavs && b.is_favorite && b.effective_price - minPrice <= tolerance
                ? b.effective_price - tolerance
                : b.effective_price;
            if (rankA !== rankB) return rankA - rankB;
            if (a.effective_price !== b.effective_price) return a.effective_price - b.effective_price;
            return (a.distance_km ?? 999999) - (b.distance_km ?? 999999);
          });
          list = grouped.map((r) => ({
            ...r,
            is_cheapest: r.effective_price === minPrice,
          }));
        } else {
          list = grouped;
        }
      }

      const distinctCodes = new Set(list.map((r) => r.item_code));
      const minDisplayed =
        list.length > 0 ? Math.min(...list.map((r) => r.effective_price)) : data?.cheapest_price ?? null;
      return {
        displayedResults: list,
        extraBranchesByStoreId: extraMap,
        hasMixedBarcodes: !activeCode && distinctCodes.size > 1,
        displayedCheapestPrice: minDisplayed,
      };
    }, [activeCode, data?.cheapest_price, data?.favorite_item_tolerance_nis, data?.results, onePerChain, prioritizeFavs]);

  const scrollToStore = (storeDbId: number) => {
    const el = document.getElementById(`store-result-${storeDbId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (onePerChain) {
      setOnePerChain(false);
      setTimeout(() => {
        const revealed = document.getElementById(`store-result-${storeDbId}`);
        if (revealed) {
          revealed.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }, 60);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900">
          איפה הכי זול לקנות עכשיו?
        </h1>
        <p className="text-base text-slate-600">
          חפשו מוצר לפי שם או ברקוד והשוו מחירים כולל מבצעים פעילים בסניפים הקרובים אליכם
        </p>
      </div>

      <LocationRadiusBar
        location={location}
        radiusKm={radiusKm}
        onChangeRadius={setRadiusKm}
        onChangeLocation={setLocation}
        onRequestGps={requestGps}
        gpsLoading={gpsLoading}
        gpsError={gpsError}
      />

      {/* Search Box + Quick Filters */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-5 space-y-4">
        <ProductSearchInput
          value={queryText}
          onChange={setQueryText}
          onSelectSuggestion={handleSelectSuggestion}
          onSubmitSearch={handleSubmitSearch}
        />

        <div className="flex flex-wrap items-center gap-3">
          <label className="min-h-[48px] px-3.5 rounded-xl bg-emerald-50/70 border border-emerald-200 flex items-center gap-2.5 cursor-pointer select-none text-base font-medium text-slate-800">
            <input
              type="checkbox"
              checked={onePerChain}
              onChange={(e) => setOnePerChain(e.target.checked)}
              className="w-5 h-5 accent-[#15803D] rounded"
            />
            <span>🏪 הסניף הקרוב מכל רשת</span>
          </label>

          <label className="min-h-[48px] px-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center gap-2.5 cursor-pointer select-none text-base font-medium text-slate-800">
            <input
              type="checkbox"
              checked={includeClub}
              onChange={(e) => setIncludeClub(e.target.checked)}
              className="w-5 h-5 accent-[#15803D] rounded"
            />
            <span>כלול מבצעי מועדון</span>
          </label>

          <label className="min-h-[48px] px-3.5 rounded-xl bg-amber-50/70 border border-amber-200 flex items-center gap-2.5 cursor-pointer select-none text-base font-medium text-slate-800">
            <input
              type="checkbox"
              checked={prioritizeFavs}
              onChange={(e) => setPrioritizeFavs(e.target.checked)}
              className="w-5 h-5 accent-amber-500 rounded"
            />
            <span>⭐ הקפץ סניפים מועדפים (בטווח הסובלנות)</span>
          </label>
        </div>
      </section>

      {/* Favorite Shortcut Banner (when a favorite branch is lower in the list) */}
      {data?.favorite_shortcut && (
        <button
          type="button"
          id="favorite-shortcut-banner"
          onClick={() => scrollToStore(data.favorite_shortcut!.store_db_id)}
          className="w-full min-h-[54px] px-4 py-3 rounded-2xl favorite-glow-card flex items-center justify-between gap-3 text-right hover:brightness-[0.99] transition-all"
        >
          <span className="text-base sm:text-lg font-extrabold text-amber-950">
            ⭐ במועדפים שלך: {data.favorite_shortcut.chain_name} (
            {data.favorite_shortcut.store_name}) –{" "}
            {formatNis(data.favorite_shortcut.effective_price)}
          </span>
          <span className="inline-flex items-center gap-1 text-sm font-bold text-amber-900 shrink-0">
            <span>קפוץ לסניף</span>
            <ArrowDown className="w-4 h-4" />
          </span>
        </button>
      )}

      {/* Results Area */}
      {loading && (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-lg font-semibold text-slate-600">
          מחפש מחירים ומבצעים...
        </div>
      )}

      {error && (
        <div className="bg-red-50 border border-red-200 rounded-2xl p-4 text-red-800 font-semibold">
          {error}
        </div>
      )}

      {!loading && data && displayedResults.length > 0 && (
        <section aria-label="תוצאות השוואת מחירים" className="space-y-3">
          <div className="flex items-center justify-between gap-2 flex-wrap px-1">
            <h2 className="text-lg font-extrabold text-slate-900">
              {onePerChain && data.results.length > displayedResults.length
                ? `מציג ${displayedResults.length} רשתות (הסניף הקרוב בכל רשת מתוך ${data.results.length} סניפים)`
                : `נמצאו ${displayedResults.length} סניפים`}
              {!hasMixedBarcodes && data.matched_product
                ? ` עבור "${data.matched_product.canonical_name}"`
                : ""}
            </h2>
            {displayedCheapestPrice !== null && (
              <span className="text-base font-bold text-[#15803D]">
                המחיר הזול ביותר: {formatNis(displayedCheapestPrice)}
              </span>
            )}
          </div>

          {hasMixedBarcodes && (
            <div className="rounded-xl bg-indigo-50/80 border border-indigo-200 px-3.5 py-2.5 text-xs sm:text-sm text-indigo-950 flex items-start gap-2">
              <Info className="w-4 h-4 text-indigo-700 shrink-0 mt-0.5" />
              <span>
                חיפוש חופשי מציג את המוצר הזול ביותר בכל רשת (לעיתים מותגים או גדלים שונים). להשוואה
                מדויקת של אותו מוצר בדיוק לפי ברקוד, בחרו מוצר מההשלמה האוטומטית או לחצו על{" "}
                <strong>&quot;השווה מוצר זה בדיוק&quot;</strong> בכרטיס המוצר.
              </span>
            </div>
          )}

          <div className="space-y-3">
            {displayedResults.map((item) => (
              <PriceResultCard
                key={`${item.store_db_id}-${item.item_code}`}
                item={item}
                extraBranchesInChain={extraBranchesByStoreId.get(item.store_db_id) || 0}
                showCompareBarcode={hasMixedBarcodes}
                onOpenDetails={setSelectedItem}
                onCompareBarcode={handleCompareBarcode}
                onAddToList={handleAddToList}
                onToggleFavorite={handleToggleFavorite}
                onBlacklist={handleBlacklist}
              />
            ))}
          </div>
        </section>
      )}

      {!loading && data && data.results.length === 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-3">
          <p className="text-lg font-bold text-slate-800">
            לא נמצאו מחירים עבור &quot;{data.query}&quot; ברדיוס שנבחר
          </p>
          <p className="text-base text-slate-600">
            נסו להגדיל את הרדיוס ל-25 ק&quot;מ או &quot;הכל&quot;, או לעדכן את מאגר המחירים.
          </p>
          <div className="flex justify-center gap-3 pt-2 flex-wrap">
            {radiusKm !== null && (
              <button
                type="button"
                onClick={() => setRadiusKm(null)}
                className="min-h-[48px] px-5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-900 font-bold"
              >
                הרחב לכל הארץ
              </button>
            )}
            <Link
              href="/sync"
              className="min-h-[48px] px-5 rounded-xl bg-[#15803D] hover:bg-[#166534] text-white font-bold inline-flex items-center gap-2"
            >
              <RefreshCw className="w-4 h-4" />
              <span>עבור לעדכון מחירים</span>
            </Link>
          </div>
        </div>
      )}

      {/* Initial Friendly Guidance State */}
      {!loading && !data && (
        <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 text-center space-y-4">
          <div className="w-14 h-14 rounded-2xl bg-green-50 text-[#15803D] flex items-center justify-center mx-auto">
            <Sparkles className="w-7 h-7" />
          </div>
          <h2 className="text-xl font-extrabold text-slate-900">
            התחילו להקליד שם של כל מוצר
          </h2>
          <p className="text-base text-slate-600 max-w-xl mx-auto">
            לדוגמה: חלב 3%, קוטג&apos;, שמן זית, במבה או קפה — ותקבלו מיד השוואת מחירים מדויקת כולל מבצעים פעילים בסופרמרקטים הקרובים.
          </p>
          <div className="flex flex-wrap justify-center gap-2 pt-1">
            {["חלב", "קוטג", "שמן זית", "קפה", "ביצים"].map((sample) => (
              <button
                key={sample}
                type="button"
                onClick={() => {
                  setQueryText(sample);
                  setActiveCode(null);
                  setActiveQuery(sample);
                }}
                className="min-h-[48px] px-4 rounded-xl bg-slate-100 hover:bg-green-50 hover:text-[#15803D] text-slate-800 font-bold text-base transition-colors"
              >
                {sample}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Product Detail & High-Res Image Modal */}
      <ProductDetailModal
        data={
          selectedItem
            ? ({
                itemCode: selectedItem.item_code,
                productName: selectedItem.item_name,
                cachedImageUrl: selectedItem.image_url,
                storeDbId: selectedItem.store_db_id,
                chainName: selectedItem.chain_name,
                storeName: selectedItem.store_name,
                address: selectedItem.address,
                city: selectedItem.city,
                distanceKm: selectedItem.distance_km,
                lat: selectedItem.lat,
                lng: selectedItem.lng,
                regularPrice: selectedItem.regular_price,
                effectivePrice: selectedItem.effective_price,
                unitPrice: selectedItem.unit_price,
                updatedAt: selectedItem.updated_at,
                appliedPromo: selectedItem.applied_promo,
                availablePromos: selectedItem.available_promos,
                isFavorite: selectedItem.is_favorite,
                isCheapest: selectedItem.is_cheapest,
              } satisfies ProductModalData)
            : null
        }
        userLocation={location}
        radiusKm={radiusKm}
        includeClub={includeClub}
        onClose={() => setSelectedItem(null)}
        onAddToList={selectedItem ? () => handleAddToList(selectedItem) : undefined}
        onCompareBarcode={
          selectedItem && hasMixedBarcodes
            ? () => handleCompareBarcode(selectedItem)
            : undefined
        }
      />

      {/* Undo / Feedback Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-20 md:bottom-6 left-4 right-4 sm:left-auto sm:right-6 z-50 max-w-md bg-slate-900 text-white rounded-2xl shadow-2xl px-4 py-3.5 flex items-center justify-between gap-3"
        >
          <div className="flex items-center gap-2 text-sm sm:text-base font-semibold">
            <CheckCircle2 className="w-5 h-5 text-green-400 shrink-0" />
            <span>{toast.message}</span>
          </div>
          {toast.undoStoreId && (
            <button
              type="button"
              id="toast-undo-blacklist"
              onClick={handleUndoBlacklist}
              className="min-h-[44px] px-3.5 rounded-xl bg-amber-400 hover:bg-amber-300 text-slate-950 font-extrabold text-sm flex items-center gap-1 shrink-0"
            >
              <Undo2 className="w-4 h-4" />
              <span>בטל</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
