/**
 * Typed same-origin API client targeting /api/* (routed to FastAPI backend on Vercel & locally).
 * SECURITY: Never embeds any secret keys or NEXT_PUBLIC_ credentials.
 */

export interface HealthStats {
  chains: number;
  stores: number;
  products: number;
  store_prices: number;
  active_promos: number;
}

export interface HealthResponse {
  status: string;
  db_connected: boolean;
  pin_required: boolean;
  pin_authenticated: boolean;
  stats: HealthStats;
  last_synced_at: string | null;
}

export interface ProductSuggestion {
  item_code: string;
  canonical_name: string;
  manufacturer: string | null;
  quantity: number | null;
  unit_of_measure: string | null;
  is_weighted: boolean;
  image_url?: string | null;
  min_price: number | null;
  max_price: number | null;
  store_count: number;
}

export interface ProductImageResponse {
  item_code: string;
  image_url: string | null;
  fallback_urls: string[];
  source: "open_food_facts" | "cdn_fallback" | "none";
  checked: boolean;
}

export interface PromoSummary {
  promotion_id: string;
  description: string;
  tip: string | null;
  min_qty: number | null;
  max_qty: number | null;
  discounted_price: number | null;
  discount_rate: number | null;
  club_only: boolean;
  end_date: string | null;
}

export interface ProductSearchResultItem {
  store_db_id: number;
  chain_id: string;
  chain_name: string;
  store_name: string;
  city: string | null;
  address: string | null;
  lat: number | null;
  lng: number | null;
  distance_km: number | null;
  item_code: string;
  item_name: string;
  image_url?: string | null;
  regular_price: number;
  effective_price: number;
  unit_price: number | null;
  applied_promo: PromoSummary | null;
  available_promos: PromoSummary[];
  updated_at: string | null;
  is_favorite: boolean;
  favorite_promoted: boolean;
  favorite_diff_nis: number | null;
  is_cheapest: boolean;
}

export interface FavoriteShortcut {
  store_db_id: number;
  chain_name: string;
  store_name: string;
  effective_price: number;
  index: number;
}

export interface ProductSearchResponse {
  query: string;
  matched_product: {
    item_code: string;
    canonical_name: string;
    manufacturer: string | null;
    quantity: number | null;
    unit_of_measure: string | null;
    is_weighted: boolean;
  } | null;
  cheapest_price: number | null;
  favorite_priority_applied: boolean;
  favorite_item_tolerance_nis: number;
  favorite_shortcut: FavoriteShortcut | null;
  results: ProductSearchResultItem[];
}

export interface BranchPromoItem {
  promotion_id: string;
  item_code: string;
  product_name: string;
  regular_price: number;
  promo_unit_price: number;
  discount_pct: number;
  savings_nis: number;
  description: string;
  min_qty: number | null;
  max_qty?: number | null;
  club_only: boolean;
  start_date?: string | null;
  end_date: string | null;
}

export interface TopPromoBranch {
  store_db_id: number;
  chain_id: string;
  chain_name: string;
  store_name: string;
  city: string | null;
  address: string | null;
  lat: number | null;
  lng: number | null;
  distance_km: number | null;
  is_favorite: boolean;
  promo_score: number;
  hot_promos_count: number;
  avg_discount_pct: number;
  top_promos: BranchPromoItem[];
}

export interface BranchPromotionsResponse {
  store: {
    store_db_id: number;
    chain_name: string;
    store_name: string;
    city: string | null;
    address: string | null;
    is_favorite: boolean;
    is_blacklisted: boolean;
  };
  total: number;
  promotions: BranchPromoItem[];
}

export interface StoreSearchItem {
  store_db_id: number;
  chain_id: string;
  chain_name: string;
  sub_chain_id: string;
  store_id: string;
  name: string;
  city: string | null;
  address: string | null;
  lat: number | null;
  lng: number | null;
  distance_km: number | null;
  preference_status: "favorite" | "blacklisted" | "normal";
}

export interface StorePreferenceEntry {
  store_db_id: number | null;
  chain_id: string;
  chain_name: string;
  sub_chain_id: string;
  store_id: string;
  name: string;
  city: string | null;
  address: string | null;
  note: string | null;
  updated_at: string | null;
}

export interface StorePreferencesResponse {
  favorites: StorePreferenceEntry[];
  blacklisted: StorePreferenceEntry[];
}

export interface ShoppingListItem {
  id: number;
  label: string;
  match_type: "barcode" | "query";
  item_code: string | null;
  search_query: string | null;
  category: string;
  quantity: number;
  is_selected: boolean;
  sort_order: number;
  created_at: string | null;
}

export interface ShoppingListResponse {
  items: ShoppingListItem[];
  selected_count: number;
  total_count: number;
}

