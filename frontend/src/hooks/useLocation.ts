"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export interface UserLocation {
  lat: number | null;
  lng: number | null;
  label: string;
  source: "gps" | "manual" | "home" | "default";
}

export type RadiusOption = 5 | 15 | 25 | null;

const LOC_STORAGE_KEY = "smpt_user_location_v1";
const RADIUS_STORAGE_KEY = "smpt_user_radius_v1";

const DEFAULT_LOCATION: UserLocation = {
  lat: 32.0853,
  lng: 34.7818,
  label: "תל אביב-יפו",
  source: "default",
};

export function useLocation() {
  const [location, setLocationState] = useState<UserLocation>(DEFAULT_LOCATION);
  const [radiusKm, setRadiusState] = useState<RadiusOption>(15);
  const [gpsLoading, setGpsLoading] = useState(false);
  const [gpsError, setGpsError] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    let loadedFromStorage = false;
    try {
      const rawLoc = localStorage.getItem(LOC_STORAGE_KEY);
      if (rawLoc) {
        const parsed = JSON.parse(rawLoc) as UserLocation;
        if (typeof parsed.lat === "number" && typeof parsed.lng === "number") {
          setLocationState(parsed);
          loadedFromStorage = true;
        }
      }
      const rawRad = localStorage.getItem(RADIUS_STORAGE_KEY);
      if (rawRad !== null) {
        if (rawRad === "all") {
          setRadiusState(null);
        } else {
          const num = Number(rawRad);
          if (num === 5 || num === 15 || num === 25) {
            setRadiusState(num);
          }
        }
      }
    } catch {
      // ignore storage errors
    }

    if (!loadedFromStorage) {
      api
        .getSettings()
        .then((s) => {
          if (typeof s.home_lat === "number" && typeof s.home_lng === "number") {
            const homeLoc: UserLocation = {
              lat: s.home_lat,
              lng: s.home_lng,
              label: s.home_address || "כתובת הבית",
              source: "home",
            };
            setLocationState(homeLoc);
          }
        })
        .catch(() => {
          // keep default Tel Aviv
        });
    }
    setHydrated(true);
  }, []);

  const setLocation = useCallback((loc: UserLocation) => {
    setLocationState(loc);
    setGpsError(null);
    try {
      localStorage.setItem(LOC_STORAGE_KEY, JSON.stringify(loc));
    } catch {
      // ignore
    }
  }, []);

  const setRadiusKm = useCallback((radius: RadiusOption) => {
    setRadiusState(radius);
    try {
      localStorage.setItem(RADIUS_STORAGE_KEY, radius === null ? "all" : String(radius));
    } catch {
      // ignore
    }
  }, []);

  const requestGps = useCallback(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsError("הדפדפן לא תומך בזיהוי מיקום אוטומטי — בחרו עיר ידנית.");
      return;
    }
    setGpsLoading(true);
    setGpsError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGpsLoading(false);
        setLocation({
          lat: Number(pos.coords.latitude.toFixed(5)),
          lng: Number(pos.coords.longitude.toFixed(5)),
          label: "מיקום GPS פעיל",
          source: "gps",
        });
      },
      () => {
        setGpsLoading(false);
        setGpsError("לא התקבלה הרשאת מיקום — אפשר לבחור עיר ידנית בלחיצה.");
      },
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 }
    );
  }, [setLocation]);

  return {
    location,
    radiusKm,
    setLocation,
    setRadiusKm,
    requestGps,
    gpsLoading,
    gpsError,
    hydrated,
  };
}
