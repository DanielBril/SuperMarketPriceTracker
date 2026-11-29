"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Flame, RefreshCw, Search, Settings, ShoppingCart } from "lucide-react";
import { api, formatRelativeDate } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "חיפוש מחיר", icon: Search, id: "nav-search" },
  { href: "/promotions", label: "מבצעים חמים", icon: Flame, id: "nav-promotions" },
  { href: "/shopping-list", label: "רשימת קניות", icon: ShoppingCart, id: "nav-shopping-list" },
  { href: "/sync", label: "סניפים ועדכון", icon: Settings, id: "nav-sync" },
] as const;

export function Navigation() {
  const pathname = usePathname();
  const [lastSynced, setLastSynced] = useState<string | null>(null);

  useEffect(() => {
    api
      .getHealth()
      .then((h) => setLastSynced(h.last_synced_at))
      .catch(() => {
        // ignore transient health error
      });
  }, [pathname]);

  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    return pathname.startsWith(href);
  };

  return (
    <>
      {/* Desktop Top Header */}
      <header className="sticky top-0 z-40 bg-white/95 backdrop-blur border-b border-slate-200 shadow-sm">
        <div className="max-w-6xl mx-auto px-3 sm:px-6 h-16 md:h-[72px] flex items-center justify-between gap-3">
          <Link
            href="/"
            className="flex items-center gap-2.5 min-h-[48px] text-slate-900 hover:opacity-90 transition-opacity shrink-0"
          >
            <span className="w-10 h-10 rounded-xl bg-[#15803D] text-white flex items-center justify-center shadow-sm">
              <ShoppingCart className="w-5 h-5" aria-hidden="true" />
            </span>
            <div className="leading-tight">
              <div className="text-lg sm:text-xl font-extrabold tracking-tight text-slate-900">
                סופר-חכם
              </div>
              <div className="text-xs text-slate-500 hidden sm:block">
                השוואת מחירים וקניות למשפחה
              </div>
            </div>
          </Link>

          {/* Desktop 4-Tab Nav */}
          <nav
            aria-label="ניווט ראשי"
            className="hidden md:flex items-center gap-1.5"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  id={`desktop-${item.id}`}
                  href={item.href}
                  className={`min-h-[48px] px-4 rounded-xl flex items-center gap-2 text-base font-semibold transition-colors ${
                    active
                      ? "bg-green-50 text-[#15803D] ring-1 ring-green-200"
                      : "text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  <Icon className="w-5 h-5 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>

          {/* Last updated + Quick Sync CTA */}
          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            <div className="hidden lg:flex flex-col items-end text-xs text-slate-500 leading-tight">
              <span>עודכן לאחרונה</span>
              <span className="font-semibold text-slate-700">
                {formatRelativeDate(lastSynced)}
              </span>
            </div>
            <Link
              href="/sync"
              id="header-quick-sync"
              className="min-h-[48px] px-3.5 sm:px-4 rounded-xl bg-[#15803D] hover:bg-[#166534] text-white text-sm sm:text-base font-bold flex items-center gap-2 shadow-sm transition-colors"
            >
              <RefreshCw className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>עדכן מחירים</span>
            </Link>
          </div>
        </div>
      </header>

      {/* Mobile Fixed Bottom Navigation Bar (4 Large 48px+ Tabs) */}
      <nav
        aria-label="ניווט מובייל"
        className="md:hidden fixed bottom-0 inset-x-0 z-50 bg-white border-t border-slate-200 shadow-[0_-4px_16px_rgba(15,23,42,0.08)]"
      >
        <div className="grid grid-cols-4 gap-0.5 px-1 py-1.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                id={`mobile-${item.id}`}
                href={item.href}
                className={`min-h-[54px] rounded-xl flex flex-col items-center justify-center gap-1 px-1 text-xs font-bold transition-colors ${
                  active
                    ? "bg-green-50 text-[#15803D]"
                    : "text-slate-600 active:bg-slate-100"
                }`}
              >
                <Icon className="w-5 h-5 shrink-0" aria-hidden="true" />
                <span className="truncate max-w-full">{item.label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </>
  );
}
