"use client";

import { useEffect, useRef, useState } from "react";
import { Search, X } from "lucide-react";
import { api, formatNis, type ProductSuggestion } from "@/lib/api";
import { ProductImage } from "@/components/ProductImage";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSelectSuggestion: (suggestion: ProductSuggestion) => void;
  onSubmitSearch: (query: string) => void;
  placeholder?: string;
}

export function ProductSearchInput({
  value,
  onChange,
  onSelectSuggestion,
  onSubmitSearch,
  placeholder = "איזה מוצר מחפשים? (למשל: חלב תנובה 3%, שמן זית, במבה או ברקוד...)",
}: Props) {
  const [suggestions, setSuggestions] = useState<ProductSuggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const trimmed = value.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      setOpen(false);
      return;
    }

    const timer = setTimeout(() => {
      setLoading(true);
      api
        .suggestProducts(trimmed, 8)
        .then((res) => {
          setSuggestions(res.suggestions);
          setOpen(res.suggestions.length > 0);
        })
        .catch(() => setSuggestions([]))
        .finally(() => setLoading(false));
    }, 200);

    return () => clearTimeout(timer);
  }, [value]);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setOpen(false);
    if (value.trim()) {
      onSubmitSearch(value.trim());
    }
  };

  return (
    <div ref={containerRef} className="relative w-full">
      <form onSubmit={handleFormSubmit} className="flex gap-2">
        <div className="relative flex-1">
          <Search
            className="w-6 h-6 text-slate-400 absolute right-4 top-1/2 -translate-y-1/2 pointer-events-none"
            aria-hidden="true"
          />
          <input
            id="product-search-input"
            type="text"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onFocus={() => {
              if (suggestions.length > 0) setOpen(true);
            }}
            placeholder={placeholder}
            aria-label="חיפוש מוצר לפי שם או ברקוד"
            className="w-full min-h-[56px] pr-12 pl-12 rounded-2xl border-2 border-slate-300 bg-white text-slate-900 placeholder:text-slate-400 text-lg font-medium focus:border-[#15803D] focus:ring-2 focus:ring-green-200 focus:outline-none shadow-sm transition-all"
          />
          {value && (
            <button
              type="button"
              aria-label="נקה חיפוש"
              onClick={() => {
                onChange("");
                setSuggestions([]);
                setOpen(false);
              }}
              className="w-10 h-10 rounded-xl hover:bg-slate-100 flex items-center justify-center text-slate-500 absolute left-2 top-1/2 -translate-y-1/2"
            >
              <X className="w-5 h-5" />
            </button>
          )}
        </div>

        <button
          id="product-search-submit"
          type="submit"
          className="min-h-[56px] px-5 sm:px-7 rounded-2xl bg-[#15803D] hover:bg-[#166534] text-white text-lg font-bold shadow-sm transition-colors shrink-0"
        >
          חפש
        </button>
      </form>

      {open && (
        <ul
          role="listbox"
          aria-label="הצעות למוצרים"
          className="absolute z-40 mt-2 w-full bg-white rounded-2xl border border-slate-200 shadow-xl overflow-hidden divide-y divide-slate-100 max-h-96 overflow-y-auto"
        >
          {loading && suggestions.length === 0 && (
            <li className="p-4 text-center text-slate-500 text-base">מחפש במאגר...</li>
          )}
          {suggestions.map((sug) => (
            <li key={sug.item_code}>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onSelectSuggestion(sug);
                }}
                className="w-full min-h-[64px] px-3.5 py-2.5 text-right hover:bg-green-50 flex items-center justify-between gap-3 transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <ProductImage
                    itemCode={sug.item_code}
                    alt={sug.canonical_name}
                    cachedImageUrl={sug.image_url}
                    size="sm"
                  />
                  <div className="min-w-0">
                    <div className="text-base font-bold text-slate-900 truncate">
                      {sug.canonical_name}
                    </div>
                    <div className="text-xs text-slate-500 flex items-center gap-2 flex-wrap">
                      {sug.manufacturer && <span>{sug.manufacturer}</span>}
                      <span>ברקוד: {sug.item_code}</span>
                      {sug.store_count > 0 && <span>ב-{sug.store_count} סניפים</span>}
                    </div>
                  </div>
                </div>
                {sug.min_price !== null && (
                  <div className="shrink-0 text-left">
                    <span className="inline-block px-2.5 py-1 rounded-lg bg-green-50 text-[#15803D] font-extrabold text-sm">
                      {sug.max_price && sug.max_price > sug.min_price
                        ? `${formatNis(sug.min_price)} - ${formatNis(sug.max_price)}`
                        : formatNis(sug.min_price)}
                    </span>
                  </div>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
