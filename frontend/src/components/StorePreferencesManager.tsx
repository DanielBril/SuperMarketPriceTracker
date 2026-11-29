"use client";

import { useEffect, useState } from "react";
import { Ban, CheckCircle2, RotateCcw, Search, Star } from "lucide-react";
import {
  api,
  type AppSettings,
  type StorePreferencesResponse,
  type StoreSearchItem,
} from "@/lib/api";

interface Props {
  settings: AppSettings;
  preferences: StorePreferencesResponse;
  onRefreshPreferences: () => void;
  onSaveSettings: (patch: Partial<AppSettings>) => Promise<void>;
}

export function StorePreferencesManager({
  settings,
  preferences,
  onRefreshPreferences,
  onSaveSettings,
}: Props) {
  const [searchText, setSearchText] = useState("");
  const [searchResults, setSearchResults] = useState<StoreSearchItem[]>([]);
  const [favEnabled, setFavEnabled] = useState(settings.favorite_priority_enabled);
  const [itemTol, setItemTol] = useState(String(settings.favorite_item_tolerance_nis));
  const [basketTol, setBasketTol] = useState(String(settings.favorite_basket_tolerance_nis));
  const [savedNotice, setSavedNotice] = useState(false);

  useEffect(() => {
    setFavEnabled(settings.favorite_priority_enabled);
    setItemTol(String(settings.favorite_item_tolerance_nis));
    setBasketTol(String(settings.favorite_basket_tolerance_nis));
  }, [settings]);

  useEffect(() => {
    const trimmed = searchText.trim();
    if (trimmed.length < 2) {
      setSearchResults([]);
      return;
    }
    const timer = setTimeout(() => {
      api
        .searchStores({ q: trimmed, include_blacklisted: true })
        .then((res) => setSearchResults(res.stores.slice(0, 12)))
        .catch(() => setSearchResults([]));
    }, 220);
    return () => clearTimeout(timer);
  }, [searchText]);

  const handleSetStatus = async (
    storeDbId: number | null,
    status: "favorite" | "blacklisted" | "normal"
  ) => {
    if (storeDbId === null) return;
    await api.setStorePreference(storeDbId, status);
    onRefreshPreferences();
    if (searchText.trim().length >= 2) {
      const fresh = await api.searchStores({ q: searchText.trim(), include_blacklisted: true });
      setSearchResults(fresh.stores.slice(0, 12));
    }
  };

  const handleSaveTolerances = async (e: React.FormEvent) => {
    e.preventDefault();
    const itemNum = Math.max(0, Number(itemTol) || 0);
    const basketNum = Math.max(0, Number(basketTol) || 0);
    await onSaveSettings({
      favorite_priority_enabled: favEnabled,
      favorite_item_tolerance_nis: itemNum,
      favorite_basket_tolerance_nis: basketNum,
    });
    setSavedNotice(true);
    setTimeout(() => setSavedNotice(false), 3000);
  };

  return (
    <section
      aria-label="ניהול סניפים מועדפים ורשימה שחורה"
      className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-6 space-y-6"
    >
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">
          ⭐ סניפים מועדפים ו-🚫 רשימה שחורה
        </h2>
        <p className="text-sm sm:text-base text-slate-600">
          חפשו כל סניף בארץ כדי להוסיף למועדפים (הדגשה זהובה + עדיפות חכמה) או לחסום לחלוטין מהאפליקציה.
        </p>
      </div>

      {/* Nationwide Branch Search */}
      <div className="space-y-2.5">
        <div className="relative">
          <Search className="w-5 h-5 text-slate-400 absolute right-3.5 top-1/2 -translate-y-1/2" />
          <input
            id="store-pref-search"
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="חפש סניף לפי רשת, עיר או שם סניף (למשל: קינג סטור, חיפה, רמי לוי...)"
            className="w-full min-h-[50px] pr-11 pl-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
          />
        </div>

        {searchResults.length > 0 && (
          <ul className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
            {searchResults.map((st) => (
              <li
                key={st.store_db_id}
                className="p-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 bg-white"
              >
                <div>
                  <div className="font-bold text-slate-900">
                    {st.chain_name} — {st.name}
                  </div>
                  <div className="text-xs text-slate-500">
                    {[st.address, st.city].filter(Boolean).join(", ")}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      handleSetStatus(
                        st.store_db_id,
                        st.preference_status === "favorite" ? "normal" : "favorite"
                      )
                    }
                    className={`min-h-[48px] px-3.5 rounded-xl text-sm font-bold inline-flex items-center gap-1.5 border ${
                      st.preference_status === "favorite"
                        ? "bg-amber-400 text-slate-950 border-amber-500"
                        : "bg-slate-100 hover:bg-amber-50 text-slate-800 border-slate-200"
                    }`}
                  >
                    <Star className="w-4 h-4" />
                    <span>{st.preference_status === "favorite" ? "מועדף" : "סמן כמועדף"}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      handleSetStatus(
                        st.store_db_id,
                        st.preference_status === "blacklisted" ? "normal" : "blacklisted"
                      )
                    }
                    className={`min-h-[48px] px-3.5 rounded-xl text-sm font-bold inline-flex items-center gap-1.5 border ${
                      st.preference_status === "blacklisted"
                        ? "bg-red-600 text-white border-red-700"
                        : "bg-slate-100 hover:bg-red-50 hover:text-red-700 text-slate-800 border-slate-200"
                    }`}
                  >
                    <Ban className="w-4 h-4" />
                    <span>{st.preference_status === "blacklisted" ? "חסום" : "הסתר"}</span>
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Favorite Priority Tolerance Settings */}
      <form
        onSubmit={handleSaveTolerances}
        className="rounded-2xl bg-amber-50/70 border border-amber-200 p-4 space-y-4"
      >
        <label className="min-h-[48px] flex items-center gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={favEnabled}
            onChange={(e) => setFavEnabled(e.target.checked)}
            className="w-5 h-5 accent-amber-500"
          />
          <span className="font-extrabold text-base text-slate-900">
            הקפץ סניפים מועדפים (תן עדיפות לסניף מועדף בטווח הסובלנות)
          </span>
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block space-y-1">
            <span className="text-sm font-bold text-slate-700">
              מרווח סובלנות למוצר בודד (₪):
            </span>
            <input
              type="number"
              step="0.5"
              min="0"
              max="500"
              value={itemTol}
              onChange={(e) => setItemTol(e.target.value)}
              className="w-full min-h-[48px] px-3.5 rounded-xl border border-amber-300 bg-white text-base font-bold"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-bold text-slate-700">
              מרווח סובלנות לסל קניות שלם (₪):
            </span>
            <input
              type="number"
              step="1"
              min="0"
              max="2000"
              value={basketTol}
              onChange={(e) => setBasketTol(e.target.value)}
              className="w-full min-h-[48px] px-3.5 rounded-xl border border-amber-300 bg-white text-base font-bold"
            />
          </label>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <button
            type="submit"
            className="min-h-[48px] px-5 rounded-xl bg-amber-500 hover:bg-amber-600 text-slate-950 font-extrabold text-base"
          >
            שמור הגדרות עדיפות
          </button>
          {savedNotice && (
            <span className="inline-flex items-center gap-1.5 text-sm font-bold text-[#15803D]">
              <CheckCircle2 className="w-4 h-4" />
              נשמר בהצלחה!
            </span>
          )}
        </div>
      </form>

      {/* Current Favorites & Blacklist Lists */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Favorites */}
        <div className="space-y-2.5">
          <h3 className="text-base font-extrabold text-amber-900">
            ⭐ סניפים מועדפים ({preferences.favorites.length})
          </h3>
          {preferences.favorites.length === 0 ? (
            <p className="text-sm text-slate-500 p-3 rounded-xl bg-slate-50 border border-slate-200">
              עדיין לא סומנו סניפים מועדפים.
            </p>
          ) : (
            <ul className="space-y-2">
              {preferences.favorites.map((fav) => (
                <li
                  key={`${fav.chain_id}-${fav.sub_chain_id}-${fav.store_id}`}
                  className="rounded-xl favorite-glow-card p-3 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-bold text-slate-900 truncate">
                      ⭐ {fav.chain_name} — {fav.name}
                    </div>
                    <div className="text-xs text-slate-600 truncate">
                      {[fav.address, fav.city].filter(Boolean).join(", ")}
                    </div>
                  </div>
                  {fav.store_db_id !== null && (
                    <button
                      type="button"
                      onClick={() => handleSetStatus(fav.store_db_id, "normal")}
                      className="min-h-[44px] px-3 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-amber-300 text-xs font-bold shrink-0"
                    >
                      הסר
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Blacklist */}
        <div className="space-y-2.5">
          <h3 className="text-base font-extrabold text-red-900">
            🚫 רשימה שחורה ({preferences.blacklisted.length})
          </h3>
          {preferences.blacklisted.length === 0 ? (
            <p className="text-sm text-slate-500 p-3 rounded-xl bg-slate-50 border border-slate-200">
              אין סניפים חסומים ברשימה השחורה.
            </p>
          ) : (
            <ul className="space-y-2">
              {preferences.blacklisted.map((blk) => (
                <li
                  key={`${blk.chain_id}-${blk.sub_chain_id}-${blk.store_id}`}
                  className="rounded-xl bg-red-50/60 border border-red-200 p-3 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-bold text-slate-900 truncate">
                      {blk.chain_name} — {blk.name}
                    </div>
                    <div className="text-xs text-slate-600 truncate">
                      {[blk.address, blk.city].filter(Boolean).join(", ")}
                    </div>
                  </div>
                  {blk.store_db_id !== null && (
                    <button
                      type="button"
                      onClick={() => handleSetStatus(blk.store_db_id, "normal")}
                      className="min-h-[44px] px-3 rounded-xl bg-white hover:bg-green-50 text-[#15803D] border border-green-300 text-xs font-extrabold inline-flex items-center gap-1 shrink-0"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      <span>בטל חסימה / החזר סניף</span>
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