export interface PlanStoreItem {
  list_item_id: number;
  label: string;
  matched_item_code: string;
  matched_name: string;
  quantity: number;
  regular_total: number;
  effective_total: number;
  effective_unit_price: number;
  applied_promo: PromoSummary | null;
  available_promos: PromoSummary[];
}

export interface PlanStoreCard {
  store_db_id: number;
  chain_name: string;
  store_name: string;
  city: string | null;
  address: string | null;
  lat: number | null;
  lng: number | null;
  distance_km: number | null;
  is_favorite: boolean;
  favorite_diff_nis: number | null;
  favorite_diff_note: string | null;
  subtotal: number;
  items: PlanStoreItem[];
}

export interface MissingListItem {
  list_item_id: number;
  label: string;
  match_type: string;
  quantity: number;
}

export interface OptimizeResponse {
  total_cost: number;
  stores_used: number;
  items_requested: number;
  items_found: number;
  single_best_store_total: number | null;
  single_best_store_name: string | null;
  savings_nis: number;
  savings_pct: number;
  favorite_priority_applied: boolean;
  plan_by_store: PlanStoreCard[];
  missing_items: MissingListItem[];
}

export interface ChainInfo {
  id: number;
  chain_id: string | null;
  scraper_key: string;
  name_he: string;
  enabled: boolean;
  last_synced_at: string | null;
  last_error: string | null;
  stores_count: number;
  cloud_unavailable?: boolean;
  unavailable_reason?: string | null;
  is_cerberus?: boolean;
}

export interface AppSettings {
  home_lat: number | null;
  home_lng: number | null;
  home_address: string;
  sync_radius_km: number;
  auto_sync_enabled: boolean;
  favorite_priority_enabled: boolean;
  favorite_item_tolerance_nis: number;
  favorite_basket_tolerance_nis: number;
  geocoded_address?: string;
}

export interface GeoSearchResult {
  label: string;
  city: string;
  address: string;
  lat: number;
  lng: number;
  source: "local_cities" | "nominatim" | "google";
}

export interface SyncChainLog {
  chain_id?: number | null;
  scraper_key: string;
  name_he: string;
  status: "pending" | "running" | "completed" | "failed";
  stores_synced: number;
  prices_upserted: number;
  promos_upserted: number;
  error_message: string | null;
  duration_ms: number | null;
  updated_at: string | null;
  used_delta?: boolean;
  cloud_unavailable?: boolean;
  unavailable_reason?: string | null;
  is_cerberus?: boolean;
}

export interface SyncStatusResponse {
  latest_run: {
    id: number;
    mode: string;
    status: string;
    started_at: string | null;
    finished_at: string | null;
    chains_total: number;
    chains_done: number;
    stores_count: number;
    prices_count: number;
    promos_count: number;
  } | null;
  chain_logs: SyncChainLog[];
  db_stats: {
    chains_enabled: number;
    stores: number;
    products: number;
    store_prices: number;
    active_promos: number;
  };
}

export interface SyncInitResponse {
  run_id: number;
  mode: string;
  status: string;
  chains: Array<{ id: number; scraper_key: string; name_he: string; is_cerberus?: boolean }>;
}

export interface SyncChainResult {
  run_id: number;
  scraper_key: string;
  status: "completed" | "failed";
  stores_synced: number;
  prices_upserted: number;
  promos_upserted: number;
  duration_ms: number;
  error_message: string | null;
  used_delta?: boolean;
}

