import type { OptimizeResponse } from "./api";

export function formatWhatsAppShoppingPlan(plan: OptimizeResponse): string {
  const lines: string[] = [];
  lines.push("🛒 *תכנית קניות חכמה — סופר-חכם*");
  lines.push(
    `סה"כ לתשלום: *₪${plan.total_cost.toFixed(2)}* ב-${plan.stores_used} סניפים`
  );
  if (plan.savings_nis > 0) {
    lines.push(
      `💰 חיסכון של *₪${plan.savings_nis.toFixed(2)}* (${plan.savings_pct}%) לעומת קנייה בסניף אחד!`
    );
  }
  lines.push("");

  plan.plan_by_store.forEach((store, idx) => {
    const star = store.is_favorite ? "⭐ " : "";
    const addr = [store.address, store.city].filter(Boolean).join(", ");
    lines.push(
      `*${idx + 1}. ${star}${store.chain_name} — ${store.store_name}* (₪${store.subtotal.toFixed(2)})`
    );
    if (addr) {
      lines.push(`📍 ${addr}`);
    }
    store.items.forEach((item) => {
      const qtyStr = Number.isInteger(item.quantity)
        ? `${item.quantity} יח'`
        : `${item.quantity}`;
      const promoTag = item.applied_promo
        ? ` [מבצע: ${item.applied_promo.description}]`
        : "";
      lines.push(
        `  ☐ ${item.label} × ${qtyStr} — ₪${item.effective_total.toFixed(2)}${promoTag}`
      );
    });
    lines.push("");
  });

  if (plan.missing_items.length > 0) {
    lines.push("⚠️ *מוצרים שלא נמצאו בסניפים שנבחרו:*");
    plan.missing_items.forEach((m) => {
      lines.push(`  • ${m.label} (× ${m.quantity})`);
    });
  }

  return lines.join("\n").trim();
}

export function buildWhatsAppUrl(text: string): string {
  return `https://wa.me/?text=${encodeURIComponent(text)}`;
}
