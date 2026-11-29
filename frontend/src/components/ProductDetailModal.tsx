"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Barcode,
  Calendar,
  Loader2,
  MapPin,
  Navigation,
  Plus,
  Search,
  Sparkles,
  Store,
  Tag,
  X,
} from "lucide-react";
import {
  api,
  formatNis,
  formatRelativeDate,
  googleMapsUrl,
  wazeUrl,
  type ProductSearchResultItem,
  type PromoSummary,
} from "@/lib/api";
import { ProductImage } from "@/components/ProductImage";

export interface ProductModalData {
  itemCode: string;
  productName: string;
  cachedImageUrl?: string | null;
  storeDbId?: number | null;
  chainName?: string | null;
  storeName?: string | null;
  address?: string | null;
  city?: string | null;
  distanceKm?: number | null;
  lat?: number | null;
  lng?: number | null;
  regularPrice: number;
  effectivePrice: number;
  unitPrice?: number | null;
  discountPct?: number | null;
  savingsNis?: number | null;
  updatedAt?: string | null;
  appliedPromo?: {
    promotion_id?: string;
    description: string;
    min_qty?: number | null;
    max_qty?: number | null;
    club_only?: boolean;
    end_date?: string | null;
  } | null;
  availablePromos?: PromoSummary[];
  isFavorite?: boolean;
  isCheapest?: boolean;
}

interface Props {
  data: ProductModalData | null;
  userLocation?: { lat: number | null; lng: number | null } | null;
  radiusKm?: number | null;
  includeClub?: boolean;
  onClose: () => void;
  onAddToList?: () => void;
  onCompareBarcode?: () => void;
}

const storesCache = new Map<string, ProductSearchResultItem[]>();

function searchItemToModalData(
  item: ProductSearchResultItem,
  fallbackImageUrl?: string | null
): ProductModalData {
  return {
    itemCode: item.item_code,
    productName: item.item_name,
    cachedImageUrl: item.image_url ?? fallbackImageUrl ?? null,
    storeDbId: item.store_db_id,
    chainName: item.chain_name,
    storeName: item.store_name,
    address: item.address,
    city: item.city,
    distanceKm: item.distance_km,
    lat: item.lat,
    lng: item.lng,
    regularPrice: item.regular_price,
    effectivePrice: item.effective_price,
    unitPrice: item.unit_price,
    updatedAt: item.updated_at,
    appliedPromo: item.applied_promo,
    availablePromos: item.available_promos,
    isFavorite: item.is_favorite,
    isCheapest: item.is_cheapest,
  };
}

