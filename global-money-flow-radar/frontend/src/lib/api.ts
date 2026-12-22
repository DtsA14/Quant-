import type {
  AIBriefResponse,
  AIExtractResponse,
  AIProvider,
  AutoPipelineStatus,
  BaseCurrency,
  FlowReconciliationItem,
  HealthStatus,
  NewsFeedItem,
  RadarSnapshot,
  SbnBondResult,
  SnapshotHistoryItem,
} from "@/types/radar";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
export const WS_URL = process.env.NEXT_PUBLIC_WS_URL || "ws://localhost:8000/ws/live";

export async function fetchSnapshot(baseCurrency: BaseCurrency, forceRefresh = false): Promise<RadarSnapshot> {
  const url = `${API_BASE}/api/v1/snapshot?base_currency=${baseCurrency}&force_refresh=${forceRefresh}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`Gagal memuat snapshot (${res.status})`);
  return res.json();
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(`${API_BASE}/api/v1/health`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Health check gagal (${res.status})`);
  return res.json();
}

export async function fetchHistory(limit = 10): Promise<SnapshotHistoryItem[]> {
  const res = await fetch(`${API_BASE}/api/v1/history?limit=${limit}`, { cache: "no-store" });
  if (!res.ok) return [];
  return res.json();
}

export async function calculateBondMath(payload: {
  series_code: string;
  clean_price_pct: number;
  coupon_rate_pct: number;
  maturity_date: string;
  tax_rate: number;
  /** null = dihitung otomatis (Act/Act) oleh backend. */
  accrued_interest_pct: number | null;
  target_yield_bps: number;
  stop_yield_bps: number;
  horizon_months: number;
}): Promise<SbnBondResult> {
  const res = await fetch(`${API_BASE}/api/v1/bond-math`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Request gagal" }));
    const msg = Array.isArray(err.detail)
      ? err.detail.map((d: { msg?: string }) => d.msg).join(", ")
      : err.detail;
    throw new Error(msg || "Bond Math gagal dihitung");
  }
  return res.json();
}

export async function submitFlowOverride(
  payload: {
    ticker: string;
    flow_score: number;
    flow_20d_status: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
    fundamental_score?: number;
    note: string;
    source_url?: string;
    /** Hanya untuk sinkronisasi ulang data lama: tanggal asli penyimpanannya. */
    observed_at_utc?: string;
  },
  idToken?: string
): Promise<{ status: string }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/flows/override`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menyimpan flow override (${res.status})`);
  }
  return res.json();
}

export async function submitFundFlowEntry(
  payload: Omit<FlowReconciliationItem, "source_url"> & { source_url?: string },
  idToken?: string
): Promise<{ status: string }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/fund-flows`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menyimpan entri fund flow (${res.status})`);
  }
  return res.json();
}

export async function fetchNewsFeed(
  topic: "all" | "global" | "indonesia" | "commodities" | "crypto" = "all",
  q?: string
): Promise<{ topic: string; count: number; items: NewsFeedItem[] }> {
  const params = new URLSearchParams({ topic });
  if (q && q.trim()) params.set("q", q.trim());
  const res = await fetch(`${API_BASE}/api/v1/news/feed?${params.toString()}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Gagal memuat RSS news feed (${res.status})`);
  return res.json();
}

export async function runAIExtract(
  payload: {
    provider: AIProvider;
    model: string;
    target_type: "both" | "flow_override" | "fund_flow";
    text?: string;
    query?: string;
    urls?: string[];
    enable_web_search: boolean;
  },
  aiApiKey: string,
  idToken?: string
): Promise<AIExtractResponse> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-AI-Api-Key": aiApiKey.trim(),
  };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/extract`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `AI Extract gagal (${res.status})`);
  }
  return res.json();
}

export async function runAIBrief(
  payload: {
    provider: AIProvider;
    model: string;
    base_currency: BaseCurrency;
    focus_note?: string;
  },
  aiApiKey: string,
  idToken?: string
): Promise<AIBriefResponse> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-AI-Api-Key": aiApiKey.trim(),
  };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/brief`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `AI Executive Brief gagal (${res.status})`);
  }
  return res.json();
}