export interface SyncCompleteResponse {
  run_id: number;
  status: string;
  chains_total: number;
  chains_done: number;
  stores_count: number;
  prices_count: number;
  promos_count: number;
  expired_promos_pruned: number;
  finished_at: string | null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const PIN_REQUIRED_EVENT = "smpt:pin-required";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });

  if (res.status === 401 && path !== "/api/auth/pin") {
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent(PIN_REQUIRED_EVENT));
    }
    throw new ApiError(401, "נדרש קוד גישה משפחתי");
  }

  if (!res.ok) {
    let detail = `שגיאת שרת (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const str = sp.toString();
  return str ? `?${str}` : "";
}

export const api = {
  getHealth: () => apiFetch<HealthResponse>("/api/health"),

  verifyPin: (pin: string) =>
    apiFetch<{ authenticated: boolean; pin_required: boolean }>("/api/auth/pin", {
      method: "POST",
      body: JSON.stringify({ pin }),
    }),

  geoSearch: (q: string) =>
    apiFetch<{ results: GeoSearchResult[] }>(`/api/geo/search${qs({ q })}`),

  suggestProducts: (q: string, limit = 10) =>
    apiFetch<{ suggestions: ProductSuggestion[] }>(`/api/products/suggest${qs({ q, limit })}`),

  getProductImage: (itemCode: string) =>
    apiFetch<ProductImageResponse>(`/api/products/${encodeURIComponent(itemCode)}/image`),

  searchProducts: (params: {
    q?: string;
    item_code?: string;
    lat?: number | null;
    lng?: number | null;
    radius_km?: number | null;
    include_club?: boolean;
    prioritize_favorites?: boolean;
  }) => apiFetch<ProductSearchResponse>(`/api/products/search${qs(params)}`),

  getTopPromoBranches: (params: {
    lat?: number | null;
    lng?: number | null;
    radius_km?: number | null;
    include_club?: boolean;
  }) => apiFetch<{ branches: TopPromoBranch[] }>(`/api/promotions/top-branches${qs(params)}`),

  getBranchPromotions: (
    storeDbId: number,
    params: { q?: string; sort?: "discount_pct" | "savings_nis" | "price"; include_club?: boolean } = {}
  ) => apiFetch<BranchPromotionsResponse>(`/api/promotions/branch/${storeDbId}${qs(params)}`),

  searchStores: (params: {
    q?: string;
    lat?: number | null;
    lng?: number | null;
    radius_km?: number | null;
    include_blacklisted?: boolean;
  }) => apiFetch<{ stores: StoreSearchItem[] }>(`/api/stores/search${qs(params)}`),

  getStorePreferences: () => apiFetch<StorePreferencesResponse>("/api/stores/preferences"),

  setStorePreference: (
    storeDbId: number,
    status: "favorite" | "blacklisted" | "normal",
    note?: string | null
  ) =>
    apiFetch<{ store_db_id: number; status: string; note: string | null; updated_at: string | null }>(
      `/api/stores/${storeDbId}/preference`,
      {
        method: "PUT",
        body: JSON.stringify({ status, note: note ?? null }),
      }
    ),

  getShoppingList: () => apiFetch<ShoppingListResponse>("/api/shopping-list"),

  addShoppingListItem: (item: {
    label: string;
    match_type: "barcode" | "query";
    item_code?: string | null;
    search_query?: string | null;
    category?: string;
    quantity?: number;
    is_selected?: boolean;
  }) =>
    apiFetch<ShoppingListItem>("/api/shopping-list/items", {
      method: "POST",
      body: JSON.stringify(item),
    }),

  updateShoppingListItem: (
    id: number,
    patch: Partial<{
      label: string;
      category: string;
      quantity: number;
      is_selected: boolean;
      sort_order: number;
    }>
  ) =>
    apiFetch<ShoppingListItem>(`/api/shopping-list/items/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  bulkToggleShoppingList: (is_selected: boolean, item_ids?: number[]) =>
    apiFetch<{ updated_count: number; is_selected: boolean }>("/api/shopping-list/bulk-toggle", {
      method: "POST",
      body: JSON.stringify({ is_selected, item_ids }),
    }),

  deleteShoppingListItem: (id: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/shopping-list/items/${id}`, {
      method: "DELETE",
    }),

  optimizeShoppingList: (body: {
    lat?: number | null;
    lng?: number | null;
    radius_km?: number | null;
    max_stores?: number | null;
    include_club?: boolean;
  }) =>
    apiFetch<OptimizeResponse>("/api/shopping-list/optimize", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getChains: () => apiFetch<{ chains: ChainInfo[] }>("/api/chains"),

  toggleChain: (id: number, enabled: boolean) =>
    apiFetch<ChainInfo>(`/api/chains/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),

  getSettings: () => apiFetch<AppSettings>("/api/settings"),

  updateSettings: (patch: Partial<AppSettings>) =>
    apiFetch<AppSettings>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    }),

  getSyncStatus: () => apiFetch<SyncStatusResponse>("/api/sync/status"),

  syncInit: (mode: "smart_radius" | "full" | "hourly_delta" = "smart_radius", chain_ids?: number[]) =>
    apiFetch<SyncInitResponse>("/api/sync/init", {
      method: "POST",
      body: JSON.stringify({ mode, chain_ids }),
    }),

  syncChain: (runId: number, scraperKey: string) =>
    apiFetch<SyncChainResult>(`/api/sync/runs/${runId}/chain/${encodeURIComponent(scraperKey)}`, {
      method: "POST",
      body: JSON.stringify({}),
    }),

  syncComplete: (runId: number) =>
    apiFetch<SyncCompleteResponse>(`/api/sync/runs/${runId}/complete`, {
      method: "POST",
    }),
};

export function formatNis(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `₪${value.toFixed(2)}`;
}

export function formatRelativeDate(iso: string | null | undefined): string {
  if (!iso) return "טרם עודכן";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "טרם עודכן";
  return d.toLocaleString("he-IL", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function wazeUrl(lat: number, lng: number): string {
  return `https://waze.com/ul?ll=${lat},${lng}&navigate=yes`;
}

export function googleMapsUrl(lat: number, lng: number): string {
  return `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}`;
}
