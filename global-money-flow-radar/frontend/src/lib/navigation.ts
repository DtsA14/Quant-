import type React from "react";
import {
  Activity,
  BarChart3,
  Building2,
  Calendar,
  CheckSquare,
  Globe,
  Rss,
  ShieldCheck,
  Sparkles,
  Star,
  Zap,
} from "lucide-react";

export type ViewId =
  | "brief"
  | "radar"
  | "indonesia"
  | "flows"
  | "macro"
  | "crypto"
  | "calendar"
  | "rss"
  | "news"
  | "watchlist"
  | "checklist"
  | "alerts"
  | "settings";

export type SortKey = "opportunity" | "momentum" | "risk_low";

export interface NavDef {
  id: ViewId;
  label: string;
  shortLabel: string;
  desc: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const PRIMARY_NAV: NavDef[] = [
  { id: "brief", label: "AI Brief", shortLabel: "AI Brief", desc: "Ringkasan eksekutif & rezim pasar hari ini", icon: Sparkles },
  { id: "radar", label: "Radar", shortLabel: "Radar", desc: "Screener peluang lintas aset & area beli", icon: Activity },
  { id: "indonesia", label: "BEI & SBN", shortLabel: "BEI & SBN", desc: "IHSG, aliran asing BEI, & simulasi FR0103", icon: Building2 },
  { id: "flows", label: "Arus Dana", shortLabel: "Arus Dana", desc: "Rekonsiliasi aliran dana institusi global", icon: BarChart3 },
];

export const DRAWER_GROUPS: { title: string; items: NavDef[] }[] = [
  {
    title: "Riset Pasar Lanjutan",
    items: [
      { id: "macro", label: "Makro & CFTC COT", shortLabel: "Makro & COT", desc: "Matriks 4D, COT komoditas, TFF, & indikator resmi", icon: Globe },
      { id: "crypto", label: "Kripto & Derivatif", shortLabel: "Kripto 24J", desc: "Harga real-time 24 jam, funding rate, & OI", icon: Zap },
      { id: "calendar", label: "Kalender & Risiko BEI", shortLabel: "Kalender BEI", desc: "Jadwal BI/indeks & 14 daftar konsentrasi tinggi", icon: Calendar },
    ],
  },
  {
    title: "Kurasi Berita & Saham",
    items: [
      { id: "rss", label: "Berita Pasar (RSS)", shortLabel: "Berita RSS", desc: "Feed berita finansial global, RI, & komoditas", icon: Rss },
      { id: "news", label: "Pusat Berita & Validasi", shortLabel: "Validasi AI", desc: "Verifikasi otomatis 3 lapis & ekstraktor manual", icon: ShieldCheck },
      { id: "watchlist", label: "Watchlist & Saran Aset", shortLabel: "Watchlist", desc: "Aset kustom lintas kategori (maks. 12) & saran AI", icon: Star },
    ],
  },
  {
    title: "Disiplin Investor",
    items: [
      { id: "checklist", label: "Checklist & Riwayat", shortLabel: "Checklist", desc: "Evaluasi otomatis harian/mingguan & riwayat data", icon: CheckSquare },
    ],
  },
];

export const ALL_VIEW_META: Record<ViewId, { label: string; desc: string }> = {
  brief: { label: "AI Brief", desc: "Ringkasan makro & rezim pasar" },
  radar: { label: "Radar Peluang", desc: "Screener 31+ aset & level eksekusi" },
  indonesia: { label: "BEI & SBN", desc: "IHSG, arus asing BEI, & FR0103" },
  flows: { label: "Arus Dana Global", desc: "EPFR, Lipper, & ICI mingguan" },
  macro: { label: "Makro & CFTC COT", desc: "Matriks 4D, COT komoditas, & TFF" },
  crypto: { label: "Kripto & Derivatif", desc: "Live 24 jam, funding rate, & OI" },
  calendar: { label: "Kalender & Risiko BEI", desc: "Jadwal indeks & 14 daftar HSC" },
  rss: { label: "Berita Pasar (RSS)", desc: "Global, Indonesia, Komoditas, & Kripto" },
  news: { label: "Pusat Berita & Validasi", desc: "Verifikasi 3 lapis & riset manual" },
  watchlist: { label: "Watchlist & Saran Aset", desc: "Aset kustom (12 slot) & saran AI" },
  checklist: { label: "Checklist & Riwayat", desc: "Evaluasi otomatis 12 indikator rutin" },
  alerts: { label: "Peringatan Aktif", desc: "Level pullback & batas stop terdekat" },
  settings: { label: "Pengaturan & Akun", desc: "Akun, tema, push, AI, & CSV BEI" },
};

export const CHECKLIST_ITEMS = {
  daily: [
    { id: "m1", text: "Pantau Yield Obligasi AS 10 Thn (ambang 4,70% – 5,15%) & kurva 10Y–2Y" },
    { id: "m2", text: "Cek ketegangan likuiditas dolar (Spread SOFR–IORB < 20 bps)" },
    { id: "m3", text: "Tinjau arus asing harian BEI (konfirmasi minimal 5 sesi di bank besar & komoditas)" },
    { id: "m4", text: "Periksa kurs USD/IDR & pastikan harga saham watchlist sudah terbaru" },
  ],
  weekly: [
    { id: "m5", text: "Laporan Dana Pasar Uang AS (ICI, Kamis): pisahkan total saldo vs arus mingguan" },
    { id: "m6", text: "Bandingkan arus dana global BofA (EPFR) vs LSEG (Lipper) setiap Jumat" },
    { id: "m7", text: "Cek posisi institusi CFTC (52 minggu & 3 tahun) di Emas, Tembaga, dan Minyak" },
    { id: "m8", text: "Pantau pertumbuhan kapitalisasi Stablecoin global & risiko kredit global" },
  ],
  monthly: [
    { id: "m9", text: "Data DJPPR Kemenkeu: kepemilikan asing di SBN & perubahan bulanannya" },
    { id: "m10", text: "Bank Indonesia: cadangan devisa, keputusan BI-Rate & imbal hasil SRBI" },
    { id: "m11", text: "World Gold Council: tren pembelian emas bank sentral & arus ETF emas" },
    { id: "m12", text: "Kalender review indeks MSCI Indonesia & FTSE Russell" },
  ],
};
