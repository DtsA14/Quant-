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

export function cleanTicker(ticker?: string | null): string {
  if (!ticker) return "";
  if (ticker.toUpperCase() === "RDPU_IDR") return "RDPU IDR";
  return ticker.replace(/\.JK$/i, "").replace(/_/g, " ");
}

export function isIndonesianInstrument(inst: {
  ticker: string;
  currency?: string;
  bucket?: string;
}): boolean {
  const tk = (inst.ticker || "").toUpperCase();
  return (
    tk.endsWith(".JK") ||
    tk === "RDPU_IDR" ||
    (inst.currency || "").toUpperCase() === "IDR" ||
    inst.bucket === "INDONESIA_ROTATION"
  );
}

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

export function formatIdNumber(val?: number | null, maxDecimals = 2, minDecimals = 0): string {
  if (val == null || Number.isNaN(val)) return "-";
  return val.toLocaleString("id-ID", {
    minimumFractionDigits: minDecimals,
    maximumFractionDigits: maxDecimals,
  });
}

export function formatPctId(val?: number | null, signed = false, decimals = 2): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("id-ID", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  const sign = val < 0 ? "-" : signed && val > 0 ? "+" : "";
  return `${sign}${abs}%`;
}

export function formatUsdBillions(val?: number | null): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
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

