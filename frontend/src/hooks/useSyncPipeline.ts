"use client";

import { useCallback, useState } from "react";
import { api, type SyncCompleteResponse, type SyncStatusResponse } from "@/lib/api";

export interface LiveChainProgress {
  chain_id?: number | null;
  scraper_key: string;
  name_he: string;
  status: "pending" | "running" | "completed" | "failed";
  stores_synced: number;
  prices_upserted: number;
  promos_upserted: number;
  duration_ms: number | null;
  error_message: string | null;
  used_delta?: boolean;
  cloud_unavailable?: boolean;
  unavailable_reason?: string | null;
  is_cerberus?: boolean;
}

const CERBERUS_COOLDOWN_MS = 4000;

export function useSyncPipeline() {
  const [running, setRunning] = useState(false);
  const [runId, setRunId] = useState<number | null>(null);
  const [chainProgress, setChainProgress] = useState<LiveChainProgress[]>([]);
  const [summary, setSummary] = useState<SyncCompleteResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const startSync = useCallback(
    async (
      mode: "smart_radius" | "full" = "smart_radius",
      onComplete?: (status: SyncStatusResponse) => void,
      options?: {
        chainIds?: number[];
        seedLogs?: LiveChainProgress[];
      }
    ) => {
      setRunning(true);
      setError(null);
      setSummary(null);

      try {
        const chainIds = options?.chainIds;
        const isSingleChain = Boolean(chainIds && chainIds.length > 0);
        const init = await api.syncInit(mode, chainIds);
        setRunId(init.run_id);

        if (isSingleChain) {
          const targetKeys = new Set(init.chains.map((c) => c.scraper_key));
          setChainProgress((prev) => {
            const base = prev.length > 0 ? prev : options?.seedLogs || [];
            if (base.length === 0) {
              return init.chains.map((c) => ({
                chain_id: c.id,
                scraper_key: c.scraper_key,
                name_he: c.name_he,
                status: "pending" as const,
                stores_synced: 0,
                prices_upserted: 0,
                promos_upserted: 0,
                duration_ms: null,
                error_message: null,
                is_cerberus: c.is_cerberus,
              }));
            }
            const next = base.map((item) =>
              targetKeys.has(item.scraper_key)
                ? {
                    ...item,
                    status: "pending" as const,
                    error_message: null,
                  }
                : item
            );
            for (const c of init.chains) {
              if (!next.some((item) => item.scraper_key === c.scraper_key)) {
                next.push({
                  chain_id: c.id,
                  scraper_key: c.scraper_key,
                  name_he: c.name_he,
                  status: "pending",
                  stores_synced: 0,
                  prices_upserted: 0,
                  promos_upserted: 0,
                  duration_ms: null,
                  error_message: null,
                  is_cerberus: c.is_cerberus,
                });
              }
            }
            return next;
          });
        } else {
          const unavailableSeeds = (options?.seedLogs || []).filter(
            (item) => item.cloud_unavailable
          );
          setChainProgress([
            ...init.chains.map((c) => ({
              chain_id: c.id,
              scraper_key: c.scraper_key,
              name_he: c.name_he,
              status: "pending" as const,
              stores_synced: 0,
              prices_upserted: 0,
              promos_upserted: 0,
              duration_ms: null,
              error_message: null,
              cloud_unavailable: false,
              is_cerberus: c.is_cerberus,
            })),
            ...unavailableSeeds,
          ]);
        }

        // Process 1 chain at a time so warm Vercel Fluid Compute instances never contend for 512MB /tmp
        const queue = [...init.chains];
        const concurrency = 1;
        let prevWasCerberus = false;

        const worker = async () => {
          while (queue.length > 0) {
            const chain = queue.shift();
            if (!chain) break;

            // Give shared Cerberus server (194.90.26.22) a brief cooldown between back-to-back Cerberus chains
            if (!isSingleChain && prevWasCerberus && chain.is_cerberus) {
              await new Promise((resolve) => setTimeout(resolve, CERBERUS_COOLDOWN_MS));
            }
            prevWasCerberus = Boolean(chain.is_cerberus);

            setChainProgress((prev) =>
              prev.map((item) =>
                item.scraper_key === chain.scraper_key
                  ? { ...item, status: "running", error_message: null }
                  : item
              )
            );

            try {
              const res = await api.syncChain(init.run_id, chain.scraper_key);
              setChainProgress((prev) =>
                prev.map((item) =>
                  item.scraper_key === chain.scraper_key
                    ? {
                        ...item,
                        status: res.status,
                        stores_synced: res.stores_synced,
                        prices_upserted: res.prices_upserted,
                        promos_upserted: res.promos_upserted,
                        duration_ms: res.duration_ms,
                        error_message: res.error_message,
                        used_delta: res.used_delta,
                      }
                    : item
                )
              );
            } catch (err) {
              const msg = err instanceof Error ? err.message : "שגיאה בסנכרון הרשת";
              setChainProgress((prev) =>
                prev.map((item) =>
                  item.scraper_key === chain.scraper_key
                    ? { ...item, status: "failed", error_message: msg }
                    : item
                )
              );
            }
          }
        };

        await Promise.all(Array.from({ length: Math.min(concurrency, init.chains.length) }, worker));

        const comp = await api.syncComplete(init.run_id);
        setSummary(comp);

        const freshStatus = await api.getSyncStatus();
        if (onComplete) {
          onComplete(freshStatus);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "שגיאה בהפעלת הסנכרון");
      } finally {
        setRunning(false);
      }
    },
    []
  );

  const activeProgress = chainProgress.filter((c) => !c.cloud_unavailable);
  const completedCount = activeProgress.filter(
    (c) => c.status === "completed" || c.status === "failed"
  ).length;
  const percent =
    activeProgress.length > 0 ? Math.round((completedCount / activeProgress.length) * 100) : 0;

  return {
    running,
    runId,
    chainProgress,
    completedCount,
    totalCount: activeProgress.length,
    percent,
    summary,
    error,
    startSync,
  };
}
