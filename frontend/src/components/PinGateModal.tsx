"use client";

import { useEffect, useState } from "react";
import { Lock } from "lucide-react";
import { api, PIN_REQUIRED_EVENT } from "@/lib/api";

export function PinGateModal() {
  const [open, setOpen] = useState(false);
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    api
      .getHealth()
      .then((h) => {
        if (h.pin_required && !h.pin_authenticated) {
          setOpen(true);
        }
      })
      .catch(() => {
        // ignore
      });

    const onPinRequired = () => setOpen(true);
    window.addEventListener(PIN_REQUIRED_EVENT, onPinRequired);
    return () => window.removeEventListener(PIN_REQUIRED_EVENT, onPinRequired);
  }, []);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pin.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.verifyPin(pin.trim());
      setOpen(false);
      setPin("");
      window.location.reload();
    } catch {
      setError("קוד שגוי — נסו שוב");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="pin-modal-title"
      className="fixed inset-0 z-[100] bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-md bg-white rounded-2xl shadow-2xl border border-slate-200 p-6 space-y-5"
      >
        <div className="flex items-center gap-3">
          <span className="w-12 h-12 rounded-xl bg-green-100 text-[#15803D] flex items-center justify-center">
            <Lock className="w-6 h-6" />
          </span>
          <div>
            <h2 id="pin-modal-title" className="text-xl font-extrabold text-slate-900">
              כניסה משפחתית
            </h2>
            <p className="text-sm text-slate-600">
              הזינו את הקוד המשפחתי פעם אחת כדי לגשת לנתונים
            </p>
          </div>
        </div>

        <input
          type="password"
          inputMode="numeric"
          value={pin}
          onChange={(e) => setPin(e.target.value)}
          placeholder="קוד גישה משפחתי..."
          autoFocus
          className="w-full min-h-[52px] px-4 rounded-xl border-2 border-slate-300 focus:border-[#15803D] focus:outline-none text-lg"
        />

        {error && (
          <p className="text-red-600 text-sm font-semibold">{error}</p>
        )}

        <button
          type="submit"
          disabled={submitting || !pin.trim()}
          className="w-full min-h-[52px] rounded-xl bg-[#15803D] hover:bg-[#166534] disabled:opacity-50 text-white text-lg font-bold transition-colors"
        >
          {submitting ? "מאמת..." : "כניסה"}
        </button>
      </form>
    </div>
  );
}