export function formatIdrTrillions(val?: number | null, showRp = true): string {
  if (val == null || Number.isNaN(val)) return "-";
  const abs = Math.abs(val).toLocaleString("id-ID", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const sign = val < 0 ? "-" : val > 0 ? "+" : "";
  return showRp ? `${sign}Rp ${abs} T` : `${sign}${abs} T`;
}

export function formatPrice(price?: number | null, currency = "USD"): string {
  if (price == null || Number.isNaN(price)) return "N/A";
  if (currency === "IDR") {
    return `Rp ${Math.round(price).toLocaleString("id-ID")}`;
  }
  const decimals = price < 10 ? 3 : 2;
  return `$${price.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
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

export function verdictBadgeClass(verdict: string): string {
  if (verdict.startsWith("BUY")) return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  if (verdict.startsWith("WATCH")) return "bg-sky-500/15 text-sky-300 border-sky-500/30";
  return "bg-rose-500/15 text-rose-300 border-rose-500/30";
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
  const raw = (provider || "").trim();
  const map: Record<string, string> = {
    US_TREASURY: "US Treasury",
    US_TREASURY_DERIVED: "US Treasury",
    NY_FED: "NY Fed",
    NY_FED_DERIVED: "NY Fed",
    OFR_TREASURY: "OFR Treasury",
    FRED: "FRED",
    FRED_DERIVED: "FRED",
    YAHOO: "Yahoo Finance",
    "ICE/YAHOO": "ICE / Pasar",
    "BI/YAHOO": "Bank Indonesia",
    DefiLlama: "DefiLlama",
    ICI: "ICI Resmi",
  };
  return map[raw] || map[raw.toUpperCase()] || raw.replace(/_/g, " ");
}

export function formatUnitClean(value: number | null, unit: string): string {
  if (value == null) return "N/A";
  const u = (unit || "").toUpperCase();
  if (u === "PERCENT") return formatPctId(value, false, 2);
  if (u === "BPS") return `${formatIdNumber(value, 1)} bps`;
  if (u === "USD_BILLION") return `$${value.toLocaleString("en-US", { maximumFractionDigits: 2 })}B`;
  if (u === "IDR") return `Rp ${Math.round(value).toLocaleString("id-ID")}`;
  return formatIdNumber(value, 3);
}

export function formatWeeklyDelta(val?: number | null): string {
  if (val == null || Number.isNaN(val) || val === 0) return "";
  const abs = Math.abs(val);
  const decimals = abs < 1 ? 2 : abs < 10 ? 2 : 1;
  const formatted = abs.toLocaleString("id-ID", { maximumFractionDigits: decimals });
  return `${val > 0 ? "+" : "-"}${formatted} /mgg`;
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

export function cleanBackendNote(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/\[Auto-Validated\]\s*/gi, "")
    .replace(/\bRDPU_IDR\b/g, "RDPU IDR")
    .replace(/\.JK\b/g, "")
    .trim();
}

export function cleanMatrixText(text?: string | null): string {
  if (!text) return "-";
  return text
    .replace(/Verdict:\s*BUY CANDIDATE\s*\(PULLBACK\/CONDITIONAL\)/gi, "Sinyal: Beli · Pullback")
    .replace(/Verdict:\s*BUY CANDIDATE\s*\(PRESERVATION\)/gi, "Sinyal: Beli · Preservasi")
    .replace(/Verdict:\s*BUY CANDIDATE\s*\(STAGED[^)]*\)/gi, "Sinyal: Beli Bertahap")
    .replace(/Verdict:\s*BUY CANDIDATE/gi, "Sinyal: Kandidat Beli")
    .replace(/Verdict:\s*WATCH/gi, "Sinyal: Pantau")
    .replace(/Verdict:\s*WAIT/gi, "Sinyal: Tunggu")
    .replace(/\bSTOCK DJPPR\b/gi, "Kepemilikan DJPPR")
    .replace(/\bFLOW\b/g, "Arus")
    .replace(/\bRDPU_IDR\b/g, "RDPU IDR")
    .replace(/\.JK\b/g, "")
    .trim();
}

export function parseCalendarImpact(impact?: string | null): {
  severityLabel: string | null;
  severityTone: "error" | "warning" | "info";
  body: string;
} {
  const raw = (impact || "").trim();
  const match = raw.match(/^(CRITICAL|HIGH|MEDIUM|LOW)\s*[—\-:]\s*(.*)$/i);
  if (!match) {
    return { severityLabel: null, severityTone: "info", body: raw };
  }
  const lvl = match[1].toUpperCase();
  const body = match[2].trim();
  if (lvl === "CRITICAL") return { severityLabel: "Kritis", severityTone: "error", body };
  if (lvl === "HIGH") return { severityLabel: "Penting", severityTone: "warning", body };
  if (lvl === "MEDIUM") return { severityLabel: "Menengah", severityTone: "info", body };
  return { severityLabel: "Pantau", severityTone: "info", body };
}

export function cleanAlertMessage(
  msg?: string | null,
  ticker?: string,
  triggerLevel?: number,
  currency?: string
): string {
  if (!msg) return "";
  let out = msg
    .replace(/\.JK\b/g, "")
    .replace(/\bRDPU_IDR\b/g, "RDPU IDR")
    .replace(/Pullback Entry/gi, "area beli pullback")
    .replace(/Breakout Entry/gi, "area breakout")
    .replace(/Stop\/Invalidation/gi, "batas stop")
    .replace(/Invalidation/gi, "batas stop");

  // Format bare raw float inside parentheses if matching triggerLevel
  if (triggerLevel != null && currency) {
    const formatted = formatPrice(triggerLevel, currency);
    const rawStr = String(triggerLevel);
    if (out.includes(rawStr)) {
      out = out.replace(rawStr, formatted);
    }
  }
  if (ticker) {
    out = out.replace(ticker, cleanTicker(ticker));
  }
  return out;
}

export function cleanFormulaText(raw?: string | null): string {
  if (!raw) return "";
  return raw
    .replace(/PolicyFX\(/g, "Kebijakan & Kurs (")
    .replace(/LiqCrowd\(/g, "Likuiditas & Kepadatan (")
    .replace(/VolDur\(/g, "Volatilitas & Durasi (")
    .replace(/Flow\(/g, "Arus Dana (")
    .replace(/RR\(/g, "Rasio R:R (")
    .replace(/Fund\(/g, "Fundamental (")
    .replace(/RS\(/g, "Kekuatan Relatif (")
    .replace(/Struct\(/g, "Struktur Tren (");
}

export function formatFundAssetClassLabel(raw?: string | null): string {
  const s = (raw || "").trim();
  if (!s) return "-";
  const low = s.toLowerCase().replace(/[–—]/g, "-");

  if (low.includes("us money market") || low.includes("u.s. money market")) return "Pasar Uang AS";
  if (low.includes("money market")) return "Pasar Uang Global";
  if (low.includes("us equity sector") && low.includes("tech")) return "Sektor Teknologi AS";
  if (low.includes("tech")) return "Sektor Teknologi Global";
  if (low.includes("healthcare") || low.includes("health care")) return "Sektor Kesehatan";
  if (low.includes("financial")) return "Sektor Keuangan";
  if (low.includes("energy")) return "Sektor Energi";
  if (low.includes("emerging market") && low.includes("bond")) return "Obligasi Pasar Berkembang";
  if (low.includes("emerging market")) return "Ekuitas Pasar Berkembang";
  if (low.includes("europe")) return "Ekuitas Eropa";
  if (low.includes("asia")) return "Ekuitas Asia";
  if (low.includes("indonesia")) return "Ekuitas Indonesia";
  if (low.includes("us bond") || low.includes("u.s. bond")) return "Obligasi AS";
  if (low.includes("bond")) return "Obligasi Global";
  if (low.includes("us equit") || low.includes("u.s. equit")) return "Ekuitas AS";
  if (low.includes("global equit")) return "Ekuitas Global";
  if (low.includes("gold") || low.includes("precious metal")) return "Dana Emas & Logam Mulia";
  if (low.includes("bitcoin")) return "ETF Bitcoin Spot AS";
  if (low.includes("ethereum") || low.includes("ether ")) return "ETF Ether Spot AS";
  if (low.includes("solana")) return "ETF Solana Spot AS";
  if (low.includes("crypto")) return "Dana Aset Kripto";
  if (low.includes("mutual fund") && low.includes("etf")) return "Reksa Dana vs ETF AS";
  return s;
}

export function cleanAiBriefText(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/\bBUY CANDIDATE\s*\(PULLBACK\/CONDITIONAL\)/gi, "Beli · Pullback")
    .replace(/\bBUY CANDIDATE\s*\(PRESERVATION\)/gi, "Beli · Preservasi")
    .replace(/\bBUY CANDIDATE\s*\(STAGED[^)]*\)/gi, "Beli Bertahap")
    .replace(/\bBUY CANDIDATE\b/gi, "Kandidat Beli")
    .replace(/\bWAIT\s*[—\-–]\s*NO VALID ENTRY\b/gi, "Tunggu")
    .replace(/\bRDPU_IDR\b/g, "RDPU IDR")
    .replace(/\.JK\b/g, "")
    .replace(/\bUST_10Y\b/g, "Obligasi AS 10Y")
    .replace(/\bUST_2Y\b/g, "Obligasi AS 2Y")
    .replace(/\bUST_30Y\b/g, "Obligasi AS 30Y")
    .replace(/\bINVALIDATION_WARNING\b/g, "mendekati batas stop")
    .replace(/\bPULLBACK_PROXIMITY\b/g, "mendekati area pullback")
    .replace(/\bpb_entry\b/gi, "area pullback")
    .replace(/\brr_cur\b/gi, "R:R saat ini")
    .replace(/\brr_pb\b/gi, "R:R pullback")
    .replace(/\brr_bo\b/gi, "R:R breakout")
    .replace(/\bflow 20d POSITIVE\b/gi, "arus 20H masuk")
    .replace(/\bflow 20d NEGATIVE\b/gi, "arus 20H keluar")
    .replace(/\bflow 20d NEUTRAL\b/gi, "arus 20H netral")
    .replace(/\bflow POSITIVE\b/gi, "arus positif")
    .replace(/\bflow NEGATIVE\b/gi, "arus negatif")
    .replace(/\bconf HIGH\b/gi, "keyakinan tinggi")
    .replace(/\bconf MEDIUM\b/gi, "keyakinan menengah")
    .replace(/\bconf LOW\b/gi, "keyakinan rendah");
}
