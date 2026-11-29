"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Calculator,
  Check,
  Copy,
  MapPin,
  Navigation,
  Share2,
  Tag,
} from "lucide-react";
import {
  api,
  formatNis,
  googleMapsUrl,
  wazeUrl,
  type OptimizeResponse,
} from "@/lib/api";
import { buildWhatsAppUrl, formatWhatsAppShoppingPlan } from "@/lib/whatsapp";
import type { RadiusOption, UserLocation } from "@/hooks/useLocation";
import { ProductImage } from "@/components/ProductImage";
import { ProductDetailModal, type ProductModalData } from "@/components/ProductDetailModal";

const MAX_STORES_OPTIONS: Array<{ value: number | null; label: string }> = [
  { value: 1, label: "1 סניף" },
  { value: 2, label: "2 סניפים" },
  { value: 3, label: "3 סניפים" },
  { value: 4, label: "4 סניפים" },
  { value: null, label: "ללא הגבלה" },
];

interface Props {
  selectedCount: number;
  location: UserLocation;
  radiusKm: RadiusOption;
  onChangeRadius: (r: RadiusOption) => void;
}

export function OptimizationPlanView({
  selectedCount,
  location,
  radiusKm,
  onChangeRadius,
}: Props) {
  const [maxStores, setMaxStores] = useState<number | null>(2);
  const [includeClub, setIncludeClub] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<OptimizeResponse | null>(null);
  const [checkedInStore, setCheckedInStore] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);
  const [modalData, setModalData] = useState<ProductModalData | null>(null);

  const handleOptimize = async () => {
    if (selectedCount === 0) {
      setError("סמנו לפחות מוצר אחד ברשימת הקניות לפני החישוב.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await api.optimizeShoppingList({
        lat: location.lat,
        lng: location.lng,
        radius_km: radiusKm,
        max_stores: maxStores,
        include_club: includeClub,
      });
      setPlan(res);
      setCheckedInStore({});
    } catch (err) {
      setError(err instanceof Error ? err.message : "שגיאה בחישוב מסלול הקניות");
    } finally {
      setLoading(false);
    }
  };

  const toggleChecklistItem = (key: string) => {
    setCheckedInStore((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleCopyWhatsApp = async () => {
    if (!plan) return;
    const text = formatWhatsAppShoppingPlan(plan);
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 3000);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <section aria-label="מחשבון פיצול סניפים ותכנית קניות" className="space-y-4">
      {/* Optimizer Controls Card */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-5 space-y-4">
        <h2 className="text-xl font-extrabold text-slate-900">
          תכנון סיבוב הקניות החכם
        </h2>

        {/* Radius Selector */}
        <div className="space-y-1.5">
          <div className="text-sm font-bold text-slate-700">רדיוס מקסימלי ({location.label}):</div>
          <div className="grid grid-cols-4 gap-1.5">
            {(
              [
                { value: 5, label: '5 ק"מ' },
                { value: 15, label: '15 ק"מ' },
                { value: 25, label: '25 ק"מ' },
                { value: null, label: "הכל" },
              ] as Array<{ value: RadiusOption; label: string }>
            ).map((opt) => (
              <button
                key={opt.label}
                type="button"
                onClick={() => onChangeRadius(opt.value)}
                className={`min-h-[48px] px-2 rounded-xl text-sm font-bold transition-colors ${
                  radiusKm === opt.value
                    ? "bg-[#15803D] text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {/* Max Stores Selector */}
        <div className="space-y-1.5">
          <div className="text-sm font-bold text-slate-700">מספר סניפים מקסימלי לסיבוב:</div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {MAX_STORES_OPTIONS.map((opt) => (
              <button
                key={opt.label}
                type="button"
                aria-pressed={maxStores === opt.value}
                onClick={() => setMaxStores(opt.value)}
                className={`min-h-[48px] px-3 rounded-xl text-sm sm:text-base font-bold transition-colors ${
                  maxStores === opt.value
                    ? "bg-[#15803D] text-white shadow-sm"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <label className="min-h-[48px] px-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center gap-2.5 cursor-pointer text-base font-medium">
          <input
            type="checkbox"
            checked={includeClub}
            onChange={(e) => setIncludeClub(e.target.checked)}
            className="w-5 h-5 accent-[#15803D]"
          />
          <span>שקלל מבצעי מועדון לקוחות</span>
        </label>

        <button
          id="btn-optimize-basket"
          type="button"
          onClick={handleOptimize}
          disabled={loading || selectedCount === 0}
          className="w-full min-h-[56px] px-5 rounded-2xl bg-[#15803D] hover:bg-[#166534] disabled:opacity-50 text-white text-lg font-extrabold shadow-md flex items-center justify-center gap-2 transition-colors"
        >
          <Calculator className="w-6 h-6 shrink-0" />
          <span>
            {loading
              ? "מחשב את המסלול המשתלם ביותר..."
              : `חשב איפה הכי משתלם לקנות (${selectedCount} מוצרים)`}
          </span>
        </button>

        {error && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm font-bold">
            {error}
          </div>
        )}
      </div>

      {/* Optimization Results */}
      {plan && (
        <div className="space-y-4">
          {/* Summary Savings Banner */}
          <div
            id="optimization-summary-banner"
            className="rounded-2xl bg-[#15803D] text-white p-5 shadow-md space-y-3"
          >
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-green-100">
                  סה&quot;כ לתשלום ב-{plan.stores_used} סניפים ({plan.items_found} מתוך{" "}
                  {plan.items_requested} מוצרים)
                </div>
                <div className="text-3xl sm:text-4xl font-extrabold">
                  {formatNis(plan.total_cost)}
                </div>
              </div>

              {plan.savings_nis > 0 && (
                <div className="px-4 py-2.5 rounded-xl bg-white/15 border border-white/25">
                  <div className="text-sm text-green-100 font-semibold">חיסכון מול סניף אחד</div>
                  <div className="text-xl font-extrabold text-amber-300">
                    {formatNis(plan.savings_nis)} ({plan.savings_pct}%)
                  </div>
                </div>
              )}
            </div>

            {/* WhatsApp Share & Copy Buttons */}
            <div className="flex flex-wrap gap-2 pt-1">
              <a
                href={buildWhatsAppUrl(formatWhatsAppShoppingPlan(plan))}
                target="_blank"
                rel="noopener noreferrer"
                className="min-h-[48px] px-4 rounded-xl bg-white text-[#15803D] hover:bg-green-50 font-extrabold text-sm sm:text-base inline-flex items-center gap-2 transition-colors"
              >
                <Share2 className="w-4 h-4" />
                <span>שלח רשימה בוואטסאפ</span>
              </a>
              <button
                type="button"
                id="btn-copy-whatsapp"
                onClick={handleCopyWhatsApp}
                className="min-h-[48px] px-4 rounded-xl bg-green-800/70 hover:bg-green-800 text-white font-bold text-sm sm:text-base inline-flex items-center gap-2 transition-colors"
              >
                {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
                <span>{copied ? "הועתק לוואטסאפ!" : "העתק טקסט לוואטסאפ"}</span>
              </button>
            </div>
          </div>

          {/* Per-Store Shopping Checklist Cards */}
          {plan.plan_by_store.map((store, idx) => (
            <article
              key={store.store_db_id}
              data-plan-store-id={store.store_db_id}
              className={`rounded-2xl p-4 sm:p-5 space-y-3 ${
                store.is_favorite
                  ? "favorite-glow-card"
                  : "bg-white border border-slate-200 shadow-sm"
              }`}
            >
              <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2 pb-3 border-b border-slate-100">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="px-2.5 py-0.5 rounded-full bg-slate-900 text-white text-xs font-extrabold">
                      סניף {idx + 1}
                    </span>
                    {store.is_favorite && (
                      <span className="px-2.5 py-0.5 rounded-full bg-amber-400 text-slate-950 text-xs font-extrabold">
                        ⭐ סניף מועדף
                      </span>
                    )}
                    {store.distance_km !== null && (
                      <span className="text-xs font-bold text-slate-600 inline-flex items-center gap-1">
                        <MapPin className="w-3.5 h-3.5 text-[#15803D]" />
                        {store.distance_km.toFixed(1)} ק&quot;מ
                      </span>
                    )}
                  </div>
                  <h3 className="text-xl font-extrabold text-slate-900">
                    {store.chain_name} — {store.store_name}
                  </h3>
                  {(store.address || store.city) && (
                    <p className="text-sm text-slate-500">
                      {[store.address, store.city].filter(Boolean).join(", ")}
                    </p>
                  )}
                </div>

                <div className="flex items-center sm:flex-col sm:items-end justify-between gap-2 shrink-0">
                  <div className="text-2xl font-extrabold text-[#15803D]">
                    {formatNis(store.subtotal)}
                  </div>
                  {store.lat !== null && store.lng !== null && (
                    <div className="flex gap-1.5">
                      <a
                        href={wazeUrl(store.lat, store.lng)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="min-h-[44px] px-3 rounded-xl bg-sky-50 text-sky-800 border border-sky-200 text-xs font-bold inline-flex items-center gap-1"
                      >
                        <Navigation className="w-3.5 h-3.5" />
                        Waze
                      </a>
                      <a
                        href={googleMapsUrl(store.lat, store.lng)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="min-h-[44px] px-3 rounded-xl bg-slate-100 text-slate-800 border border-slate-200 text-xs font-bold inline-flex items-center"
                      >
                        Maps
                      </a>
                    </div>
                  )}
                </div>
              </div>

              {store.favorite_diff_note && (
                <div className="px-3 py-2 rounded-xl bg-amber-100/80 border border-amber-300 text-amber-950 text-sm font-semibold">
                  {store.favorite_diff_note}
                </div>
              )}

              {/* Interactive In-Store Checklist */}
              <ul className="divide-y divide-slate-100">
                {store.items.map((item) => {
                  const key = `${store.store_db_id}-${item.list_item_id}`;
                  const done = Boolean(checkedInStore[key]);
                  const openItemModal = () =>
                    setModalData({
                      itemCode: item.matched_item_code,
                      productName: item.matched_name || item.label,
                      storeDbId: store.store_db_id,
                      chainName: store.chain_name,
                      storeName: store.store_name,
                      address: store.address,
                      city: store.city,
                      distanceKm: store.distance_km,
                      lat: store.lat,
                      lng: store.lng,
                      regularPrice: item.quantity > 0 ? item.regular_total / item.quantity : item.regular_total,
                      effectivePrice: item.effective_unit_price,
                      isFavorite: store.is_favorite,
                      appliedPromo: item.applied_promo,
                      availablePromos: item.available_promos,
                    });
                  return (
                    <li key={key} className="py-2.5 flex items-center gap-2.5">
                      <button
                        type="button"
                        aria-label={`הצג תמונה מוגדלת ומבצעים עבור ${item.matched_name || item.label}`}
                        onClick={openItemModal}
                        className="shrink-0 rounded-xl hover:ring-2 hover:ring-[#15803D] transition-all cursor-pointer"
                      >
                        <ProductImage
                          itemCode={item.matched_item_code}
                          alt={item.matched_name || item.label}
                          size="sm"
                        />
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleChecklistItem(key)}
                        className={`flex-1 min-w-0 min-h-[48px] flex items-center justify-between gap-3 text-right transition-opacity ${
                          done ? "opacity-50 line-through" : ""
                        }`}
                      >
                        <div className="flex items-start gap-3 min-w-0">
                          <span
                            className={`mt-1 w-6 h-6 rounded-md border-2 flex items-center justify-center shrink-0 ${
                              done
                                ? "bg-[#15803D] border-[#15803D] text-white"
                                : "border-slate-300 bg-white"
                            }`}
                          >
                            {done && <Check className="w-4 h-4 stroke-[3]" />}
                          </span>
                          <div className="min-w-0">
                            <div className="font-bold text-slate-900 text-base">
                              {item.label} × {item.quantity}
                            </div>
                            <div className="text-xs text-slate-500">
                              {item.matched_name} · {formatNis(item.effective_unit_price)} ליח&apos;
                            </div>
                            {item.applied_promo && (
                              <span className="mt-1 inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-amber-100 text-amber-900 text-xs font-bold">
                                <Tag className="w-3 h-3 text-[#D97706]" />
                                {item.applied_promo.description}
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="shrink-0 text-left">
                          {item.effective_total < item.regular_total && (
                            <div className="text-xs text-slate-400 line-through">
                              {formatNis(item.regular_total)}
                            </div>
                          )}
                          <div className="text-lg font-extrabold text-slate-900">
                            {formatNis(item.effective_total)}
                          </div>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </article>
          ))}

          {/* Explicit Missing Items Transparency Box */}
          {plan.missing_items.length > 0 && (
            <div
              id="missing-items-box"
              className="rounded-2xl bg-amber-50 border-2 border-amber-300 p-4 space-y-2"
            >
              <div className="flex items-center gap-2 text-amber-950 font-extrabold text-base">
                <AlertTriangle className="w-5 h-5 text-[#D97706] shrink-0" />
                <span>מוצרים שלא נמצאו בסניפים שנבחרו ({plan.missing_items.length})</span>
              </div>
              <ul className="list-disc list-inside text-sm sm:text-base text-amber-900 space-y-1">
                {plan.missing_items.map((m) => (
                  <li key={m.list_item_id}>
                    {m.label} (כמות: {m.quantity})
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      <ProductDetailModal
        data={modalData}
        userLocation={location}
        radiusKm={radiusKm}
        includeClub={includeClub}
        onClose={() => setModalData(null)}
      />
    </section>
  );
}
