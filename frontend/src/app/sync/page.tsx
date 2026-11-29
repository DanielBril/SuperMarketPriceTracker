"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Home, Store } from "lucide-react";
import {
  api,
  formatRelativeDate,
  type AppSettings,
  type ChainInfo,
  type StorePreferencesResponse,
  type SyncStatusResponse,
} from "@/lib/api";
import { SyncControlPanel } from "@/components/SyncControlPanel";
import { StorePreferencesManager } from "@/components/StorePreferencesManager";

const DEFAULT_SETTINGS: AppSettings = {
  home_lat: null,
  home_lng: null,
  home_address: "",
  sync_radius_km: 25,
  auto_sync_enabled: false,
  favorite_priority_enabled: true,
  favorite_item_tolerance_nis: 2.5,
  favorite_basket_tolerance_nis: 10.0,
};

export default function SyncAndSettingsPage() {
  const [syncStatus, setSyncStatus] = useState<SyncStatusResponse | null>(null);
  const [chains, setChains] = useState<ChainInfo[]>([]);
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [preferences, setPreferences] = useState<StorePreferencesResponse>({
    favorites: [],
    blacklisted: [],
  });

  const [homeAddress, setHomeAddress] = useState("");
  const [syncRadius, setSyncRadius] = useState("25");
  const [homeSavedMsg, setHomeSavedMsg] = useState<string | null>(null);

  const loadAll = useCallback(() => {
    api.getSyncStatus().then(setSyncStatus).catch(() => {});
    api
      .getChains()
      .then((res) => setChains(res.chains))
      .catch(() => {});
    api
      .getSettings()
      .then((s) => {
        setSettings(s);
        setHomeAddress(s.home_address || "");
        setSyncRadius(String(s.sync_radius_km || 25));
      })
      .catch(() => {});
    api.getStorePreferences().then(setPreferences).catch(() => {});
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSaveSettings = async (patch: Partial<AppSettings>) => {
    const updated = await api.updateSettings(patch);
    setSettings(updated);
  };

  const handleSaveHome = async (e: React.FormEvent) => {
    e.preventDefault();
    const updated = await api.updateSettings({
      home_address: homeAddress.trim(),
      home_lat: null,
      home_lng: null,
      sync_radius_km: Math.max(1, Number(syncRadius) || 25),
    });
    setSettings(updated);
    setHomeSavedMsg(
      updated.home_lat && updated.home_lng
        ? `כתובת הבית נשמרה ואותרה (${updated.geocoded_address || updated.home_address})`
        : "ההגדרות נשמרו בהצלחה"
    );
    setTimeout(() => setHomeSavedMsg(null), 4000);
  };

  const handleToggleChain = async (chain: ChainInfo) => {
    const updated = await api.toggleChain(chain.id, !chain.enabled);
    setChains((prev) => prev.map((c) => (c.id === chain.id ? updated : c)));
    api.getSyncStatus().then(setSyncStatus).catch(() => {});
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900">
          סניפים, עדכון נתונים והגדרות
        </h1>
        <p className="text-base text-slate-600">
          משיכת מחירים עדכניים מהרשתות, ניהול סניפים מועדפים ורשימה שחורה, והגדרת כתובת הבית
        </p>
      </div>

      {/* 1. Sync Control & Live Progress */}
      <SyncControlPanel
        syncStatus={syncStatus}
        chains={chains}
        onSyncFinished={(fresh) => {
          setSyncStatus(fresh);
          api.getChains().then((r) => setChains(r.chains)).catch(() => {});
        }}
      />

      {/* 2. Store Preferences (Favorites + Blacklist + Tolerances) */}
      <StorePreferencesManager
        settings={settings}
        preferences={preferences}
        onRefreshPreferences={() => api.getStorePreferences().then(setPreferences).catch(() => {})}
        onSaveSettings={handleSaveSettings}
      />

      {/* 3. Home Address & Smart Sync Radius */}
      <section
        aria-label="כתובת בית ורדיוס סנכרון"
        className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-6 space-y-4"
      >
        <div className="flex items-center gap-2">
          <Home className="w-6 h-6 text-[#15803D]" />
          <h2 className="text-xl font-extrabold text-slate-900">
            כתובת הבית ורדיוס סנכרון מהיר
          </h2>
        </div>

        <form onSubmit={handleSaveHome} className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end">
          <label className="sm:col-span-6 block space-y-1">
            <span className="text-sm font-bold text-slate-700">עיר או כתובת הבית:</span>
            <input
              id="input-home-address"
              type="text"
              value={homeAddress}
              onChange={(e) => setHomeAddress(e.target.value)}
              placeholder="למשל: תל אביב, חיפה, ראשון לציון..."
              className="w-full min-h-[50px] px-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
            />
          </label>

          <label className="sm:col-span-3 block space-y-1">
            <span className="text-sm font-bold text-slate-700">רדיוס סנכרון (ק&quot;מ):</span>
            <input
              id="input-sync-radius"
              type="number"
              min="5"
              max="200"
              value={syncRadius}
              onChange={(e) => setSyncRadius(e.target.value)}
              className="w-full min-h-[50px] px-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base font-bold"
            />
          </label>

          <button
            id="btn-save-home-address"
            type="submit"
            className="sm:col-span-3 min-h-[50px] px-5 rounded-xl bg-[#15803D] hover:bg-[#166534] text-white font-extrabold text-base"
          >
            שמור כתובת
          </button>
        </form>

        {homeSavedMsg && (
          <div className="text-sm font-bold text-[#15803D] flex items-center gap-1.5">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{homeSavedMsg}</span>
          </div>
        )}
      </section>

      {/* 4. Active Chains Toggles */}
      <section
        aria-label="רשתות שיווק פעילות"
        className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-6 space-y-4"
      >
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1">
          <div className="flex items-center gap-2">
            <Store className="w-6 h-6 text-[#15803D]" />
            <h2 className="text-xl font-extrabold text-slate-900">
              רשתות שיווק פעילות (
              {chains.filter((c) => c.enabled && !c.cloud_unavailable).length} /{" "}
              {chains.filter((c) => !c.cloud_unavailable).length} זמינות)
            </h2>
          </div>
          {chains.some((c) => c.cloud_unavailable) && (
            <span className="text-xs font-semibold text-slate-500">
              {chains.filter((c) => c.cloud_unavailable).length} רשתות אינן זמינות כרגע לשליפה משרתי ענן
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
          {[...chains]
            .sort((a, b) => Number(Boolean(a.cloud_unavailable)) - Number(Boolean(b.cloud_unavailable)))
            .map((chain) => {
              if (chain.cloud_unavailable) {
                return (
                  <div
                    key={chain.id}
                    aria-disabled="true"
                    title={
                      chain.unavailable_reason ||
                      'לא זמין כרגע לשליפה אוטומטית (חסימת IP מחו"ל / הגנת אתר)'
                    }
                    className="min-h-[60px] p-3.5 rounded-xl border-2 border-slate-200 bg-slate-100/90 text-right flex items-center justify-between gap-3 opacity-75 cursor-not-allowed"
                  >
                    <div className="min-w-0">
                      <div className="font-extrabold text-base text-slate-500 truncate">
                        {chain.name_he}
                      </div>
                      <div className="text-xs text-slate-500">
                        לא זמין כרגע לשליפה (חסימת IP מחו&quot;ל)
                      </div>
                    </div>
                    <span className="px-2.5 py-1 rounded-full text-xs font-extrabold shrink-0 bg-slate-200 text-slate-500">
                      לא זמין כרגע
                    </span>
                  </div>
                );
              }

              return (
                <button
                  key={chain.id}
                  type="button"
                  role="switch"
                  aria-checked={chain.enabled}
                  onClick={() => handleToggleChain(chain)}
                  className={`min-h-[60px] p-3.5 rounded-xl border-2 text-right flex items-center justify-between gap-3 transition-all ${
                    chain.enabled
                      ? "border-green-300 bg-green-50/50"
                      : "border-slate-200 bg-slate-50 opacity-65"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="font-extrabold text-base text-slate-900 truncate">
                      {chain.name_he}
                    </div>
                    <div className="text-xs text-slate-500">
                      {chain.stores_count} סניפים · {formatRelativeDate(chain.last_synced_at)}
                    </div>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-full text-xs font-extrabold shrink-0 ${
                      chain.enabled
                        ? "bg-[#15803D] text-white"
                        : "bg-slate-300 text-slate-700"
                    }`}
                  >
                    {chain.enabled ? "פעילה" : "כבויה"}
                  </span>
                </button>
              );
            })}
        </div>
      </section>
    </div>
  );
}
