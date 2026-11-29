"use client";

import { useLocation } from "@/hooks/useLocation";
import { LocationRadiusBar } from "@/components/LocationRadiusBar";
import { BranchPromotionsView } from "@/components/BranchPromotionsView";

export default function PromotionsPage() {
  const {
    location,
    radiusKm,
    setLocation,
    setRadiusKm,
    requestGps,
    gpsLoading,
    gpsError,
  } = useLocation();

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900">
          מבצעים חמים לפי סניף
        </h1>
        <p className="text-base text-slate-600">
          גלו באילו סניפים באזור יש היום את המבצעים הכי שווים, או חפשו מבצעים בסניף מסוים
        </p>
      </div>

      <LocationRadiusBar
        location={location}
        radiusKm={radiusKm}
        onChangeRadius={setRadiusKm}
        onChangeLocation={setLocation}
        onRequestGps={requestGps}
        gpsLoading={gpsLoading}
        gpsError={gpsError}
      />

      <BranchPromotionsView location={location} radiusKm={radiusKm} />
    </div>
  );
}
