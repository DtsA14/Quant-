/**
 * Human-friendly Indonesian financial formatting & label mappers.
 * Keeps developer enums, raw ISO timestamps, and backend keys out of investor-facing UI.
 */

const ID_MONTHS_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "Mei",
  "Jun",
  "Jul",
  "Agu",
  "Sep",
  "Okt",
  "Nov",
  "Des",
];

export function formatWibTime(iso?: string | null): string {
  if (!iso) return "Belum diperbarui";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  // Convert to WIB (UTC+7) deterministically across SSR & client
  const wib = new Date(d.getTime() + 7 * 60 * 60 * 1000);
  const day = wib.getUTCDate();
  const mon = ID_MONTHS_SHORT[wib.getUTCMonth()] || "";
  const hh = String(wib.getUTCHours()).padStart(2, "0");
  const mm = String(wib.getUTCMinutes()).padStart(2, "0");
  return `${day} ${mon}, ${hh}:${mm} WIB`;
}

export function formatShortDate(dateStr?: string | null): string {
  if (!dateStr) return "-";
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return dateStr;
  return `${d.getUTCDate()} ${ID_MONTHS_SHORT[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

export function formatUsdBillions(val?: number | null): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (val < 0) return `-$${abs}B`;
  if (val > 0) return `+$${abs}B`;
  return `$0.00B`;
}

export function formatIdrBillions(val?: number | null, showUnit = true): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("id-ID", { maximumFractionDigits: 1 });
  const sign = val < 0 ? "-" : val > 0 ? "+" : "";
  return showUnit ? `${sign}Rp ${abs} M` : `${sign}${abs}`;
}

export function formatIdrTrillions(val?: number | null): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("id-ID", { maximumFractionDigits: 2 });
  const sign = val < 0 ? "-" : val > 0 ? "+" : "";
  return `${sign}Rp ${abs} T`;
}

export function formatPrice(price?: number | null, currency = "USD"): string {
  if (price == null || Number.isNaN(price)) return "N/A";
  if (currency === "IDR") {
    return `Rp ${Math.round(price).toLocaleString("id-ID")}`;
  }
  const decimals = price < 10 ? 3 : 2;
  return `$${price.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`;
}

export function formatBucketLabel(bucket: string): string {
  const map: Record<string, string> = {
    CAPITAL_PRESERVATION: "Preservasi Modal",
    EARLY_CAPITAL_ROTATION: "Rotasi Awal",
    INDONESIA_ROTATION: "Saham Indonesia",
    SPECULATIVE_ASYMMETRIC: "Aset Spekulatif",
  };
  return map[bucket] || bucket.replace(/_/g, " ");
}

export function formatVerdictLabel(verdict: string): string {
  const v = (verdict || "").toUpperCase();
  if (v.includes("PRESERVATION")) return "Beli · Preservasi";
  if (v.includes("STAGED")) return "Beli Bertahap";
  if (v.includes("PULLBACK")) return "Beli · Pullback";
  if (v.startsWith("BUY")) return "Kandidat Beli";
  if (v.startsWith("WATCH")) return "Pantau";
  if (v.includes("STALE")) return "Data Tertunda";
  return "Tunggu";
}

export function formatFlowStatusLabel(status: string): string {
  const s = (status || "").toUpperCase();
  if (s === "POSITIVE") return "Arus Masuk";
  if (s === "NEGATIVE") return "Arus Keluar";
  return "Netral";
}

export function formatConfidenceLabel(conf: string): string {
  const c = (conf || "").toUpperCase();
  if (c === "HIGH") return "Tinggi";
  if (c === "MEDIUM") return "Menengah";
  if (c === "LOW") return "Rendah";
  return conf;
}

export function formatAlertTypeLabel(triggerType: string): string {
  const t = (triggerType || "").toUpperCase();
  if (t.includes("INVALIDATION") || t.includes("STOP")) return "Mendekati Batas Stop";
  if (t.includes("PULLBACK")) return "Area Beli Pullback";
  if (t.includes("BREAKOUT")) return "Area Breakout";
  return triggerType.replace(/_/g, " ");
}

export function formatMacroMetricLabel(metricId: string): string {
  const map: Record<string, string> = {
    ust_10y: "Yield Obligasi AS 10 Thn",
    ust_2y: "Yield Obligasi AS 2 Thn",
    ust_3m: "Yield US T-Bill 3 Bln",
    ust_30y: "Yield Obligasi AS 30 Thn",
    curve_10y_2y: "Selisih Kurva 10Y–2Y",
    sofr: "Suku Bunga SOFR",
    effr: "Suku Bunga Fed (EFFR)",
    sofr_effr_spread_bps: "Spread SOFR–EFFR",
    sofr_iorb_spread_bps: "Spread SOFR–IORB",
    on_rrp: "Reverse Repo The Fed (RRP)",
    ofr_fsi: "Indeks Stres Pasar (OFR)",
    ofr_credit: "Stres Kredit Global",
    ofr_funding: "Stres Pendanaan Global",
    ofr_volatility: "Stres Volatilitas",
    ofr_em: "Stres Pasar Berkembang",
    dxy: "Indeks Dolar AS (DXY)",
    usdidr: "Kurs USD / IDR",
    us_mmf_ici: "Total Dana Pasar Uang AS",
    stablecoin_mcap: "Kapitalisasi Stablecoin Global",
    global_stablecoin_mcap: "Kapitalisasi Stablecoin Global",
  };
  return map[metricId.toLowerCase()] || metricId.replace(/_/g, " ");
}

export function formatProviderShort(provider: string): string {
  const map: Record<string, string> = {
    US_TREASURY: "US Treasury",
    US_TREASURY_DERIVED: "US Treasury",
    NY_FED: "NY Fed",
    NY_FED_DERIVED: "NY Fed",
    OFR_TREASURY: "OFR Treasury",
    FRED: "FRED",
    FRED_DERIVED: "FRED",
    "ICE/YAHOO": "ICE / Pasar",
    "BI/YAHOO": "Bank Indonesia",
    DefiLlama: "DefiLlama",
    ICI: "ICI Resmi",
  };
  return map[provider] || provider.replace(/_/g, " ");
}

export function formatUnitClean(value: number | null, unit: string): string {
  if (value == null) return "N/A";
  const u = (unit || "").toUpperCase();
  if (u === "PERCENT") return `${value.toFixed(2)}%`;
  if (u === "BPS") return `${value} bps`;
  if (u === "USD_BILLION") return `$${value.toLocaleString("en-US", { maximumFractionDigits: 2 })}B`;
  if (u === "IDR") return `Rp ${Math.round(value).toLocaleString("id-ID")}`;
  return value.toLocaleString("en-US", { maximumFractionDigits: 3 });
}

export function formatSourceTierLabel(tier: string): string {
  if (tier === "TIER_1") return "Sumber Resmi";
  if (tier === "TIER_2") return "Media Kredibel";
  if (tier === "TIER_3") return "Sumber Sekunder";
  return tier;
}

export function formatNotifLabel(status: string): string {
  const s = (status || "").toUpperCase();
  if (s === "GRANTED") return "Notifikasi Aktif";
  if (s === "DENIED") return "Notifikasi Diblokir";
  return "Aktifkan Notifikasi";
}
