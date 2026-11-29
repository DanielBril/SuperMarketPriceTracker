"use client";

import { useEffect, useMemo, useState } from "react";
import { ImageOff } from "lucide-react";
import { api, type ProductImageResponse } from "@/lib/api";

const EAN_RE = /^\d{8,14}$/;

// Client-side deduplication cache so identical barcodes across 12 store cards trigger at most 1 API call
const resolvedImageCache = new Map<string, ProductImageResponse>();
const inflightImageRequests = new Map<string, Promise<ProductImageResponse>>();

function defaultCdnFallbacks(code: string, highRes = false): string[] {
  if (!EAN_RE.test(code)) return [];
  if (highRes) {
    return [
      `https://img.rami-levy.co.il/product/${code}/large.jpg`,
      `https://img.rami-levy.co.il/product/${code}/small.jpg`,
      `https://m.pricez.co.il/ProductPictures/${code}.jpg`,
      `https://m.pricez.co.il/ProductPictures/200x/${code}.jpg`,
    ];
  }
  return [
    `https://img.rami-levy.co.il/product/${code}/small.jpg`,
    `https://m.pricez.co.il/ProductPictures/200x/${code}.jpg`,
  ];
}

function expandOffUrl(url: string, highRes: boolean): string[] {
  if (!highRes) return [url];
  if (url.includes(".200.jpg")) {
    return [url.replace(".200.jpg", ".400.jpg"), url];
  }
  return [url];
}

function dedupeUrls(urls: string[]): string[] {
  return Array.from(new Set(urls.filter(Boolean)));
}

function fetchImageOnce(code: string): Promise<ProductImageResponse> {
  const cached = resolvedImageCache.get(code);
  if (cached) return Promise.resolve(cached);

  const inflight = inflightImageRequests.get(code);
  if (inflight) return inflight;

  const promise = api
    .getProductImage(code)
    .then((res) => {
      resolvedImageCache.set(code, res);
      return res;
    })
    .catch(
      (): ProductImageResponse => ({
        item_code: code,
        image_url: null,
        fallback_urls: defaultCdnFallbacks(code, false),
        source: "cdn_fallback",
        checked: false,
      })
    )
    .finally(() => {
      inflightImageRequests.delete(code);
    });

  inflightImageRequests.set(code, promise);
  return promise;
}

interface Props {
  itemCode: string | null | undefined;
  alt: string;
  cachedImageUrl?: string | null;
  size?: "sm" | "md" | "lg" | "xl";
  highRes?: boolean;
}

const SIZE_CLASSES: Record<"sm" | "md" | "lg" | "xl", string> = {
  sm: "w-14 h-14 rounded-xl",
  md: "w-20 h-20 rounded-xl",
  lg: "w-24 h-24 rounded-2xl",
  xl: "w-56 h-56 sm:w-64 sm:h-64 rounded-2xl",
};

export function ProductImage({
  itemCode,
  alt,
  cachedImageUrl,
  size = "md",
  highRes = false,
}: Props) {
  const code = (itemCode || "").trim();
  const isEan = EAN_RE.test(code);

  // Build initial URLs synchronously when DB already gave us a cached URL or '' sentinel
  const initialCandidates = useMemo(() => {
    if (!isEan) return [];
    const fallbacks = defaultCdnFallbacks(code, highRes);
    if (cachedImageUrl && cachedImageUrl.startsWith("http")) {
      return dedupeUrls([...expandOffUrl(cachedImageUrl, highRes), ...fallbacks]);
    }
    if (cachedImageUrl === "") {
      return fallbacks;
    }
    const mem = resolvedImageCache.get(code);
    if (mem) {
      const fbs = highRes
        ? fallbacks
        : mem.fallback_urls.length > 0
          ? mem.fallback_urls
          : fallbacks;
      return mem.image_url
        ? dedupeUrls([...expandOffUrl(mem.image_url, highRes), ...fbs])
        : fbs;
    }
    return null; // Needs lazy Option 1 Open Food Facts lookup
  }, [cachedImageUrl, code, highRes, isEan]);

  const [candidates, setCandidates] = useState<string[] | null>(initialCandidates);
  const [candidateIdx, setCandidateIdx] = useState(0);

  useEffect(() => {
    setCandidates(initialCandidates);
    setCandidateIdx(0);

    if (!isEan || initialCandidates !== null) {
      return;
    }

    let cancelled = false;
    fetchImageOnce(code).then((res) => {
      if (cancelled) return;
      const fallbacks = defaultCdnFallbacks(code, highRes);
      const fbs = highRes
        ? fallbacks
        : res.fallback_urls.length > 0
          ? res.fallback_urls
          : fallbacks;
      const urls = res.image_url
        ? dedupeUrls([...expandOffUrl(res.image_url, highRes), ...fbs])
        : fbs;
      setCandidates(urls);
      setCandidateIdx(0);
    });

    return () => {
      cancelled = true;
    };
  }, [code, highRes, initialCandidates, isEan]);

  const boxClass = SIZE_CLASSES[size];

  // Loading shimmer while waiting on first-ever Open Food Facts lookup
  if (isEan && candidates === null) {
    return (
      <div
        aria-hidden="true"
        className={`${boxClass} shrink-0 bg-slate-100 border border-slate-200 animate-pulse`}
      />
    );
  }

  const activeUrl = candidates && candidateIdx < candidates.length ? candidates[candidateIdx] : null;

  // Stage 3: Both Option 1 (Open Food Facts) and Option 2 (Israeli CDNs) failed -> clean "no image available" card
  if (!activeUrl) {
    return (
      <div
        aria-label="אין תמונה זמינה"
        className={`${boxClass} shrink-0 bg-slate-100 border border-slate-200 flex flex-col items-center justify-center text-center p-2 text-slate-400 select-none`}
      >
        <ImageOff
          className={
            size === "xl"
              ? "w-12 h-12 mb-2 shrink-0"
              : size === "sm"
                ? "w-4 h-4 mb-0.5 shrink-0"
                : "w-5 h-5 mb-1 shrink-0"
          }
        />
        <span
          className={
            size === "xl"
              ? "text-base leading-snug font-bold"
              : size === "sm"
                ? "text-[9px] leading-tight font-bold"
                : "text-[10px] leading-tight font-bold"
          }
        >
          אין תמונה זמינה
        </span>
      </div>
    );
  }

  const advanceFallback = () => {
    setCandidateIdx((prev) => prev + 1);
  };

  return (
    <div
      className={`${boxClass} shrink-0 bg-white border border-slate-200 overflow-hidden flex items-center justify-center ${
        size === "xl" ? "p-3 shadow-inner" : "p-1"
      }`}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={activeUrl}
        alt={alt}
        loading={highRes ? "eager" : "lazy"}
        decoding="async"
        referrerPolicy="no-referrer"
        onError={advanceFallback}
        onLoad={(e) => {
          const img = e.currentTarget;
          if (img.naturalWidth <= 1 || img.naturalHeight <= 1) {
            advanceFallback();
          }
        }}
        className="w-full h-full object-contain"
      />
    </div>
  );
}
