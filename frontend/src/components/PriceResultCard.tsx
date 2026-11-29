"use client";

import { Ban, Barcode, MapPin, Navigation, Plus, Star, Tag, ZoomIn } from "lucide-react";
import {
  formatNis,
  formatRelativeDate,
  googleMapsUrl,
  wazeUrl,
  type ProductSearchResultItem,
} from "@/lib/api";
import { ProductImage } from "@/components/ProductImage";

interface Props {
  item: ProductSearchResultItem;
  extraBranchesInChain?: number;
  showCompareBarcode?: boolean;
  onOpenDetails?: (item: ProductSearchResultItem) => void;
  onCompareBarcode?: (item: ProductSearchResultItem) => void;
  onAddToList: (item: ProductSearchResultItem) => void;
  onToggleFavorite: (item: ProductSearchResultItem) => void;
  onBlacklist: (item: ProductSearchResultItem) => void;
}

export function PriceResultCard({
  item,
  extraBranchesInChain = 0,
  showCompareBarcode = false,
  onOpenDetails,
  onCompareBarcode,
  onAddToList,
  onToggleFavorite,
  onBlacklist,
}: Props) {
  const hasPromoDiscount =
    item.applied_promo !== null && item.effective_price < item.regular_price;

  return (
    <article
      id={`store-result-${item.store_db_id}`}
      data-store-id={item.store_db_id}
      data-is-favorite={item.is_favorite ? "true" : "false"}
      className={`rounded-2xl p-4 sm:p-5 transition-all ${
        item.is_favorite
          ? "favorite-glow-card"
          : "bg-white border border-slate-200 shadow-sm hover:border-slate-300"
      }`}
    >
      {/* Top Badges Row */}
      <div className="flex items-center justify-between gap-2 flex-wrap mb-3">
        <div className="flex items-center gap-2 flex-wrap">
          {item.is_cheapest && (
            <span className="inline-flex items-center px-3 py-1 rounded-full bg-[#15803D] text-white text-sm font-extrabold shadow-sm">
              הכי זול!
            </span>
          )}
          {item.is_favorite && (
            <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-amber-400 text-slate-950 text-sm font-extrabold shadow-sm">
              ⭐ סניף מועדף
            </span>
          )}
          <span className="inline-flex items-center px-3 py-1 rounded-full bg-slate-100 text-slate-800 text-sm font-bold">
            {item.chain_name}
          </span>
          {extraBranchesInChain > 0 && (
            <span className="inline-flex items-center px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-[#15803D] text-xs font-bold">
              הקרוב מבין {extraBranchesInChain + 1} סניפים ברשת
            </span>
          )}
        </div>

        {item.distance_km !== null && (
          <span className="inline-flex items-center gap-1 text-sm font-bold text-slate-600">
            <MapPin className="w-4 h-4 text-[#15803D]" aria-hidden="true" />
            {item.distance_km.toFixed(1)} ק&quot;מ ממך
          </span>
        )}
      </div>

      {/* Favorite Priority Transparent Explanation */}
      {item.favorite_promoted && item.favorite_diff_nis !== null && item.favorite_diff_nis > 0 && (
        <div className="mb-3 px-3 py-2 rounded-xl bg-amber-100/80 border border-amber-300 text-amber-950 text-sm font-semibold">
          ⭐ סניף מועדף · יקר ב-{formatNis(item.favorite_diff_nis)} בלבד מהזול ביותר
        </div>
      )}

      {/* Main Content (clickable to open high-res image & discount modal) */}
      <button
        type="button"
        onClick={() => onOpenDetails?.(item)}
        className="w-full text-right group rounded-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-[#15803D] cursor-pointer"
        aria-label={`פתח תמונה מוגדלת ופרטי מבצע עבור ${item.item_name}`}
      >
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div className="flex items-start gap-3.5 min-w-0">
            <div className="relative shrink-0">
              <ProductImage
                itemCode={item.item_code}
                alt={item.item_name}
                cachedImageUrl={item.image_url}
                size="md"
              />
              <span
                aria-hidden="true"
                className="absolute -bottom-1.5 -left-1.5 w-6 h-6 rounded-full bg-white border border-slate-300 shadow-sm flex items-center justify-center text-slate-600 group-hover:bg-[#15803D] group-hover:text-white group-hover:border-[#15803D] transition-colors"
              >
                <ZoomIn className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className="space-y-1 min-w-0">
              <h3 className="text-xl font-extrabold text-slate-900 leading-snug group-hover:text-[#15803D] transition-colors">
                {item.store_name}
              </h3>
              <p className="text-base text-slate-700 font-medium">{item.item_name}</p>
              {(item.address || item.city) && (
                <p className="text-sm text-slate-500">
                  {[item.address, item.city].filter(Boolean).join(", ")}
                </p>
              )}
              <p className="text-xs text-slate-400">
                עודכן: {formatRelativeDate(item.updated_at)} · ברקוד: {item.item_code} · לחץ לתמונה, מבצעים וכל הסניפים
              </p>
            </div>
          </div>

          {/* Price Block */}
          <div className="flex sm:flex-col items-baseline sm:items-end justify-between sm:justify-center gap-1 shrink-0 bg-slate-50 sm:bg-transparent p-3 sm:p-0 rounded-xl">
            <div className="flex items-baseline gap-2">
              {hasPromoDiscount && (
                <span className="text-base text-slate-400 line-through font-semibold">
                  {formatNis(item.regular_price)}
                </span>
              )}
              <span
                className={`text-3xl font-extrabold tracking-tight ${
                  item.is_cheapest ? "text-[#15803D]" : "text-slate-900"
                }`}
              >
                {formatNis(item.effective_price)}
              </span>
            </div>
            {item.unit_price !== null && (
              <span className="text-xs text-slate-500">
                מחיר ליחידת מידה: {formatNis(item.unit_price)}
              </span>
            )}
          </div>
        </div>
      </button>

      {/* Active Promos / Tips */}
      {(item.applied_promo || item.available_promos.length > 0) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {item.applied_promo && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-100 border border-amber-300 text-amber-900 text-sm font-bold">
              <Tag className="w-4 h-4 shrink-0 text-[#D97706]" aria-hidden="true" />
              <span>
                {item.applied_promo.description}
                {item.applied_promo.club_only ? " (מבצע מועדון)" : ""}
              </span>
            </span>
          )}
          {item.available_promos
            .filter((p) => p.tip && p.promotion_id !== item.applied_promo?.promotion_id)
            .slice(0, 2)
            .map((p) => (
              <span
                key={p.promotion_id}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-orange-50 border border-orange-200 text-orange-900 text-sm font-semibold"
              >
                <Tag className="w-4 h-4 shrink-0 text-[#D97706]" aria-hidden="true" />
                <span>{p.tip}</span>
              </span>
            ))}
        </div>
      )}

      {/* Action Buttons Row (all >= 48px tap targets) */}
      <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
        {showCompareBarcode && onCompareBarcode && (
          <button
            type="button"
            onClick={() => onCompareBarcode(item)}
            className="min-h-[48px] px-4 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 text-sm sm:text-base font-bold flex items-center gap-1.5 transition-colors"
          >
            <Barcode className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>השווה מוצר זה בדיוק</span>
          </button>
        )}

        <button
          type="button"
          onClick={() => onAddToList(item)}
          className="min-h-[48px] px-4 rounded-xl bg-green-50 hover:bg-green-100 text-[#15803D] border border-green-200 text-sm sm:text-base font-bold flex items-center gap-1.5 transition-colors"
        >
          <Plus className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>הוסף לרשימה הקבועה</span>
        </button>

        <button
          type="button"
          onClick={() => onToggleFavorite(item)}
          aria-pressed={item.is_favorite}
          className={`min-h-[48px] px-4 rounded-xl text-sm sm:text-base font-bold flex items-center gap-1.5 transition-colors border ${
            item.is_favorite
              ? "bg-amber-400 hover:bg-amber-500 text-slate-950 border-amber-500"
              : "bg-slate-100 hover:bg-amber-50 text-slate-800 border-slate-200"
          }`}
        >
          <Star
            className={`w-4 h-4 shrink-0 ${item.is_favorite ? "fill-slate-950" : ""}`}
            aria-hidden="true"
          />
          <span>{item.is_favorite ? "⭐ מועדף" : "סמן כמועדף"}</span>
        </button>

        <button
          type="button"
          onClick={() => onBlacklist(item)}
          className="min-h-[48px] px-4 rounded-xl bg-slate-100 hover:bg-red-50 hover:text-red-700 hover:border-red-200 text-slate-700 border border-slate-200 text-sm sm:text-base font-semibold flex items-center gap-1.5 transition-colors"
        >
          <Ban className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>הסתר סניף</span>
        </button>

        {item.lat !== null && item.lng !== null && (
          <div className="flex items-center gap-1.5 mr-auto">
            <a
              href={wazeUrl(item.lat, item.lng)}
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[48px] px-3.5 rounded-xl bg-sky-50 hover:bg-sky-100 text-sky-800 border border-sky-200 text-sm font-bold flex items-center gap-1.5 transition-colors"
            >
              <Navigation className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>Waze</span>
            </a>
            <a
              href={googleMapsUrl(item.lat, item.lng)}
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[48px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200 text-sm font-bold flex items-center gap-1.5 transition-colors"
            >
              <span>Maps</span>
            </a>
          </div>
        )}
      </div>
    </article>
  );
}
