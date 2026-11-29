"use client";

import { useEffect } from "react";
import {
  Barcode,
  Calendar,
  MapPin,
  Navigation,
  Plus,
  Sparkles,
  Tag,
  X,
} from "lucide-react";
import {
  formatNis,
  formatRelativeDate,
  googleMapsUrl,
  wazeUrl,
  type PromoSummary,
} from "@/lib/api";
import { ProductImage } from "@/components/ProductImage";

export interface ProductModalData {
  itemCode: string;
  productName: string;
  cachedImageUrl?: string | null;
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
  onClose: () => void;
  onAddToList?: () => void;
  onCompareBarcode?: () => void;
}

export function ProductDetailModal({
  data,
  onClose,
  onAddToList,
  onCompareBarcode,
}: Props) {
  useEffect(() => {
    if (!data) return;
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
  }, [data, onClose]);

  if (!data) return null;

  const computedSavings =
    data.savingsNis !== undefined && data.savingsNis !== null
      ? data.savingsNis
      : Math.max(0, Number((data.regularPrice - data.effectivePrice).toFixed(2)));
  const hasDiscount = computedSavings > 0.009 && data.effectivePrice < data.regularPrice;
  const computedDiscountPct =
    data.discountPct !== undefined && data.discountPct !== null
      ? Math.round(data.discountPct)
      : hasDiscount && data.regularPrice > 0
        ? Math.round((computedSavings / data.regularPrice) * 100)
        : 0;

  const extraPromos = (data.availablePromos || []).filter(
    (p) => !data.appliedPromo?.promotion_id || p.promotion_id !== data.appliedPromo.promotion_id
  );
  const hasAnyPromo = Boolean(data.appliedPromo) || extraPromos.length > 0;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`פרטי מוצר: ${data.productName}`}
      className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-[2px] flex items-end sm:items-center justify-center p-0 sm:p-4"
      onClick={onClose}
    >
      <div
        className="w-full sm:max-w-lg max-h-[92vh] overflow-y-auto bg-white rounded-t-3xl sm:rounded-3xl shadow-2xl border border-slate-200 p-5 sm:p-6 space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Header + Close Button */}
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-1.5 flex-wrap">
              {data.isCheapest && (
                <span className="px-2.5 py-0.5 rounded-full bg-[#15803D] text-white text-xs font-extrabold">
                  הכי זול!
                </span>
              )}
              {data.isFavorite && (
                <span className="px-2.5 py-0.5 rounded-full bg-amber-400 text-slate-950 text-xs font-extrabold">
                  ⭐ סניף מועדף
                </span>
              )}
              {data.chainName && (
                <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-800 text-xs font-bold">
                  {data.chainName}
                </span>
              )}
            </div>
            <h2 className="text-xl sm:text-2xl font-extrabold text-slate-900 leading-snug">
              {data.productName}
            </h2>
            <p className="text-xs text-slate-500">ברקוד: {data.itemCode}</p>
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
            itemCode={data.itemCode}
            alt={data.productName}
            cachedImageUrl={data.cachedImageUrl}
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
                {formatNis(data.effectivePrice)}
              </span>
              {hasDiscount && (
                <span className="text-lg text-slate-400 line-through font-bold">
                  {formatNis(data.regularPrice)}
                </span>
              )}
            </div>
            {data.unitPrice !== null && data.unitPrice !== undefined && (
              <div className="text-xs text-slate-600 mt-0.5">
                מחיר ליחידת מידה: {formatNis(data.unitPrice)}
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
              {data.appliedPromo && (
                <div className="rounded-2xl bg-amber-50 border-2 border-amber-300 p-3.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="inline-flex items-center gap-1 text-xs font-extrabold text-amber-900 bg-amber-200/80 px-2.5 py-0.5 rounded-full">
                      <Sparkles className="w-3.5 h-3.5" />
                      מבצע מופעל
                    </span>
                    {data.appliedPromo.club_only && (
                      <span className="px-2.5 py-0.5 rounded-full bg-slate-900 text-white text-xs font-bold">
                        מבצע מועדון לקוחות
                      </span>
                    )}
                  </div>
                  <p className="text-base font-extrabold text-amber-950">
                    {data.appliedPromo.description || "מבצע פעיל"}
                  </p>
                  <div className="flex flex-wrap gap-3 text-xs font-semibold text-amber-900">
                    {data.appliedPromo.min_qty && data.appliedPromo.min_qty > 1 && (
                      <span>כמות מינימלית: {data.appliedPromo.min_qty} יח&apos;</span>
                    )}
                    {data.appliedPromo.max_qty && (
                      <span>עד {data.appliedPromo.max_qty} יח&apos;</span>
                    )}
                    {data.appliedPromo.end_date && (
                      <span className="inline-flex items-center gap-1">
                        <Calendar className="w-3.5 h-3.5" />
                        בתוקף עד: {formatRelativeDate(data.appliedPromo.end_date)}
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
        {(data.storeName || data.address || data.city) && (
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 space-y-1">
            <div className="font-extrabold text-slate-900 text-base">
              {data.chainName ? `${data.chainName} — ` : ""}
              {data.storeName}
            </div>
            {(data.address || data.city) && (
              <div className="text-sm text-slate-600 flex items-center gap-1.5">
                <MapPin className="w-4 h-4 text-[#15803D] shrink-0" />
                <span>{[data.address, data.city].filter(Boolean).join(", ")}</span>
                {data.distanceKm !== null && data.distanceKm !== undefined && (
                  <span className="font-bold text-slate-700">
                    · {data.distanceKm.toFixed(1)} ק&quot;מ
                  </span>
                )}
              </div>
            )}
            {data.updatedAt && (
              <div className="text-xs text-slate-400">
                עודכן: {formatRelativeDate(data.updatedAt)}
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

          {data.lat !== null && data.lat !== undefined && data.lng !== null && data.lng !== undefined && (
            <>
              <a
                href={wazeUrl(data.lat, data.lng)}
                target="_blank"
                rel="noopener noreferrer"
                className="min-h-[50px] px-3.5 rounded-xl bg-sky-50 hover:bg-sky-100 text-sky-800 border border-sky-200 text-sm font-bold inline-flex items-center gap-1.5"
              >
                <Navigation className="w-4 h-4" />
                <span>Waze</span>
              </a>
              <a
                href={googleMapsUrl(data.lat, data.lng)}
                target="_blank"
                rel="noopener noreferrer"
                className="min-h-[50px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200 text-sm font-bold inline-flex items-center"
              >
                <span>Maps</span>
              </a>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
