"use client";

import { useEffect, useState } from "react";
import { LocateFixed, MapPin, Search, X } from "lucide-react";
import { api, type GeoSearchResult } from "@/lib/api";
import type { RadiusOption, UserLocation } from "@/hooks/useLocation";

const RADIUS_CHIPS: Array<{ value: RadiusOption; label: string }> = [
  { value: 5, label: '5 ק"מ' },
  { value: 15, label: '15 ק"מ' },
  { value: 25, label: '25 ק"מ' },
  { value: null, label: "הכל" },
];

interface Props {
  location: UserLocation;
  radiusKm: RadiusOption;
  onChangeRadius: (radius: RadiusOption) => void;
  onChangeLocation: (loc: UserLocation) => void;
  onRequestGps: () => void;
  gpsLoading: boolean;
  gpsError: string | null;
}

export function LocationRadiusBar({
  location,
  radiusKm,
  onChangeRadius,
  onChangeLocation,
  onRequestGps,
  gpsLoading,
  gpsError,
}: Props) {
  const [modalOpen, setModalOpen] = useState(false);
  const [cityQuery, setCityQuery] = useState("");
  const [geoResults, setGeoResults] = useState<GeoSearchResult[]>([]);
  const [searchingGeo, setSearchingGeo] = useState(false);

  useEffect(() => {
    if (!modalOpen) return;
    const trimmed = cityQuery.trim();
    if (!trimmed) {
      setGeoResults([]);
      return;
    }
    const timer = setTimeout(() => {
      setSearchingGeo(true);
      api
        .geoSearch(trimmed)
        .then((res) => setGeoResults(res.results))
        .catch(() => setGeoResults([]))
        .finally(() => setSearchingGeo(false));
    }, 220);
    return () => clearTimeout(timer);
  }, [cityQuery, modalOpen]);

  return (
    <>
      <section
        aria-label="מיקום ורדיוס חיפוש"
        className="sticky top-16 md:top-[72px] z-30 bg-white/95 backdrop-blur border border-slate-200 rounded-2xl shadow-sm p-3 sm:p-4 mb-4"
      >
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
          {/* Current Location & Switch Button */}
          <div className="flex items-center justify-between sm:justify-start gap-2.5 flex-wrap">
            <div className="flex items-center gap-2 text-base font-bold text-slate-800">
              <MapPin className="w-5 h-5 text-[#15803D] shrink-0" aria-hidden="true" />
              <span>ליד: {location.label}</span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                id="btn-change-location"
                onClick={() => setModalOpen(true)}
                className="min-h-[48px] px-3.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-sm sm:text-base font-semibold transition-colors"
              >
                החלף מיקום
              </button>
              <button
                type="button"
                id="btn-use-gps"
                onClick={onRequestGps}
                disabled={gpsLoading}
                className="min-h-[48px] px-3.5 rounded-xl bg-green-50 hover:bg-green-100 text-[#15803D] text-sm sm:text-base font-semibold flex items-center gap-1.5 transition-colors"
                title="השתמש במיקום הנוכחי שלי"
              >
                <LocateFixed className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span className="hidden sm:inline">
                  {gpsLoading ? "מאתר..." : "המיקום שלי"}
                </span>
              </button>
            </div>
          </div>

          {/* Radius Segmented Chips: 5 / 15 / 25 / All */}
          <div
            role="group"
            aria-label="רדיוס חיפוש"
            className="grid grid-cols-4 gap-1.5 sm:flex sm:items-center sm:gap-2"
          >
            {RADIUS_CHIPS.map((chip) => {
              const selected = radiusKm === chip.value;
              return (
                <button
                  key={chip.label}
                  type="button"
                  data-radius={chip.value === null ? "all" : String(chip.value)}
                  aria-pressed={selected}
                  onClick={() => onChangeRadius(chip.value)}
                  className={`min-h-[48px] px-3 sm:px-4 rounded-xl text-sm sm:text-base font-bold transition-all ${
                    selected
                      ? "bg-[#15803D] text-white shadow-sm"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  {chip.label}
                </button>
              );
            })}
          </div>
        </div>

        {gpsError && (
          <p className="mt-2 text-sm text-amber-700 font-medium">{gpsError}</p>
        )}
      </section>

      {/* Manual City / Address Selector Modal */}
      {modalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="location-modal-title"
          className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 id="location-modal-title" className="text-xl font-extrabold text-slate-900">
                בחירת מיקום לחיפוש
              </h2>
              <button
                type="button"
                aria-label="סגור"
                onClick={() => setModalOpen(false)}
                className="min-h-[48px] min-w-[48px] rounded-xl hover:bg-slate-100 flex items-center justify-center text-slate-600"
              >
                <X className="w-6 h-6" />
              </button>
            </div>

            <button
              type="button"
              onClick={() => {
                onRequestGps();
                setModalOpen(false);
              }}
              className="w-full min-h-[52px] rounded-xl bg-green-50 hover:bg-green-100 border border-green-200 text-[#15803D] font-bold text-base flex items-center justify-center gap-2 transition-colors"
            >
              <LocateFixed className="w-5 h-5" />
              <span>השתמש במיקום הנוכחי שלי (GPS)</span>
            </button>

            <div className="relative">
              <Search className="w-5 h-5 text-slate-400 absolute right-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                id="input-manual-city"
                value={cityQuery}
                onChange={(e) => setCityQuery(e.target.value)}
                placeholder="הקלידו שם עיר או כתובת (למשל: חיפה, ראשון לציון...)"
                autoFocus
                className="w-full min-h-[52px] pr-11 pl-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-base"
              />
            </div>

            <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 border border-slate-200 rounded-xl">
              {searchingGeo && (
                <div className="p-4 text-center text-slate-500 text-sm">מחפש יישובים...</div>
              )}
              {!searchingGeo && geoResults.length === 0 && cityQuery.trim() && (
                <div className="p-4 text-center text-slate-500 text-sm">
                  לא נמצאו תוצאות עבור &quot;{cityQuery}&quot;
                </div>
              )}
              {!searchingGeo &&
                geoResults.map((res, idx) => (
                  <button
                    key={`${res.label}-${idx}`}
                    type="button"
                    onClick={() => {
                      onChangeLocation({
                        lat: res.lat,
                        lng: res.lng,
                        label: res.city || res.label,
                        source: "manual",
                      });
                      setModalOpen(false);
                      setCityQuery("");
                    }}
                    className="w-full min-h-[52px] px-4 py-3 text-right hover:bg-green-50 flex items-center justify-between gap-2 transition-colors"
                  >
                    <div>
                      <div className="font-bold text-slate-900 text-base">{res.label}</div>
                      {res.address && res.address !== res.label && (
                        <div className="text-xs text-slate-500">{res.address}</div>
                      )}
                    </div>
                    <MapPin className="w-4 h-4 text-[#15803D] shrink-0" />
                  </button>
                ))}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
