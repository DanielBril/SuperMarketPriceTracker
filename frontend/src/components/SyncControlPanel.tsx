"use client";

import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Database,
  Loader2,
  RefreshCw,
  Zap,
} from "lucide-react";
import { formatRelativeDate, type ChainInfo, type SyncStatusResponse } from "@/lib/api";
import { useSyncPipeline } from "@/hooks/useSyncPipeline";

interface Props {
  syncStatus: SyncStatusResponse | null;
  chains?: ChainInfo[];
  onSyncFinished: (fresh: SyncStatusResponse) => void;
}

const STATUS_BADGES: Record<
  "pending" | "running" | "completed" | "failed",
  { label: string; cls: string }
> = {
  pending: { label: "ממתין", cls: "bg-slate-100 text-slate-600" },
  running: { label: "מוריד ומעבד...", cls: "bg-sky-100 text-sky-800" },
  completed: { label: "הסתיים", cls: "bg-green-100 text-[#15803D]" },
  failed: { label: "שגיאה", cls: "bg-red-100 text-red-700" },
};

export function SyncControlPanel({ syncStatus, chains = [], onSyncFinished }: Props) {
  const [mode, setMode] = useState<"smart_radius" | "full">("smart_radius");
  const {
    running,
    chainProgress,
    completedCount,
    totalCount,
    percent,
    summary,
    error,
    startSync,
  } = useSyncPipeline();

  const stats = syncStatus?.db_stats;
  const lastRun = syncStatus?.latest_run;
  const chainIdByKey = new Map(chains.map((c) => [c.scraper_key, c.id]));
  const displayedLogs =
    chainProgress.length > 0
      ? chainProgress
      : (syncStatus?.chain_logs || []);

  return (
    <section
      aria-label="סטטוס המאגר ומשיכת נתונים"
      className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-6 space-y-5"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <Database className="w-6 h-6 text-[#15803D]" />
          <h2 className="text-xl font-extrabold text-slate-900">
            מאגר המחירים והעדכון החי
          </h2>
        </div>
        <span className="text-sm font-semibold text-slate-500">
          עדכון אחרון: {formatRelativeDate(lastRun?.finished_at || lastRun?.started_at)}
        </span>
      </div>

      {/* DB Persistence & Incremental Delta Info */}
      <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 px-3.5 py-2.5 text-xs sm:text-sm text-emerald-950 flex items-start gap-2">
        <Zap className="w-4 h-4 text-[#15803D] shrink-0 mt-0.5" />
        <span>
          כל הסניפים, המחירים והמבצעים נשמרים קבוע במסד הנתונים. בעדכון מהיר חוזר (תוך 18 שעות)
          המערכת מושכת רק קבצי שינויים קטנים (דלתא) ומדלגת על הורדת רשימת סניפים כפולה.
        </span>
      </div>

      {/* DB Stats Grid */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
        {[
          { label: "רשתות פעילות", val: stats?.chains_enabled ?? 0 },
          { label: "סניפים במאגר", val: stats?.stores ?? 0 },
          { label: "מוצרים", val: stats?.products ?? 0 },
          { label: "מחירי סניפים", val: stats?.store_prices ?? 0 },
          { label: "מבצעים פעילים", val: stats?.active_promos ?? 0 },
        ].map((stat) => (
          <div
            key={stat.label}
            className="rounded-xl bg-slate-50 border border-slate-200 p-3 text-center"
          >
            <div className="text-xl sm:text-2xl font-extrabold text-slate-900">
              {stat.val.toLocaleString("he-IL")}
            </div>
            <div className="text-xs font-semibold text-slate-600">{stat.label}</div>
          </div>
        ))}
      </div>

      {/* Sync Mode Selector */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <button
          type="button"
          onClick={() => setMode("smart_radius")}
          disabled={running}
          aria-pressed={mode === "smart_radius"}
          className={`min-h-[60px] p-3.5 rounded-xl border-2 text-right transition-all ${
            mode === "smart_radius"
              ? "border-[#15803D] bg-green-50/70"
              : "border-slate-200 bg-white hover:border-slate-300"
          }`}
        >
          <div className="font-extrabold text-base text-slate-900">
            עדכון מהיר לאזור שלי (מומלץ)
          </div>
          <div className="text-xs text-slate-600">
            משתמש בסניפים השמורים ומוריד רק עדכוני שינויים (דלתא) לסניפים בטווח הרדיוס הביתי
          </div>
        </button>

        <button
          type="button"
          onClick={() => setMode("full")}
          disabled={running}
          aria-pressed={mode === "full"}
          className={`min-h-[60px] p-3.5 rounded-xl border-2 text-right transition-all ${
            mode === "full"
              ? "border-[#15803D] bg-green-50/70"
              : "border-slate-200 bg-white hover:border-slate-300"
          }`}
        >
          <div className="font-extrabold text-base text-slate-900">
            עדכון מלא (קטלוג מחדש)
          </div>
          <div className="text-xs text-slate-600">
            מוריד מחדש רשימת סניפים וקטלוג מחירים ומבצעים מלא לכל הרשתות הפעילות
          </div>
        </button>
      </div>

      {/* Prominent Sync CTA Button */}
      <button
        id="btn-sync-now"
        type="button"
        disabled={running}
        onClick={() => startSync(mode, onSyncFinished, { seedLogs: displayedLogs })}
        className="w-full min-h-[58px] px-6 rounded-2xl bg-[#15803D] hover:bg-[#166534] disabled:opacity-60 text-white text-lg sm:text-xl font-extrabold shadow-md flex items-center justify-center gap-2.5 transition-colors"
      >
        {running ? (
          <Loader2 className="w-6 h-6 animate-spin" />
        ) : (
          <RefreshCw className="w-6 h-6" />
        )}
        <span>{running ? "מושך ומעדכן נתונים..." : "משוך ועדכן נתונים עכשיו"}</span>
      </button>

      {/* Live Progress Bar */}
      {(running || summary) && totalCount > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-sm font-bold text-slate-700">
            <span>
              התקדמות סנכרון: {completedCount} מתוך {totalCount} רשתות
            </span>
            <span>{percent}%</span>
          </div>
          <div className="w-full h-3.5 rounded-full bg-slate-200 overflow-hidden">
            <div
              className="h-full bg-[#15803D] transition-all duration-300"
              style={{ width: `${percent}%` }}
            />
          </div>
        </div>
      )}

      {summary && (
        <div className="p-4 rounded-xl bg-green-50 border border-green-200 text-green-950 text-sm sm:text-base font-bold flex items-center gap-2">
          <CheckCircle2 className="w-5 h-5 text-[#15803D] shrink-0" />
          <span>
            הסנכרון הסתיים ({summary.status}): {summary.stores_count} סניפים,{" "}
            {summary.prices_count.toLocaleString("he-IL")} מחירים,{" "}
            {summary.promos_count.toLocaleString("he-IL")} מבצעים (נוקו{" "}
            {summary.expired_promos_pruned} מבצעים שפג תוקפם).
          </span>
        </div>
      )}

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 font-bold flex items-center gap-2">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Per-Chain Live Progress List */}
      {displayedLogs.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-extrabold text-slate-600">פירוט לפי רשת:</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {displayedLogs.map((log) => {
              const chainMeta = chains.find((c) => c.scraper_key === log.scraper_key);
              const isUnavailable = Boolean(log.cloud_unavailable ?? chainMeta?.cloud_unavailable);
              const unavailableReason =
                log.unavailable_reason ||
                chainMeta?.unavailable_reason ||
                'לא זמין כרגע לשליפה אוטומטית (חסימת IP מחו"ל / הגנת אתר)';
              const badge = STATUS_BADGES[log.status];
              const resolvedChainId = log.chain_id ?? chainIdByKey.get(log.scraper_key) ?? null;

              if (isUnavailable) {
                return (
                  <div
                    key={log.scraper_key}
                    className="rounded-xl border border-slate-200 p-3 flex items-center justify-between gap-2 bg-slate-100/90 opacity-75"
                  >
                    <div className="min-w-0">
                      <div className="font-bold text-slate-500 truncate">{log.name_he}</div>
                      <div className="text-xs text-slate-500" title={unavailableReason}>
                        {unavailableReason}
                      </div>
                    </div>
                    <span className="px-2.5 py-1 rounded-lg text-xs font-extrabold shrink-0 bg-slate-200 text-slate-500">
                      לא זמין כרגע
                    </span>
                  </div>
                );
              }

              return (
                <div
                  key={log.scraper_key}
                  className="rounded-xl border border-slate-200 p-3 flex items-center justify-between gap-2 bg-slate-50/50"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-bold text-slate-900 truncate">{log.name_he}</span>
                      {log.used_delta && log.status === "completed" && (
                        <span className="px-1.5 py-0.5 rounded bg-emerald-100 text-[#15803D] text-[10px] font-extrabold shrink-0">
                          דלתא מהיר
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-slate-500">
                      {log.stores_synced} סניפים · {log.prices_upserted.toLocaleString("he-IL")} מחירים ·{" "}
                      {log.promos_upserted} מבצעים
                    </div>
                    {log.error_message && (
                      <div className="text-xs text-red-600 truncate" title={log.error_message}>
                        {log.error_message}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {resolvedChainId !== null && (
                      <button
                        type="button"
                        disabled={running}
                        title={`עדכן את ${log.name_he} בלבד`}
                        onClick={() =>
                          startSync(mode, onSyncFinished, {
                            chainIds: [resolvedChainId],
                            seedLogs: displayedLogs,
                          })
                        }
                        className="min-h-[34px] min-w-[34px] px-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 disabled:opacity-40 text-slate-700 text-xs font-bold inline-flex items-center justify-center gap-1"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        <span className="hidden sm:inline">עדכן</span>
                      </button>
                    )}
                    <span
                      className={`px-2.5 py-1 rounded-lg text-xs font-extrabold inline-flex items-center gap-1 ${badge.cls}`}
                    >
                      {log.status === "running" && <Loader2 className="w-3 h-3 animate-spin" />}
                      {log.status === "pending" && <Clock className="w-3 h-3" />}
                      {badge.label}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
