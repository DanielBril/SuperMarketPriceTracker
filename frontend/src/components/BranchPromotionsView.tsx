"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Flame,
  MapPin,
  Plus,
  Search,
  Tag,
} from "lucide-react";
import {
  api,
  formatNis,
  formatRelativeDate,
  type BranchPromoItem,
  type BranchPromotionsResponse,
  type StoreSearchItem,
  type TopPromoBranch,
} from "@/lib/api";
import type { RadiusOption, UserLocation } from "@/hooks/useLocation";
import { ProductImage } from "@/components/ProductImage";
import { ProductDetailModal, type ProductModalData } from "@/components/ProductDetailModal";

interface Props {
  location: UserLocation;
  radiusKm: RadiusOption;
}

export function BranchPromotionsView({ location, radiusKm }: Props) {
  const [activeTab, setActiveTab] = useState<"top" | "branch">("top");
  const [includeClub, setIncludeClub] = useState(true);

  // Tab 1: Top branches
  const [topBranches, setTopBranches] = useState<TopPromoBranch[]>([]);
  const [loadingTop, setLoadingTop] = useState(false);

  // Branch search autocomplete
  const [branchSearchText, setBranchSearchText] = useState("");
  const [branchSuggestions, setBranchSuggestions] = useState<StoreSearchItem[]>([]);
  const [showBranchDropdown, setShowBranchDropdown] = useState(false);

  // Tab 2: Selected branch promotions
  const [selectedStoreId, setSelectedStoreId] = useState<number | null>(null);
  const [branchData, setBranchData] = useState<BranchPromotionsResponse | null>(null);
  const [loadingBranch, setLoadingBranch] = useState(false);
  const [innerQuery, setInnerQuery] = useState("");
  const [sortBy, setSortBy] = useState<"discount_pct" | "savings_nis" | "price">("discount_pct");
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [modalEntry, setModalEntry] = useState<{
    data: ProductModalData;
    deal: BranchPromoItem;
  } | null>(null);

  useEffect(() => {
    if (!toastMsg) return;
    const t = setTimeout(() => setToastMsg(null), 4000);
    return () => clearTimeout(t);
  }, [toastMsg]);

  const loadTopBranches = useCallback(() => {
    setLoadingTop(true);
    api
      .getTopPromoBranches({
        lat: location.lat,
        lng: location.lng,
        radius_km: radiusKm,
        include_club: includeClub,
      })
      .then((res) => setTopBranches(res.branches))
      .catch(() => setTopBranches([]))
      .finally(() => setLoadingTop(false));
  }, [includeClub, location.lat, location.lng, radiusKm]);

  useEffect(() => {
    loadTopBranches();
  }, [loadTopBranches]);

  // Autocomplete specific branch
  useEffect(() => {
    const trimmed = branchSearchText.trim();
    if (trimmed.length < 2) {
      setBranchSuggestions([]);
      setShowBranchDropdown(false);
      return;
    }
    const timer = setTimeout(() => {
      api
        .searchStores({
          q: trimmed,
          lat: location.lat,
          lng: location.lng,
          include_blacklisted: false,
        })
        .then((res) => {
          setBranchSuggestions(res.stores.slice(0, 10));
          setShowBranchDropdown(res.stores.length > 0);
        })
        .catch(() => setBranchSuggestions([]));
    }, 220);
    return () => clearTimeout(timer);
  }, [branchSearchText, location.lat, location.lng]);

  const loadBranchPromos = useCallback(
    (storeDbId: number) => {
      setLoadingBranch(true);
      api
        .getBranchPromotions(storeDbId, {
          q: innerQuery.trim() || undefined,
          sort: sortBy,
          include_club: includeClub,
        })
        .then((res) => setBranchData(res))
        .catch(() => setBranchData(null))
        .finally(() => setLoadingBranch(false));
    },
    [includeClub, innerQuery, sortBy]
  );

  useEffect(() => {
    if (selectedStoreId !== null) {
      const t = setTimeout(() => loadBranchPromos(selectedStoreId), 180);
      return () => clearTimeout(t);
    }
  }, [selectedStoreId, loadBranchPromos]);

  const openBranch = (storeDbId: number, label?: string) => {
    setSelectedStoreId(storeDbId);
    if (label) setBranchSearchText(label);
    setShowBranchDropdown(false);
    setActiveTab("branch");
  };

  const handleAddPromoToList = async (promo: BranchPromoItem) => {
    try {
      await api.addShoppingListItem({
        label: promo.product_name,
        match_type: "barcode",
        item_code: promo.item_code,
        category: "אחר",
        quantity: promo.min_qty && promo.min_qty > 1 ? Math.ceil(promo.min_qty) : 1,
        is_selected: true,
      });
      setToastMsg(`"${promo.product_name}" נוסף לרשימת הקניות`);
    } catch {
      setToastMsg("שגיאה בהוספה לרשימה");
    }
  };

  return (
    <div className="space-y-4">
      {/* Branch Direct Search + Club Toggle */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 space-y-3">
        <div className="relative">
          <Search className="w-5 h-5 text-slate-400 absolute right-3.5 top-1/2 -translate-y-1/2" />
          <input
            id="branch-promo-search"
            type="text"
            value={branchSearchText}
            onChange={(e) => setBranchSearchText(e.target.value)}
            placeholder="חפש סניף ספציפי לראות את המבצעים שלו (למשל: קינג סטור, רמי לוי, שופרסל...)"
            className="w-full min-h-[52px] pr-11 pl-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
          />

          {showBranchDropdown && (
            <ul className="absolute z-40 mt-1.5 w-full bg-white rounded-xl border border-slate-200 shadow-xl divide-y divide-slate-100 max-h-72 overflow-y-auto">
              {branchSuggestions.map((st) => (
                <li key={st.store_db_id}>
                  <button
                    type="button"
                    onClick={() => openBranch(st.store_db_id, `${st.chain_name} — ${st.name}`)}
                    className="w-full min-h-[52px] px-4 py-3 text-right hover:bg-green-50 flex items-center justify-between gap-2"
                  >
                    <div>
                      <div className="font-bold text-slate-900">
                        {st.preference_status === "favorite" ? "⭐ " : ""}
                        {st.chain_name} — {st.name}
                      </div>
                      <div className="text-xs text-slate-500">
                        {[st.address, st.city].filter(Boolean).join(", ")}
                      </div>
                    </div>
                    {st.distance_km !== null && (
                      <span className="text-xs font-bold text-slate-600 shrink-0">
                        {st.distance_km.toFixed(1)} ק&quot;מ
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Two Clear Tabs */}
          <div role="tablist" className="grid grid-cols-2 gap-2 w-full sm:w-auto">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "top"}
              onClick={() => setActiveTab("top")}
              className={`min-h-[48px] px-4 rounded-xl text-sm sm:text-base font-extrabold transition-colors ${
                activeTab === "top"
                  ? "bg-[#15803D] text-white shadow-sm"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              🔥 הסניפים הכי שווים היום
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "branch"}
              onClick={() => setActiveTab("branch")}
              className={`min-h-[48px] px-4 rounded-xl text-sm sm:text-base font-extrabold transition-colors ${
                activeTab === "branch"
                  ? "bg-[#15803D] text-white shadow-sm"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              🏷️ מבצעים בסניף נבחר
            </button>
          </div>

          <label className="min-h-[48px] px-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center gap-2 cursor-pointer text-base font-medium">
            <input
              type="checkbox"
              checked={includeClub}
              onChange={(e) => setIncludeClub(e.target.checked)}
              className="w-5 h-5 accent-[#15803D]"
            />
            <span>כלול מבצעי מועדון</span>
          </label>
        </div>
      </section>

      {/* TAB 1: Top Ranked Promo Branches */}
      {activeTab === "top" && (
        <section aria-label="דירוג הסניפים המשתלמים ביותר" className="space-y-4">
          {loadingTop && (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-lg font-semibold text-slate-600">
              מדרג את הסניפים עם המבצעים החמים ביותר...
            </div>
          )}

          {!loadingTop && topBranches.length === 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
              <p className="text-lg font-bold text-slate-800">
                לא נמצאו מבצעים פעילים ברדיוס שנבחר
              </p>
              <p className="text-base text-slate-600">
                נסו לבחור רדיוס גדול יותר (&quot;הכל&quot;) או למשוך נתונים עדכניים בעמוד סניפים ועדכון.
              </p>
            </div>
          )}

          {!loadingTop &&
            topBranches.map((branch, idx) => (
              <article
                key={branch.store_db_id}
                data-store-id={branch.store_db_id}
                className={`rounded-2xl p-4 sm:p-5 space-y-4 ${
                  branch.is_favorite
                    ? "favorite-glow-card"
                    : "bg-white border border-slate-200 shadow-sm"
                }`}
              >
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="inline-flex items-center justify-center w-8 h-8 rounded-full bg-amber-100 text-amber-900 font-extrabold text-sm">
                        #{idx + 1}
                      </span>
                      {branch.is_favorite && (
                        <span className="px-3 py-1 rounded-full bg-amber-400 text-slate-950 text-xs sm:text-sm font-extrabold">
                          ⭐ סניף מועדף
                        </span>
                      )}
                      <span className="px-3 py-1 rounded-full bg-slate-100 text-slate-800 text-sm font-bold">
                        {branch.chain_name}
                      </span>
                      {branch.distance_km !== null && (
                        <span className="text-sm font-semibold text-slate-600 inline-flex items-center gap-1">
                          <MapPin className="w-4 h-4 text-[#15803D]" />
                          {branch.distance_km.toFixed(1)} ק&quot;מ
                        </span>
                      )}
                    </div>
                    <h2 className="text-xl font-extrabold text-slate-900">
                      {branch.store_name}
                    </h2>
                    {(branch.address || branch.city) && (
                      <p className="text-sm text-slate-500">
                        {[branch.address, branch.city].filter(Boolean).join(", ")}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    <div className="px-3.5 py-2 rounded-xl bg-amber-50 border border-amber-200 text-center">
                      <div className="text-xl font-extrabold text-[#D97706]">
                        {branch.hot_promos_count}
                      </div>
                      <div className="text-xs font-semibold text-amber-900">מבצעים 20%+</div>
                    </div>
                    <div className="px-3.5 py-2 rounded-xl bg-green-50 border border-green-200 text-center">
                      <div className="text-xl font-extrabold text-[#15803D]">
                        -{branch.avg_discount_pct}%
                      </div>
                      <div className="text-xs font-semibold text-green-900">ממוצע הנחה</div>
                    </div>
                  </div>
                </div>

                {/* Top 4 Deals Preview */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {branch.top_promos.slice(0, 4).map((deal) => (
                    <button
                      key={`${deal.promotion_id}-${deal.item_code}`}
                      type="button"
                      onClick={() =>
                        setModalEntry({
                          deal,
                          data: {
                            itemCode: deal.item_code,
                            productName: deal.product_name,
                            storeDbId: branch.store_db_id,
                            chainName: branch.chain_name,
                            storeName: branch.store_name,
                            address: branch.address,
                            city: branch.city,
                            distanceKm: branch.distance_km,
                            lat: branch.lat,
                            lng: branch.lng,
                            regularPrice: deal.regular_price,
                            effectivePrice: deal.promo_unit_price,
                            discountPct: deal.discount_pct,
                            savingsNis: deal.savings_nis,
                            isFavorite: branch.is_favorite,
                            appliedPromo: {
                              promotion_id: deal.promotion_id,
                              description: deal.description || "מבצע פעיל",
                              min_qty: deal.min_qty,
                              max_qty: deal.max_qty,
                              club_only: deal.club_only,
                              end_date: deal.end_date,
                            },
                          },
                        })
                      }
                      className="rounded-xl bg-slate-50 hover:bg-emerald-50/50 hover:border-emerald-300 border border-slate-200 p-3 flex items-center justify-between gap-2.5 text-right transition-colors cursor-pointer"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <ProductImage
                          itemCode={deal.item_code}
                          alt={deal.product_name}
                          size="sm"
                        />
                        <div className="min-w-0">
                          <div className="font-bold text-slate-900 text-sm sm:text-base truncate">
                            {deal.product_name}
                          </div>
                          <div className="text-xs text-slate-600 truncate">
                            {deal.description}
                          </div>
                        </div>
                      </div>
                      <div className="shrink-0 text-left">
                        <span className="inline-block px-2 py-0.5 rounded-lg bg-[#D97706] text-white text-xs font-extrabold mb-1">
                          -{Math.round(deal.discount_pct)}%
                        </span>
                        <div className="text-base font-extrabold text-[#15803D]">
                          {formatNis(deal.promo_unit_price)}
                        </div>
                      </div>
                    </button>
                  ))}
                </div>

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => openBranch(branch.store_db_id, `${branch.chain_name} — ${branch.store_name}`)}
                    className="min-h-[48px] px-5 rounded-xl bg-[#15803D] hover:bg-[#166534] text-white font-bold text-base inline-flex items-center gap-2 transition-colors"
                  >
                    <span>צפה בכל המבצעים בסניף</span>
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                </div>
              </article>
            ))}
        </section>
      )}

      {/* TAB 2: Selected Branch Deals */}
      {activeTab === "branch" && (
        <section aria-label="מבצעים בסניף נבחר" className="space-y-4">
          {selectedStoreId === null && (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
              <Flame className="w-10 h-10 text-[#D97706] mx-auto" />
              <p className="text-lg font-bold text-slate-800">
                בחרו סניף מהחיפוש למעלה או מרשימת &quot;הסניפים הכי שווים היום&quot;
              </p>
            </div>
          )}

          {selectedStoreId !== null && branchData && (
            <>
              <div
                className={`rounded-2xl p-4 sm:p-5 space-y-4 ${
                  branchData.store.is_favorite
                    ? "favorite-glow-card"
                    : "bg-white border border-slate-200 shadow-sm"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-xl font-extrabold text-slate-900">
                      {branchData.store.is_favorite ? "⭐ " : ""}
                      {branchData.store.chain_name} — {branchData.store.store_name}
                    </h2>
                    <p className="text-sm text-slate-600">
                      {[branchData.store.address, branchData.store.city].filter(Boolean).join(", ")} ·{" "}
                      <strong>{branchData.total}</strong> מבצעים פעילים
                    </p>
                  </div>
                </div>

                {/* Inner Search & Sort */}
                <div className="flex flex-col sm:flex-row gap-3">
                  <div className="relative flex-1">
                    <Search className="w-5 h-5 text-slate-400 absolute right-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={innerQuery}
                      onChange={(e) => setInnerQuery(e.target.value)}
                      placeholder="סנן בתוך המבצעים (למשל: קפה, חיתולים, שמן...)"
                      className="w-full min-h-[48px] pr-11 pl-4 rounded-xl border border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
                    />
                  </div>
                  <div className="grid grid-cols-3 gap-1.5 sm:flex sm:gap-2">
                    {(
                      [
                        { id: "discount_pct", label: "אחוז הנחה" },
                        { id: "savings_nis", label: 'חיסכון בש"ח' },
                        { id: "price", label: "מחיר" },
                      ] as const
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setSortBy(opt.id)}
                        className={`min-h-[48px] px-3.5 rounded-xl text-sm font-bold transition-colors ${
                          sortBy === opt.id
                            ? "bg-[#15803D] text-white"
                            : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {loadingBranch ? (
                <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-base font-semibold text-slate-600">
                  טוען מבצעים...
                </div>
              ) : branchData.promotions.length === 0 ? (
                <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-base font-semibold text-slate-600">
                  לא נמצאו מבצעים תואמים בסניף זה.
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {branchData.promotions.map((deal) => (
                    <article
                      key={`${deal.promotion_id}-${deal.item_code}`}
                      className="bg-white rounded-2xl border border-slate-200 hover:border-slate-300 shadow-sm p-4 flex flex-col justify-between gap-3 transition-colors"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setModalEntry({
                            deal,
                            data: {
                              itemCode: deal.item_code,
                              productName: deal.product_name,
                              storeDbId: branchData.store.store_db_id,
                              chainName: branchData.store.chain_name,
                              storeName: branchData.store.store_name,
                              address: branchData.store.address,
                              city: branchData.store.city,
                              regularPrice: deal.regular_price,
                              effectivePrice: deal.promo_unit_price,
                              discountPct: deal.discount_pct,
                              savingsNis: deal.savings_nis,
                              isFavorite: branchData.store.is_favorite,
                              appliedPromo: {
                                promotion_id: deal.promotion_id,
                                description: deal.description || "מבצע פעיל",
                                min_qty: deal.min_qty,
                                max_qty: deal.max_qty,
                                club_only: deal.club_only,
                                end_date: deal.end_date,
                              },
                            },
                          })
                        }
                        className="space-y-2 text-right w-full cursor-pointer group"
                      >
                        <div className="flex items-start gap-3">
                          <ProductImage
                            itemCode={deal.item_code}
                            alt={deal.product_name}
                            size="md"
                          />
                          <div className="space-y-2 flex-1 min-w-0">
                            <div className="flex items-start justify-between gap-2">
                              <h3 className="text-lg font-extrabold text-slate-900 group-hover:text-[#15803D] leading-snug transition-colors">
                                {deal.product_name}
                              </h3>
                              <span className="px-2.5 py-1 rounded-xl bg-[#D97706] text-white font-extrabold text-sm shrink-0">
                                -{Math.round(deal.discount_pct)}%
                              </span>
                            </div>

                            <div className="flex items-baseline gap-2.5 flex-wrap">
                              <span className="text-2xl font-extrabold text-[#15803D]">
                                {formatNis(deal.promo_unit_price)}
                              </span>
                              <span className="text-base text-slate-400 line-through font-semibold">
                                {formatNis(deal.regular_price)}
                              </span>
                              <span className="text-sm font-bold text-green-700">
                                (חיסכון {formatNis(deal.savings_nis)})
                              </span>
                            </div>
                          </div>
                        </div>

                        <div className="flex flex-wrap gap-1.5">
                          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-sm font-semibold">
                            <Tag className="w-3.5 h-3.5 text-[#D97706]" />
                            {deal.description || "מבצע פעיל"}
                          </span>
                          {deal.club_only && (
                            <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 text-xs font-bold">
                              מבצע מועדון
                            </span>
                          )}
                        </div>
                        {deal.end_date && (
                          <p className="text-xs text-slate-500">
                            בתוקף עד: {formatRelativeDate(deal.end_date)} · לחץ לפרטים ותמונה
                          </p>
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => handleAddPromoToList(deal)}
                        className="w-full min-h-[48px] px-4 rounded-xl bg-green-50 hover:bg-green-100 text-[#15803D] border border-green-200 font-bold text-base flex items-center justify-center gap-1.5 transition-colors"
                      >
                        <Plus className="w-4 h-4" />
                        <span>הוסף לרשימת הקניות</span>
                      </button>
                    </article>
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      )}

      <ProductDetailModal
        data={modalEntry?.data || null}
        userLocation={location}
        radiusKm={radiusKm}
        includeClub={includeClub}
        onClose={() => setModalEntry(null)}
        onAddToList={modalEntry ? () => handleAddPromoToList(modalEntry.deal) : undefined}
      />

      {toastMsg && (
        <div
          role="status"
          className="fixed bottom-20 md:bottom-6 left-4 right-4 sm:left-auto sm:right-6 z-50 max-w-md bg-slate-900 text-white rounded-2xl shadow-2xl px-4 py-3.5 flex items-center gap-2 font-semibold"
        >
          <CheckCircle2 className="w-5 h-5 text-green-400 shrink-0" />
          <span>{toastMsg}</span>
        </div>
      )}
    </div>
  );
}
