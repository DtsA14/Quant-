import type { InstrumentItem } from "@/types/radar";

const TREND_INDICATORS: { id: string; label: string }[] = [
  { id: "EMA20", label: "EMA 20" },
  { id: "SMA50", label: "SMA 50" },
  { id: "SMA200", label: "SMA 200" },
  { id: "SMA50_SLOPE", label: "Arah SMA 50" },
];
const RS_HORIZONS: { id: string; label: string }[] = [
  { id: "20D", label: "20 hari" },
  { id: "60D", label: "60 hari" },
  { id: "120D", label: "120 hari" },
];

export interface MomentumCompleteness {
  isComplete: boolean;
  /** Ringkas, untuk ditaruh di samping angka skor. */
  shortLabel: string;
  /** Kalimat lengkap: apa yang tersedia dan apa yang belum. */
  detail: string;
}

/**
 * P1.1-04: seberapa lengkap data di balik Skor Momentum.
 * null = tidak relevan (skor kosong, atau instrumen acuan tanpa riwayat harga).
 */
export function momentumCompleteness(inst: InstrumentItem): MomentumCompleteness | null {
  const { price_action: pa, scores } = inst;
  if (scores.momentum_score == null || !pa.history_status || !pa.available_trend_indicators) return null;

  const trend = pa.available_trend_indicators;
  const horizons = pa.relative_strength?.available_horizons ?? [];
  const missing = [
    ...TREND_INDICATORS.filter((t) => !trend.includes(t.id)).map((t) => t.label),
    ...RS_HORIZONS.filter((h) => !horizons.includes(h.id)).map((h) => `kekuatan relatif ${h.label}`),
  ];
  const total = TREND_INDICATORS.length + RS_HORIZONS.length;
  const available = total - missing.length;
  const bars = pa.history_bars != null ? ` Riwayat harga: ${pa.history_bars} hari bursa.` : "";

  if (missing.length === 0 && pa.history_status === "FULL") {
    return { isComplete: true, shortLabel: "Lengkap", detail: `Semua ${total} indikator tersedia.${bars}` };
  }
  return {
    isComplete: false,
    shortLabel: `Parsial ${available}/${total}`,
    detail: `Baru ${available} dari ${total} indikator tersedia, jadi skor ini belum konfirmasi penuh. Belum ada: ${missing.join(", ")}.${bars}`,
  };
}