export function ProductDetailModal({
  data,
  userLocation = null,
  radiusKm = null,
  includeClub = true,
  onClose,
  onAddToList,
  onCompareBarcode,
}: Props) {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const [selectedStoreOverride, setSelectedStoreOverride] = useState<ProductModalData | null>(null);
  const [allStores, setAllStores] = useState<ProductSearchResultItem[]>([]);
  const [storesLoading, setStoresLoading] = useState(false);
  const [storesError, setStoresError] = useState<string | null>(null);
  const [storeSort, setStoreSort] = useState<"distance" | "price">(
    userLocation?.lat != null && userLocation?.lng != null ? "distance" : "price"
  );
  const [onlyWithinRadius, setOnlyWithinRadius] = useState(false);
  const [storeFilter, setStoreFilter] = useState("");
  const [visibleStoreCount, setVisibleStoreCount] = useState(20);

  const activeData = selectedStoreOverride || data;
  const itemCodeKey = data?.itemCode ?? null;
  const storeDbIdKey = data?.storeDbId ?? null;
  const userLat = userLocation?.lat ?? null;
  const userLng = userLocation?.lng ?? null;

  useEffect(() => {
    setSelectedStoreOverride(null);
    setStoreFilter("");
    setOnlyWithinRadius(false);
    setVisibleStoreCount(20);
    setStoreSort(userLat !== null && userLng !== null ? "distance" : "price");
  }, [itemCodeKey, storeDbIdKey, userLat, userLng]);

  useEffect(() => {
    if (!itemCodeKey) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [itemCodeKey, onClose]);

  useEffect(() => {
    if (!itemCodeKey) {
      setAllStores([]);
      setStoresLoading(false);
      setStoresError(null);
      return;
    }

    const latKey = userLat !== null ? userLat.toFixed(4) : "none";
    const lngKey = userLng !== null ? userLng.toFixed(4) : "none";
    const cacheKey = `${itemCodeKey}|${latKey}|${lngKey}|${includeClub ? "1" : "0"}`;
    const cached = storesCache.get(cacheKey);
    if (cached) {
      setAllStores(cached);
      setStoresLoading(false);
      setStoresError(null);
      return;
    }

    let cancelled = false;
    setStoresLoading(true);
    setStoresError(null);
    setAllStores([]);

    api
      .searchProducts({
        item_code: itemCodeKey,
        lat: userLat ?? undefined,
        lng: userLng ?? undefined,
        radius_km: null,
        include_club: includeClub,
        prioritize_favorites: false,
      })
      .then((res) => {
        if (cancelled) return;
        storesCache.set(cacheKey, res.results);
        setAllStores(res.results);
      })
      .catch(() => {
        if (cancelled) return;
        setStoresError("לא ניתן לטעון כרגע את רשימת כל הסניפים");
      })
      .finally(() => {
        if (!cancelled) setStoresLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [itemCodeKey, includeClub, userLat, userLng]);

  const { filteredStores, withinRadiusCount, cheapestAcrossAllStores, hasAnyDistance } =
    useMemo(() => {
      const q = storeFilter.trim().toLowerCase();
      let minPrice = Infinity;
      let anyDist = false;
      let inRadius = 0;

      for (const s of allStores) {
        if (s.effective_price < minPrice) minPrice = s.effective_price;
        if (s.distance_km !== null) {
          anyDist = true;
          if (radiusKm !== null && s.distance_km <= radiusKm) {
            inRadius += 1;
          }
        }
      }

      const list = allStores.filter((s) => {
        if (onlyWithinRadius && radiusKm !== null) {
          if (s.distance_km === null || s.distance_km > radiusKm) return false;
        }
        if (q) {
          const hay = `${s.chain_name} ${s.store_name} ${s.city || ""} ${s.address || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      list.sort((a, b) => {
        if (storeSort === "distance") {
          const da = a.distance_km ?? 999999;
          const db = b.distance_km ?? 999999;
          if (da !== db) return da - db;
          if (a.effective_price !== b.effective_price) return a.effective_price - b.effective_price;
          return a.store_db_id - b.store_db_id;
        }
        if (a.effective_price !== b.effective_price) return a.effective_price - b.effective_price;
        const da = a.distance_km ?? 999999;
        const db = b.distance_km ?? 999999;
        if (da !== db) return da - db;
        return a.store_db_id - b.store_db_id;
      });

      return {
        filteredStores: list,
        withinRadiusCount: inRadius,
        cheapestAcrossAllStores: Number.isFinite(minPrice) ? minPrice : null,
        hasAnyDistance: anyDist,
      };
    }, [allStores, onlyWithinRadius, radiusKm, storeFilter, storeSort]);

  if (!activeData) return null;

  const computedSavings =
    activeData.savingsNis !== undefined && activeData.savingsNis !== null
      ? activeData.savingsNis
      : Math.max(0, Number((activeData.regularPrice - activeData.effectivePrice).toFixed(2)));
  const hasDiscount = computedSavings > 0.009 && activeData.effectivePrice < activeData.regularPrice;
  const computedDiscountPct =
    activeData.discountPct !== undefined && activeData.discountPct !== null
      ? Math.round(activeData.discountPct)
      : hasDiscount && activeData.regularPrice > 0
        ? Math.round((computedSavings / activeData.regularPrice) * 100)
        : 0;

  const extraPromos = (activeData.availablePromos || []).filter(
    (p) => !activeData.appliedPromo?.promotion_id || p.promotion_id !== activeData.appliedPromo.promotion_id
  );
  const hasAnyPromo = Boolean(activeData.appliedPromo) || extraPromos.length > 0;
  const visibleStores = filteredStores.slice(0, visibleStoreCount);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`פרטי מוצר: ${activeData.productName}`}
      className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-[2px] flex items-end sm:items-center justify-center p-0 sm:p-4"
      onClick={onClose}
    >
      <div
        ref={scrollContainerRef}
        className="w-full sm:max-w-xl max-h-[92vh] overflow-y-auto bg-white rounded-t-3xl sm:rounded-3xl shadow-2xl border border-slate-200 p-5 sm:p-6 space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Header + Close Button */}
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-1.5 flex-wrap">
              {activeData.isCheapest && (
                <span className="px-2.5 py-0.5 rounded-full bg-[#15803D] text-white text-xs font-extrabold">
                  הכי זול!
                </span>
              )}
              {activeData.isFavorite && (
                <span className="px-2.5 py-0.5 rounded-full bg-amber-400 text-slate-950 text-xs font-extrabold">
                  ⭐ סניף מועדף
                </span>
              )}
              {activeData.chainName && (
                <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-800 text-xs font-bold">
                  {activeData.chainName}
                </span>
              )}
            </div>
            <h2 className="text-xl sm:text-2xl font-extrabold text-slate-900 leading-snug">
              {activeData.productName}
            </h2>
            <p className="text-xs text-slate-500">ברקוד: {activeData.itemCode}</p>
          </div>

          <button
            type="button"
            aria-label="סגור חלון"
            onClick={onClose}
            className="w-12 h-12 rounded-2xl bg-slate-100 hover:bg-slate-200 text-slate-700 flex items-center justify-center shrink-0 transition-colors"
          >
            <X className="w-6 h-6" />
          </button>
        </div>

        {/* Large High-Resolution Product Image Showcase */}
        <div className="flex justify-center bg-slate-50 rounded-2xl border border-slate-200 p-4">
          <ProductImage
            itemCode={activeData.itemCode}
            alt={activeData.productName}
            cachedImageUrl={activeData.cachedImageUrl}
            size="xl"
            highRes
          />
        </div>

        {/* Price & Savings Summary Box */}
        <div className="rounded-2xl bg-emerald-50/70 border border-emerald-200 p-4 flex items-center justify-between gap-3 flex-wrap">
          <div>
            <div className="text-xs font-bold text-emerald-900 mb-0.5">
              {hasDiscount ? "מחיר אחרי מבצע" : "מחיר בסניף"}
            </div>
            <div className="flex items-baseline gap-2.5">
              <span className="text-3xl sm:text-4xl font-extrabold text-[#15803D]">
                {formatNis(activeData.effectivePrice)}
              </span>
              {hasDiscount && (
                <span className="text-lg text-slate-400 line-through font-bold">
                  {formatNis(activeData.regularPrice)}
                </span>
              )}
            </div>
            {activeData.unitPrice !== null && activeData.unitPrice !== undefined && (
              <div className="text-xs text-slate-600 mt-0.5">
                מחיר ליחידת מידה: {formatNis(activeData.unitPrice)}
              </div>
            )}
          </div>

          {hasDiscount && (
            <div className="px-3.5 py-2 rounded-xl bg-[#D97706] text-white text-center shadow-sm">
              {computedDiscountPct > 0 && (
                <div className="text-xl font-extrabold leading-tight">
                  -{computedDiscountPct}%
                </div>
              )}
              <div className="text-xs font-bold">חוסכים {formatNis(computedSavings)}</div>
            </div>
          )}
        </div>

        {/* Discounts & Promotions Details */}
        <div className="space-y-2.5">
          <h3 className="text-sm font-extrabold text-slate-700 flex items-center gap-1.5">
            <Tag className="w-4 h-4 text-[#D97706]" />
            <span>מבצעים והנחות בסניף</span>
          </h3>

          {hasAnyPromo ? (
            <div className="space-y-2">
              {activeData.appliedPromo && (
                <div className="rounded-2xl bg-amber-50 border-2 border-amber-300 p-3.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="inline-flex items-center gap-1 text-xs font-extrabold text-amber-900 bg-amber-200/80 px-2.5 py-0.5 rounded-full">
                      <Sparkles className="w-3.5 h-3.5" />
                      מבצע מופעל
                    </span>
                    {activeData.appliedPromo.club_only && (
                      <span className="px-2.5 py-0.5 rounded-full bg-slate-900 text-white text-xs font-bold">
                        מבצע מועדון לקוחות
                      </span>
                    )}
                  </div>
                  <p className="text-base font-extrabold text-amber-950">
                    {activeData.appliedPromo.description || "מבצע פעיל"}
                  </p>
                  <div className="flex flex-wrap gap-3 text-xs font-semibold text-amber-900">
                    {activeData.appliedPromo.min_qty && activeData.appliedPromo.min_qty > 1 && (
                      <span>כמות מינימלית: {activeData.appliedPromo.min_qty} יח&apos;</span>
                    )}
                    {activeData.appliedPromo.max_qty && (
                      <span>עד {activeData.appliedPromo.max_qty} יח&apos;</span>
                    )}
                    {activeData.appliedPromo.end_date && (
                      <span className="inline-flex items-center gap-1">
                        <Calendar className="w-3.5 h-3.5" />
                        בתוקף עד: {formatRelativeDate(activeData.appliedPromo.end_date)}
                      </span>
                    )}
                  </div>
                </div>
              )}

              {extraPromos.map((promo) => (
                <div
                  key={promo.promotion_id}
                  className="rounded-xl bg-orange-50/80 border border-orange-200 p-3 space-y-1"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="font-bold text-orange-950 text-sm sm:text-base">
                      {promo.tip || promo.description}
                    </span>
                    {promo.club_only && (
                      <span className="px-2 py-0.5 rounded-full bg-slate-800 text-white text-[11px] font-bold">
                        מועדון
                      </span>
                    )}
                  </div>
                  {promo.tip && promo.description && promo.tip !== promo.description && (
                    <p className="text-xs text-orange-900">{promo.description}</p>
                  )}
                  {promo.end_date && (
                    <p className="text-xs text-orange-800 inline-flex items-center gap-1">
                      <Calendar className="w-3 h-3" />
                      בתוקף עד: {formatRelativeDate(promo.end_date)}
                    </p>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3 text-sm text-slate-600 font-medium">
              אין מבצע פעיל כרגע למוצר זה בסניף — זהו המחיר הרגיל.
            </div>
          )}
        </div>

        {/* Store Location Info */}
        {(activeData.storeName || activeData.address || activeData.city) && (
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 space-y-1">
            <div className="font-extrabold text-slate-900 text-base">
              {activeData.chainName ? `${activeData.chainName} — ` : ""}
              {activeData.storeName}
            </div>
            {(activeData.address || activeData.city) && (
              <div className="text-sm text-slate-600 flex items-center gap-1.5">
                <MapPin className="w-4 h-4 text-[#15803D] shrink-0" />
                <span>{[activeData.address, activeData.city].filter(Boolean).join(", ")}</span>
                {activeData.distanceKm !== null && activeData.distanceKm !== undefined && (
                  <span className="font-bold text-slate-700">
                    · {activeData.distanceKm.toFixed(1)} ק&quot;מ
                  </span>
                )}
              </div>
            )}
            {activeData.updatedAt && (
              <div className="text-xs text-slate-400">
                עודכן: {formatRelativeDate(activeData.updatedAt)}
              </div>
            )}
          </div>
        )}

        {/* Footer Action Buttons */}
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {onAddToList && (
            <button
              type="button"
              onClick={() => {
                onAddToList();
                onClose();
              }}
              className="flex-1 min-h-[50px] px-4 rounded-xl bg-[#15803D] hover:bg-[#166534] text-white font-extrabold text-base inline-flex items-center justify-center gap-1.5 transition-colors"
            >
              <Plus className="w-5 h-5" />
              <span>הוסף לרשימת הקניות</span>
            </button>
          )}

          {onCompareBarcode && (
            <button
              type="button"
              onClick={() => {
                onCompareBarcode();
                onClose();
              }}
              className="min-h-[50px] px-4 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 font-bold text-sm sm:text-base inline-flex items-center justify-center gap-1.5 transition-colors"
            >
              <Barcode className="w-4 h-4" />
              <span>השווה מוצר זה</span>
            </button>
          )}

          {activeData.lat !== null &&
            activeData.lat !== undefined &&
            activeData.lng !== null &&
            activeData.lng !== undefined && (
              <>
                <a
                  href={wazeUrl(activeData.lat, activeData.lng)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="min-h-[50px] px-3.5 rounded-xl bg-sky-50 hover:bg-sky-100 text-sky-800 border border-sky-200 text-sm font-bold inline-flex items-center gap-1.5"
                >
                  <Navigation className="w-4 h-4" />
                  <span>Waze</span>
                </a>
                <a
                  href={googleMapsUrl(activeData.lat, activeData.lng)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="min-h-[50px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200 text-sm font-bold inline-flex items-center"
                >
                  <span>Maps</span>
                </a>
              </>
            )}
        </div>

        {/* All Stores Carrying This Exact Item */}
        <div className="pt-3 border-t border-slate-200 space-y-3">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h3 className="text-sm sm:text-base font-extrabold text-slate-800 flex items-center gap-1.5">
              <Store className="w-4 h-4 text-[#15803D]" />
              <span>
                כל הסניפים שבהם המוצר קיים
                {!storesLoading && allStores.length > 0 ? ` (${filteredStores.length})` : ""}
              </span>
            </h3>

            {!storesLoading && allStores.length > 1 && (
              <div className="flex items-center gap-1.5">
                {hasAnyDistance && (
                  <button
                    type="button"
                    onClick={() => setStoreSort("distance")}
                    className={`px-2.5 py-1.5 rounded-lg text-xs font-bold transition-colors ${
                      storeSort === "distance"
                        ? "bg-[#15803D] text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    לפי מרחק
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setStoreSort("price")}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-bold transition-colors ${
                    storeSort === "price"
                      ? "bg-[#15803D] text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  לפי מחיר
                </button>
              </div>
            )}
          </div>

          {/* Radius Scope Pill + Quick Search Filter */}
          {!storesLoading && allStores.length > 0 && (
            <div className="flex flex-col sm:flex-row gap-2">
              {radiusKm !== null && hasAnyDistance && (
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      setOnlyWithinRadius(false);
                      setVisibleStoreCount(20);
                    }}
                    className={`min-h-[40px] px-3 rounded-xl text-xs font-bold transition-colors ${
                      !onlyWithinRadius
                        ? "bg-slate-900 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    כל הארץ ({allStores.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setOnlyWithinRadius(true);
                      setVisibleStoreCount(20);
                    }}
                    className={`min-h-[40px] px-3 rounded-xl text-xs font-bold transition-colors ${
                      onlyWithinRadius
                        ? "bg-slate-900 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    עד {radiusKm} ק&quot;מ ({withinRadiusCount})
                  </button>
                </div>
              )}

              {allStores.length > 6 && (
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={storeFilter}
                    onChange={(e) => {
                      setStoreFilter(e.target.value);
                      setVisibleStoreCount(20);
                    }}
                    placeholder="סנן לפי רשת, סניף או עיר..."
                    className="w-full min-h-[40px] pr-9 pl-3 rounded-xl border border-slate-300 focus:border-[#15803D] focus:outline-none text-sm"
                  />
                </div>
              )}
            </div>
          )}

          {storesLoading ? (
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 flex items-center justify-center gap-2 text-sm font-semibold text-slate-600">
              <Loader2 className="w-4 h-4 animate-spin text-[#15803D]" />
              <span>טוען את כל הסניפים שבהם המוצר קיים...</span>
            </div>
          ) : storesError ? (
            <div className="rounded-xl bg-red-50 border border-red-200 p-3 text-sm font-semibold text-red-700">
              {storesError}
            </div>
          ) : filteredStores.length === 0 ? (
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 text-sm text-slate-600 font-medium text-center">
              {storeFilter || onlyWithinRadius
                ? "לא נמצאו סניפים תואמים לסינון הנוכחי."
                : "לא נמצאו סניפים נוספים עבור מוצר זה."}
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-xs text-slate-500">
                לחצו על סניף מהרשימה כדי להציג את המחיר והמבצעים שלו למעלה
              </p>
              <ul className="space-y-1.5 max-h-72 overflow-y-auto pl-1">
                {visibleStores.map((st) => {
                  const isSelectedStore =
                    activeData.storeDbId !== null &&
                    activeData.storeDbId !== undefined &&
                    st.store_db_id === activeData.storeDbId;
                  const isStoreCheapest =
                    cheapestAcrossAllStores !== null &&
                    st.effective_price === cheapestAcrossAllStores;
                  const hasStorePromo =
                    Boolean(st.applied_promo) || st.available_promos.length > 0;
                  const hasStoreDiscount = st.effective_price < st.regular_price;

                  return (
                    <li key={st.store_db_id}>
                      <div
                        className={`rounded-xl border p-2.5 flex items-center justify-between gap-2 transition-colors ${
                          isSelectedStore
                            ? "bg-emerald-50/80 border-[#15803D] ring-1 ring-[#15803D]"
                            : "bg-slate-50/70 hover:bg-slate-100/80 border-slate-200"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedStoreOverride(
                              searchItemToModalData(st, activeData.cachedImageUrl)
                            );
                            scrollContainerRef.current?.scrollTo({
                              top: 0,
                              behavior: "smooth",
                            });
                          }}
                          className="flex-1 min-w-0 text-right flex items-center justify-between gap-2 cursor-pointer"
                        >
                          <div className="min-w-0 space-y-0.5">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-extrabold text-slate-900 text-sm truncate">
                                {st.chain_name} — {st.store_name}
                              </span>
                              {isSelectedStore && (
                                <span className="px-1.5 py-0.5 rounded bg-[#15803D] text-white text-[10px] font-extrabold">
                                  מוצג כעת
                                </span>
                              )}
                              {isStoreCheapest && (
                                <span className="px-1.5 py-0.5 rounded bg-emerald-100 text-[#15803D] text-[10px] font-extrabold">
                                  הכי זול
                                </span>
                              )}
                              {st.is_favorite && (
                                <span className="text-xs" aria-label="סניף מועדף">
                                  ⭐
                                </span>
                              )}
                              {hasStorePromo && (
                                <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[10px] font-bold">
                                  <Tag className="w-2.5 h-2.5 text-[#D97706]" />
                                  מבצע
                                </span>
                              )}
                            </div>
                            <div className="text-xs text-slate-500 truncate">
                              {[st.address, st.city].filter(Boolean).join(", ")}
                              {st.distance_km !== null && (
                                <span className="font-bold text-slate-700">
                                  {st.address || st.city ? " · " : ""}
                                  {st.distance_km.toFixed(1)} ק&quot;מ
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="shrink-0 text-left">
                            <div
                              className={`text-base font-extrabold ${
                                isStoreCheapest ? "text-[#15803D]" : "text-slate-900"
                              }`}
                            >
                              {formatNis(st.effective_price)}
                            </div>
                            {hasStoreDiscount && (
                              <div className="text-[11px] text-slate-400 line-through font-semibold">
                                {formatNis(st.regular_price)}
                              </div>
                            )}
                          </div>
                        </button>

                        {st.lat !== null && st.lng !== null && (
                          <a
                            href={wazeUrl(st.lat, st.lng)}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`נווט עם Waze אל ${st.chain_name} ${st.store_name}`}
                            className="w-9 h-9 rounded-lg bg-sky-50 hover:bg-sky-100 text-sky-700 border border-sky-200 flex items-center justify-center shrink-0"
                          >
                            <Navigation className="w-4 h-4" />
                          </a>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>

              {filteredStores.length > visibleStoreCount && (
                <div className="flex items-center justify-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setVisibleStoreCount((c) => c + 30)}
                    className="min-h-[42px] px-4 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs sm:text-sm font-bold transition-colors"
                  >
                    הצג עוד ({filteredStores.length - visibleStoreCount} נוספים)
                  </button>
                  <button
                    type="button"
                    onClick={() => setVisibleStoreCount(filteredStores.length)}
                    className="min-h-[42px] px-4 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-[#15803D] text-xs sm:text-sm font-bold transition-colors"
                  >
                    הצג הכל ({filteredStores.length})
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