export async function fetchAutoPipelineStatus(): Promise<AutoPipelineStatus> {
  const res = await fetch(`${API_BASE}/api/v1/ai/auto-status`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Gagal memuat status auto-pipeline (${res.status})`);
  return res.json();
}

export async function triggerAutoPipeline(
  payload: {
    provider: AIProvider;
    model: string;
    base_currency: BaseCurrency;
    mode: "daily" | "weekly" | "full";
    enable_web_search: boolean;
  },
  aiApiKey: string,
  idToken?: string
): Promise<{ status: string; auto_applied_count: number; quarantine_count: number; rejected_count: number }> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-AI-Api-Key": aiApiKey.trim(),
  };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/auto-pipeline`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Auto-pipeline gagal (${res.status})`);
  }
  return res.json();
}

export async function resolveQuarantineItem(
  itemId: string,
  action: "approve" | "dismiss",
  idToken?: string
): Promise<{ status: string; quarantine_remaining: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/quarantine/${encodeURIComponent(itemId)}/resolve`, {
    method: "POST",
    headers,
    body: JSON.stringify({ action }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal memproses item karantina (${res.status})`);
  }
  return res.json();
}

export async function clearAllQuarantine(idToken?: string): Promise<{ status: string; cleared_count: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/quarantine/clear`, {
    method: "POST",
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal membersihkan antrean karantina (${res.status})`);
  }
  return res.json();
}

export async function approveRecommendedQuarantine(
  idToken?: string
): Promise<{ status: string; approved_count: number; quarantine_remaining: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/quarantine/approve-recommended`, {
    method: "POST",
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menyetujui item rekomendasi (${res.status})`);
  }
  return res.json();
}

export async function runQuarantineCrossCheck(
  payload: { provider: AIProvider; model: string },
  apiKey: string,
  idToken?: string
): Promise<{
  status: string;
  checked: number;
  promoted: number;
  auto_rejected: number;
  quarantine_remaining: number;
}> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-AI-Api-Key": apiKey,
  };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/quarantine/crosscheck`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menjalankan Lapisan C Cross-Check (${res.status})`);
  }
  return res.json();
}

export async function addCustomBeiTicker(
  payload: {
    ticker: string;
    category?: "AUTO" | "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO";
    name?: string;
    reason?: string;
    source_url?: string | null;
  },
  idToken?: string
): Promise<{ status: string; custom_universe_count: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/universe/custom`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menambahkan aset (${res.status})`);
  }
  return res.json();
}

export async function removeCustomBeiTicker(
  ticker: string,
  idToken?: string
): Promise<{ status: string; ticker: string; custom_universe_count: number }> {
  const headers: Record<string, string> = {};
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/universe/custom/${encodeURIComponent(ticker)}`, {
    method: "DELETE",
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menghapus aset custom (${res.status})`);
  }
  return res.json();
}

export async function dismissBeiSuggestion(
  ticker: string,
  idToken?: string
): Promise<{ status: string; ticker: string; suggestions_remaining: number }> {
  const headers: Record<string, string> = {};
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/ai/suggestions/${encodeURIComponent(ticker)}/dismiss`, {
    method: "POST",
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal mengabaikan saran aset (${res.status})`);
  }
  return res.json();
}

export async function fetchVapidPublicKey(): Promise<{ configured: boolean; public_key: string }> {
  const res = await fetch(`${API_BASE}/api/v1/push/vapid-key`, { cache: "no-store" });
  if (!res.ok) return { configured: false, public_key: "" };
  return res.json();
}

export async function subscribeWebPush(
  payload: { endpoint: string; keys: { p256dh: string; auth: string }; user_agent?: string },
  idToken?: string
): Promise<{ status: string; active_devices: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/push/subscribe`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal mendaftarkan Push Notifikasi (${res.status})`);
  }
  return res.json();
}

export async function unsubscribeWebPush(
  endpoint: string,
  idToken?: string
): Promise<{ status: string; active_devices: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/push/subscribe`, {
    method: "DELETE",
    headers,
    body: JSON.stringify({ endpoint }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal menonaktifkan Push Notifikasi (${res.status})`);
  }
  return res.json();
}

export async function sendTestWebPush(
  idToken?: string
): Promise<{ status: string; sent: number; failed: number; active_devices: number }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (idToken) headers.Authorization = `Bearer ${idToken}`;
  const res = await fetch(`${API_BASE}/api/v1/push/test`, {
    method: "POST",
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `Gagal mengirim tes notifikasi (${res.status})`);
  }
  return res.json();
}
