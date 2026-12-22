"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Bell,
  Building2,
  Calculator,
  Calendar,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Database,
  Globe,
  LogIn,
  LogOut,
  Menu,
  Monitor,
  Moon,
  RefreshCw,
  Rss,
  Search,
  Settings,
  Shield,
  ShieldCheck,
  Sliders,
  Sparkles,
  Star,
  Sun,
  Upload,
  X,
  Zap,
} from "lucide-react";
import { onAuthStateChanged, type User } from "firebase/auth";
import {
  API_BASE,
  calculateBondMath,
  fetchHistory,
  fetchSnapshot,
  fetchVapidPublicKey,
  sendTestWebPush,
  submitFlowOverride,
  submitFundFlowEntry,
  subscribeWebPush,
  WS_URL,
} from "@/lib/api";
import {
  auth,
  loadChecklistFromFirestore,
  loadFlowOverridesFromFirestore,
  loadFundFlowsFromFirestore,
  saveChecklistToFirestore,
  saveFlowOverrideToFirestore,
  saveFundFlowToFirestore,
  signInWithGoogle,
  signOutUser,
} from "@/lib/firebase";
import {
  cleanAiBriefText,
  cleanAlertMessage,
  cleanBackendNote,
  cleanFormulaText,
  cleanMatrixText,
  cleanTicker,
  formatAlertTypeLabel,
  formatBucketLabel,
  formatConfidenceLabel,
  formatFlowStatusLabel,
  formatFundAssetClassLabel,
  formatIdNumber,
  formatIdrBillions,
  formatIdrTrillions,
  formatMacroMetricLabel,
  formatNotifLabel,
  formatPctId,
  formatPrice,
  formatProviderShort,
  formatShortDate,
  formatUnitClean,
  formatUsdBillions,
  formatVerdictLabel,
  formatWeeklyDelta,
  formatWibTime,
  isIndonesianInstrument,
  parseCalendarImpact,
} from "@/lib/format";
import { momentumCompleteness } from "@/lib/momentum";
import { useAIWorkspace } from "@/hooks/useAIWorkspace";
import { useThemePreference, type ThemePreference } from "@/hooks/useThemePreference";
import {
  AIBriefSection,
  AIConnectionSettingsCard,
  AINewsSection,
  AIRssFeedSection,
  AIWatchlistSection,
} from "@/components/AISections";
import { FlowReconciliationChart, RadarScoresChart } from "@/components/RadarCharts";
import { PullToRefresh } from "@/components/PullToRefresh";
import type {
  BaseCurrency,
  ExtractedFlowOverride,
  ExtractedFundFlow,
  FlowReconciliationItem,
  InstrumentItem,
  LiveTick,
  RadarSnapshot,
  SbnBondResult,
  SnapshotHistoryItem,
} from "@/types/radar";

type ViewId =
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

type SortKey = "opportunity" | "momentum" | "risk_low";

interface NavDef {
  id: ViewId;
  label: string;
  shortLabel: string;
  desc: string;
  icon: React.ComponentType<{ className?: string }>;
}

const PRIMARY_NAV: NavDef[] = [
  { id: "brief", label: "AI Brief", shortLabel: "AI Brief", desc: "Ringkasan eksekutif & rezim pasar hari ini", icon: Sparkles },
  { id: "radar", label: "Radar", shortLabel: "Radar", desc: "Screener peluang lintas aset & area beli", icon: Activity },
  { id: "indonesia", label: "BEI & SBN", shortLabel: "BEI & SBN", desc: "IHSG, aliran asing BEI, & simulasi FR0103", icon: Building2 },
  { id: "flows", label: "Arus Dana", shortLabel: "Arus Dana", desc: "Rekonsiliasi aliran dana institusi global", icon: BarChart3 },
];

const DRAWER_GROUPS: { title: string; items: NavDef[] }[] = [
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

const ALL_VIEW_META: Record<ViewId, { label: string; desc: string }> = {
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

function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const outputArray = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

const CHECKLIST_ITEMS = {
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

const CHECKLIST_STORAGE_KEY = "gm_radar_prd11_checklist";
const BASE_CURRENCY_STORAGE_KEY = "gm_radar_base_currency";

export default function HomePage() {
  const { preference: themePreference, systemTheme, resolvedTheme, setThemePreference } = useThemePreference();
  const [baseCurrency, setBaseCurrencyState] = useState<BaseCurrency>("IDR");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(BASE_CURRENCY_STORAGE_KEY);
      if (saved === "IDR" || saved === "USD") {
        setBaseCurrencyState(saved);
      }
    } catch {
      // ignore
    }
  }, []);

  const setBaseCurrency = useCallback((ccy: BaseCurrency) => {
    setBaseCurrencyState(ccy);
    try {
      localStorage.setItem(BASE_CURRENCY_STORAGE_KEY, ccy);
    } catch {
      // ignore
    }
  }, []);
  const [activeView, setActiveView] = useState<ViewId>("brief");
  const [newsInitialSubTab, setNewsInitialSubTab] = useState<"pipeline" | "manual">("pipeline");
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(false);

  const [snapshot, setSnapshot] = useState<RadarSnapshot | null>(null);
  const [history, setHistory] = useState<SnapshotHistoryItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Monotonic sequence guard preventing rapid IDR <-> USD race conditions
  const fetchSeqRef = useRef<number>(0);
  const lastLoadedAtRef = useRef<number>(0);

  // Live WebSocket state (exponential backoff)
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [liveTicks, setLiveTicks] = useState<Record<string, LiveTick>>({});

  // Radar filter, search, sort & detail modal state
  const [bucketFilter, setBucketFilter] = useState<string>("ALL");
  const [verdictFilter, setVerdictFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [sortBy, setSortBy] = useState<SortKey>("opportunity");
  const [selectedInst, setSelectedInst] = useState<InstrumentItem | null>(null);

  // Bond Math Calculator state
  const [bondForm, setBondForm] = useState({
    series_code: "FR0103",
    clean_price_pct: 91.2,
    coupon_rate_pct: 6.75,
    maturity_date: "2035-07-15",
    tax_rate: 0.1,
    accrued_interest_pct: null as number | null,
    target_yield_bps: -75,
    stop_yield_bps: 50,
    horizon_months: 12,
  });
  const [bondResult, setBondResult] = useState<SbnBondResult | null>(null);
  const [bondLoading, setBondLoading] = useState(false);
  const [bondError, setBondError] = useState<string | null>(null);

  // IDX Flow Override form state
  const [flowForm, setFlowForm] = useState({
    ticker: "ADRO.JK",
    flow_score: 82,
    flow_20d_status: "POSITIVE" as "POSITIVE" | "NEUTRAL" | "NEGATIVE",
    fundamental_score: 78,
    note: "Asing net buy 5 sesi beruntun di BEI",
    source_url: "https://www.idx.co.id/",
  });
  const [flowMsg, setFlowMsg] = useState<string | null>(null);

  // Weekly Fund Flow Entry form state
  const [fundForm, setFundForm] = useState({
    provider: "BofA (EPFR)",
    asset_class: "Asia ex-Japan Equities",
    period: "Pekan 16 Des 2026",
    dimension: "FLOW" as "FLOW" | "STOCK",
    net_flow_usd_b: 3.56,
    stock_usd_t: null as number | null,
    universe_note: "EPFR Asia regional equity funds",
    interpretation: "Rotasi selektif masuk ke pasar Asia",
    confidence: "MEDIUM" as "HIGH" | "MEDIUM" | "LOW",
  });
  const [fundMsg, setFundMsg] = useState<string | null>(null);

  // CSV BEI Upload state
  const [csvPreview, setCsvPreview] = useState<ExtractedFlowOverride[]>([]);
  const [csvMsg, setCsvMsg] = useState<string | null>(null);
  const [csvSaving, setCsvSaving] = useState(false);

  // Monitoring checklist & Firebase Auth / Firestore state
  const [checkedMap, setCheckedMap] = useState<Record<string, boolean>>({});
  const [notifStatus, setNotifStatus] = useState<string>("OFF");
  const [pushSubscribed, setPushSubscribed] = useState<boolean>(false);
  const [pushBusy, setPushBusy] = useState<boolean>(false);
  const [pushMsg, setPushMsg] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [isEmbedded, setIsEmbedded] = useState<boolean>(false);
  const [firestoreSynced, setFirestoreSynced] = useState<boolean>(false);
  const [userFundFlows, setUserFundFlows] = useState<FlowReconciliationItem[]>([]);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(CHECKLIST_STORAGE_KEY);
      if (raw) setCheckedMap(JSON.parse(raw));
    } catch {
      // ignore
    }
    if (typeof window !== "undefined") {
      if ("Notification" in window) {
        setNotifStatus(Notification.permission.toUpperCase());
      }
      if ("serviceWorker" in navigator && "PushManager" in window) {
        navigator.serviceWorker.ready
          .then((reg) => reg.pushManager.getSubscription())
          .then((sub) => {
            if (sub) setPushSubscribed(true);
          })
          .catch(() => null);
      }
      try {
        setIsEmbedded(window.self !== window.top);
      } catch {
        setIsEmbedded(true);
      }
    }
  }, []);

  // Close drawer or modal cleanly on Escape
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setSelectedInst(null);
        setDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Gate all Firestore reads strictly inside onAuthStateChanged
  useEffect(() => {
    const unsub = onAuthStateChanged(auth, async (u) => {
      setUser(u);
      setAuthError(null);
      if (!u) {
        setFirestoreSynced(false);
        setUserFundFlows([]);
        return;
      }
      try {
        const [savedChecklist, savedFlows, savedOverrides] = await Promise.all([
          loadChecklistFromFirestore(u.uid).catch(() => null),
          loadFundFlowsFromFirestore(u.uid).catch(() => []),
          loadFlowOverridesFromFirestore(u.uid).catch(() => []),
        ]);
        if (savedChecklist) {
          const map: Record<string, boolean> = {};
          for (const id of savedChecklist) map[id] = true;
          setCheckedMap(map);
        }
        if (savedFlows.length > 0) {
          setUserFundFlows(savedFlows);
        }
        if (savedOverrides.length > 0) {
          const idToken = await u.getIdToken();
          await Promise.all(
            savedOverrides.map((ov) =>
              submitFlowOverride(
                {
                  ticker: ov.ticker,
                  flow_score: ov.flow_score,
                  flow_20d_status: ov.flow_20d_status,
                  fundamental_score: ov.fundamental_score,
                  note: ov.note,
                  source_url: ov.source_url,
                },
                idToken
              ).catch(() => null)
            )
          );
        }
        setFirestoreSynced(true);
      } catch (err) {
        console.error("Firestore sync error:", err);
      }
    });
    return () => unsub();
  }, []);

  const handleGoogleSignIn = async (): Promise<User | null> => {
    setAuthError(null);
    try {
      return await signInWithGoogle();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (
        msg.includes("popup-blocked") ||
        msg.includes("popup-closed-by-user") ||
        msg.includes("cancelled-popup-request") ||
        msg.includes("unauthorized-domain")
      ) {
        setAuthError("Popup sign-in diblokir atau domain sedang propagasi. Buka langsung di tab browser baru.");
      } else {
        setAuthError(msg);
      }
      return null;
    }
  };

  const ensureAuthContext = async (): Promise<{ uid: string; idToken: string } | null> => {
    const activeUser = user || (await handleGoogleSignIn());
    if (!activeUser) return null;
    const idToken = await activeUser.getIdToken();
    return { uid: activeUser.uid, idToken };
  };

  const loadData = useCallback(
    async (force = false, silent = false) => {
      const seq = ++fetchSeqRef.current;
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const [snap, hist] = await Promise.all([
          fetchSnapshot(baseCurrency, force),
          fetchHistory(10).catch(() => []),
        ]);
        // Discard stale responses if user toggled IDR <-> USD rapidly
        if (seq !== fetchSeqRef.current) return;
        setSnapshot(snap);
        setHistory(hist);
        lastLoadedAtRef.current = Date.now();
        if (snap.fixed_income_sbn?.length > 0) {
          setBondResult((prev) => prev || snap.fixed_income_sbn[0]);
        }
      } catch (err) {
        if (seq !== fetchSeqRef.current) return;
        if (!silent) {
          setError(err instanceof Error ? err.message : "Gagal terhubung ke server data");
        }
      } finally {
        if (!silent && seq === fetchSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [baseCurrency]
  );

  useEffect(() => {
    loadData(false, false);
  }, [baseCurrency, loadData]);

  // WebSocket Live Crypto Connection with Exponential Backoff
  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempts = 0;
    let closedByCleanup = false;

    const connect = () => {
      if (closedByCleanup || attempts >= 5) return;
      try {
        ws = new WebSocket(WS_URL);
        ws.onopen = () => {
          attempts = 0;
          setWsConnected(true);
        };
        ws.onclose = () => {
          setWsConnected(false);
          if (!closedByCleanup && attempts < 5) {
            attempts += 1;
            const delayMs = Math.min(30000, 3000 * Math.pow(2, attempts - 1));
            timer = setTimeout(connect, delayMs);
          }
        };
        ws.onerror = () => ws?.close();
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === "initial_ticks" && msg.data) {
              setLiveTicks(msg.data);
            } else if (msg.type === "tick" && msg.data?.ticker) {
              setLiveTicks((prev) => ({ ...prev, [msg.data.ticker]: msg.data }));
            }
          } catch {
            // ignore malformed frames
          }
        };
      } catch {
        setWsConnected(false);
      }
    };

    connect();
    return () => {
      closedByCleanup = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, []);

  const handleApproveExtractedOverride = async (item: ExtractedFlowOverride) => {
    const ctx = await ensureAuthContext();
    if (!ctx) throw new Error("Masuk dengan akun Google diperlukan.");
    const payload = {
      ticker: item.ticker.toUpperCase(),
      flow_score: item.flow_score,
      flow_20d_status: item.flow_20d_status,
      fundamental_score: item.fundamental_score ?? undefined,
      note: item.note,
      source_url: item.source_url ?? undefined,
    };
    await saveFlowOverrideToFirestore(ctx.uid, payload);
    await submitFlowOverride(payload, ctx.idToken);
    setFirestoreSynced(true);
    await loadData(true);
  };

  const handleApproveExtractedFundFlow = async (item: ExtractedFundFlow) => {
    const ctx = await ensureAuthContext();
    if (!ctx) throw new Error("Masuk dengan akun Google diperlukan.");
    const cleanItem: FlowReconciliationItem = {
      provider: item.provider,
      asset_class: item.asset_class,
      period: item.period,
      dimension: item.dimension,
      net_flow_usd_b: item.net_flow_usd_b,
      stock_usd_t: item.stock_usd_t ?? null,
      universe_note: item.universe_note,
      interpretation: item.interpretation,
      confidence: item.confidence,
      source_url: item.source_url ?? undefined,
    };
    await saveFundFlowToFirestore(ctx.uid, cleanItem);
    setUserFundFlows((prev) => [...prev, cleanItem]);
    await submitFundFlowEntry(
      { ...cleanItem, source_url: cleanItem.source_url ?? undefined },
      ctx.idToken
    ).catch(() => null);
    setFirestoreSynced(true);
    await loadData(true);
  };

  const ai = useAIWorkspace({
    baseCurrency,
    onEnsureAuth: ensureAuthContext,
    onApproveFlowOverride: handleApproveExtractedOverride,
    onApproveFundFlow: handleApproveExtractedFundFlow,
    onRefreshSnapshot: () => loadData(true),
  });

  const { loadAutoState, loadNews, newsTopic } = ai;

  const handlePullRefresh = useCallback(async () => {
    const tasks: Promise<unknown>[] = [
      loadData(true, true),
      loadAutoState(),
    ];
    if (activeView === "rss") {
      tasks.push(loadNews(newsTopic));
    }
    await Promise.allSettled(tasks);
  }, [loadData, loadAutoState, activeView, loadNews, newsTopic]);

  // Silent auto-refresh halaman inti:
  // 1) Saat PWA dibuka kembali dari background (>2 menit sejak refresh terakhir) — ideal setelah tap push notif 08:00 WIB
  // 2) Polling santai tiap 5 menit hanya ketika layar sedang aktif (otomatis pause saat minimize / layar mati)
  useEffect(() => {
    const refreshIfStale = () => {
      if (document.visibilityState !== "visible") return;
      const ageMs = Date.now() - lastLoadedAtRef.current;
      if (ageMs >= 2 * 60 * 1000) {
        loadData(false, true);
        loadAutoState();
      }
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible") refreshIfStale();
    };
    const onFocus = () => refreshIfStale();

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", onFocus);

    const intervalId = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        loadData(false, true);
        loadAutoState();
      }
    }, 5 * 60 * 1000);

    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", onFocus);
      window.clearInterval(intervalId);
    };
  }, [loadData, loadAutoState]);

  const navigateTo = (view: ViewId) => {
    setActiveView(view);
    setDrawerOpen(false);
    if (typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  };

  const toggleChecklist = (id: string) => {
    setCheckedMap((prev) => {
      const next = { ...prev, [id]: !prev[id] };
      try {
        localStorage.setItem(CHECKLIST_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore
      }
      if (user) {
        const checkedIds = Object.keys(next).filter((k) => next[k]);
        saveChecklistToFirestore(user.uid, checkedIds).catch(() => null);
      }
      return next;
    });
  };

  const resetChecklist = () => {
    setCheckedMap({});
    try {
      localStorage.removeItem(CHECKLIST_STORAGE_KEY);
    } catch {
      // ignore
    }
    if (user) {
      saveChecklistToFirestore(user.uid, []).catch(() => null);
    }
  };

  const applyAutoChecklist = () => {
    const autoList = snapshot?.checklist_auto || [];
    if (!autoList.length) return;
    const next: Record<string, boolean> = { ...checkedMap };
    for (const item of autoList) {
      if (item.auto_checked) next[item.id] = true;
    }
    setCheckedMap(next);
    try {
      localStorage.setItem(CHECKLIST_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // ignore
    }
    if (user) {
      const checkedIds = Object.keys(next).filter((k) => next[k]);
      saveChecklistToFirestore(user.uid, checkedIds).catch(() => null);
    }
  };

  const requestPushNotif = async () => {
    setPushMsg(null);
    if (typeof window === "undefined" || !("Notification" in window)) {
      setNotifStatus("UNSUPPORTED");
      setPushMsg("Browser ini belum mendukung Web Push. Di iPhone, tambahkan dulu ke Home Screen (PWA).");
      return;
    }
    setPushBusy(true);
    try {
      const perm = await Notification.requestPermission();
      setNotifStatus(perm.toUpperCase());
      if (perm !== "granted") {
        setPushMsg("Izin notifikasi ditolak di browser. Aktifkan izin notifikasi di pengaturan perangkat.");
        return;
      }

      if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
        setPushMsg("Izin notifikasi lokal aktif, namun Push latar belakang butuh instalasi PWA (Add to Home Screen).");
        return;
      }

      const authCtx = await ensureAuthContext();
      if (!authCtx) {
        setPushMsg("Masuk dengan akun Google terlebih dahulu untuk mendaftarkan perangkat ke Push Server.");
        return;
      }

      const vapid = await fetchVapidPublicKey();
      if (!vapid.configured || !vapid.public_key) {
        setPushMsg("Server Web Push VAPID belum aktif.");
        return;
      }

      const reg = await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) {
        sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(vapid.public_key),
        });
      }

      const jsonSub = sub.toJSON();
      if (!jsonSub.endpoint || !jsonSub.keys?.p256dh || !jsonSub.keys?.auth) {
        throw new Error("Gagal membaca kunci langganan Push dari browser.");
      }

      const res = await subscribeWebPush(
        {
          endpoint: jsonSub.endpoint,
          keys: { p256dh: jsonSub.keys.p256dh, auth: jsonSub.keys.auth },
          user_agent: navigator.userAgent.slice(0, 180),
        },
        authCtx.idToken
      );
      setPushSubscribed(true);
      setPushMsg(`Perangkat terdaftar untuk Push Pagi 08:00 WIB (${res.active_devices} perangkat aktif).`);
    } catch (err) {
      setPushMsg(err instanceof Error ? err.message : "Gagal mendaftarkan Push Notifikasi.");
    } finally {
      setPushBusy(false);
    }
  };

  const handleSendTestPush = async () => {
    setPushMsg(null);
    setPushBusy(true);
    try {
      const authCtx = await ensureAuthContext();
      if (!authCtx) {
        setPushMsg("Masuk dengan akun Google untuk mengirim tes notifikasi.");
        return;
      }
      const res = await sendTestWebPush(authCtx.idToken);
      setPushMsg(
        res.sent > 0
          ? `Tes notifikasi berhasil dikirim ke ${res.sent} perangkat!`
          : "Gagal mengirim ke perangkat. Coba klik Aktifkan Push ulang."
      );
    } catch (err) {
      setPushMsg(err instanceof Error ? err.message : "Gagal mengirim tes notifikasi.");
    } finally {
      setPushBusy(false);
    }
  };

  const filteredInstruments = useMemo(() => {
    if (!snapshot) return [];
    const q = searchQuery.trim().toLowerCase();
    let list = snapshot.instruments.filter((i) => {
      if (bucketFilter === "INDONESIA_ROTATION") {
        if (!isIndonesianInstrument(i)) return false;
      } else if (bucketFilter !== "ALL" && i.bucket !== bucketFilter) {
        return false;
      }
      if (verdictFilter === "BUY" && !i.verdict.startsWith("BUY")) return false;
      if (verdictFilter === "WATCH" && !i.verdict.startsWith("WATCH")) return false;
      if (verdictFilter === "WAIT" && !i.verdict.startsWith("WAIT")) return false;
      if (q) {
        const matchTk = cleanTicker(i.ticker).toLowerCase().includes(q) || i.ticker.toLowerCase().includes(q);
        const matchName = (i.name || "").toLowerCase().includes(q);
        if (!matchTk && !matchName) return false;
      }
      return true;
    });

    list = [...list].sort((a, b) => {
      if (sortBy === "momentum") return (b.scores.momentum_score ?? -1) - (a.scores.momentum_score ?? -1);
      if (sortBy === "risk_low") return (a.scores.risk_score ?? 999) - (b.scores.risk_score ?? 999);
      return (b.scores.opportunity_score ?? -1) - (a.scores.opportunity_score ?? -1);
    });
    return list;
  }, [snapshot, bucketFilter, verdictFilter, searchQuery, sortBy]);

  const verdictCounts = useMemo(() => {
    const inst = snapshot?.instruments || [];
    return {
      buy: inst.filter((i) => i.verdict.startsWith("BUY")).length,
      watch: inst.filter((i) => i.verdict.startsWith("WATCH")).length,
      wait: inst.filter((i) => i.verdict.startsWith("WAIT")).length,
    };
  }, [snapshot]);

  const combinedFlows = useMemo(() => {
    if (!snapshot) return [];
    return [
      ...(snapshot.flow_reconciliation || []),
      ...userFundFlows.filter(
        (uf) =>
          !(snapshot.flow_reconciliation || []).some(
            (sf) => sf.provider === uf.provider && sf.asset_class === uf.asset_class && sf.period === uf.period
          )
      ),
    ];
  }, [snapshot, userFundFlows]);

  const handleBondCalc = async (e: React.FormEvent) => {
    e.preventDefault();
    setBondLoading(true);
    setBondError(null);
    try {
      const res = await calculateBondMath(bondForm);
      setBondResult(res);
    } catch (err) {
      setBondError(err instanceof Error ? err.message : "Gagal menghitung simulasi obligasi");
    } finally {
      setBondLoading(false);
    }
  };

  const handleFlowSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFlowMsg(null);
    try {
      const activeUser = user || (await handleGoogleSignIn());
      if (!activeUser) {
        setFlowMsg("Masuk dengan akun Google untuk menyimpan pembaruan manual.");
        return;
      }
      const idToken = await activeUser.getIdToken();
      await saveFlowOverrideToFirestore(activeUser.uid, flowForm);
      await submitFlowOverride(flowForm, idToken);
      setFirestoreSynced(true);
      setFlowMsg(`Data ${cleanTicker(flowForm.ticker)} tersimpan & rekomendasi Radar diperbarui.`);
      await loadData(true);
    } catch (err) {
      setFlowMsg(err instanceof Error ? err.message : "Gagal menyimpan data");
    }
  };

  const handleFundFlowSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFundMsg(null);
    try {
      const activeUser = user || (await handleGoogleSignIn());
      if (!activeUser) {
        setFundMsg("Masuk dengan akun Google untuk menyimpan arus dana.");
        return;
      }
      const idToken = await activeUser.getIdToken();
      await saveFundFlowToFirestore(activeUser.uid, fundForm);
      setUserFundFlows((prev) => [...prev, fundForm]);
      await submitFundFlowEntry(fundForm, idToken).catch(() => null);
      setFirestoreSynced(true);
      setFundMsg(`Entri ${fundForm.provider} (${fundForm.asset_class}) tersimpan.`);
      await loadData(true);
    } catch (err) {
      setFundMsg(err instanceof Error ? err.message : "Gagal menyimpan arus dana");
    }
  };

  const handleBeiCsvUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    setCsvMsg(null);
    setCsvPreview([]);
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const lines = text
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      if (lines.length < 2) {
        setCsvMsg("File CSV kosong atau tidak memiliki header.");
        return;
      }
      const sep = lines[0].includes(";") ? ";" : ",";
      const headers = lines[0].split(sep).map((h) => h.replace(/^"|"$/g, "").trim().toLowerCase());
      const tkIdx = headers.findIndex((h) => ["ticker", "kode", "code", "symbol", "emiten", "stock"].includes(h));
      const flowIdx = headers.findIndex((h) =>
        ["flow_score", "score", "net_foreign", "foreign_net", "net_buy", "net_20d", "net_1d", "net"].some((k) =>
          h.includes(k)
        )
      );
      const statusIdx = headers.findIndex((h) => h.includes("status"));
      const noteIdx = headers.findIndex((h) => h.includes("note") || h.includes("catatan"));

      if (tkIdx === -1) {
        setCsvMsg("Kolom ticker/kode tidak ditemukan. Gunakan header seperti: ticker,net_foreign,note");
        return;
      }

      const validTickers = new Set((snapshot?.instruments || []).map((i) => i.ticker.toUpperCase()));
      const parsed: ExtractedFlowOverride[] = [];

      for (const row of lines.slice(1)) {
        const cols = row.split(sep).map((c) => c.replace(/^"|"$/g, "").trim());
        let tk = (cols[tkIdx] || "").toUpperCase();
        if (!tk) continue;
        if (!tk.includes(".") && !tk.includes("-") && validTickers.has(`${tk}.JK`)) {
          tk = `${tk}.JK`;
        }
        if (validTickers.size > 0 && !validTickers.has(tk)) continue;

        const rawNum = flowIdx >= 0 ? parseFloat((cols[flowIdx] || "").replace(/[^0-9.\-+]/g, "")) : NaN;
        let flowScore = 50;
        let status: "POSITIVE" | "NEUTRAL" | "NEGATIVE" = "NEUTRAL";

        if (!Number.isNaN(rawNum)) {
          if (headers[flowIdx]?.includes("score") && rawNum >= 0 && rawNum <= 100) {
            flowScore = Math.round(rawNum);
            status = flowScore >= 60 ? "POSITIVE" : flowScore <= 40 ? "NEGATIVE" : "NEUTRAL";
          } else if (rawNum > 0) {
            status = "POSITIVE";
            flowScore = Math.min(92, Math.round(68 + Math.min(24, Math.log10(Math.abs(rawNum) + 1) * 6)));
          } else if (rawNum < 0) {
            status = "NEGATIVE";
            flowScore = Math.max(12, Math.round(35 - Math.min(23, Math.log10(Math.abs(rawNum) + 1) * 6)));
          }
        }
        if (statusIdx >= 0) {
          const s = (cols[statusIdx] || "").toUpperCase();
          if (s === "POSITIVE" || s === "NEGATIVE" || s === "NEUTRAL") status = s;
        }
        const note =
          (noteIdx >= 0 && cols[noteIdx]) ||
          `CSV BEI (${file.name}): ${!Number.isNaN(rawNum) ? `Net ${rawNum >= 0 ? "+" : ""}${rawNum}` : status}`;
        parsed.push({
          ticker: tk,
          flow_score: flowScore,
          flow_20d_status: status,
          note,
          source_url: "https://www.idx.co.id/",
        });
      }

      if (parsed.length === 0) {
        setCsvMsg("Tidak ada kode saham yang cocok dengan daftar Radar (mis. BBCA, BMRI, BBRI, ADRO, INCO).");
      } else {
        setCsvPreview(parsed);
        setCsvMsg(`Berhasil membaca ${parsed.length} emiten dari ${file.name}. Klik Simpan Semua untuk menerapkan.`);
      }
    } catch (err) {
      setCsvMsg(err instanceof Error ? err.message : "Gagal membaca file CSV");
    } finally {
      e.target.value = "";
    }
  };

  const handleSaveCsvBatch = async () => {
    if (csvPreview.length === 0) return;
    setCsvSaving(true);
    setCsvMsg(null);
    try {
      const ctx = await ensureAuthContext();
      if (!ctx) {
        setCsvMsg("Masuk dengan akun Google untuk menyimpan batch CSV.");
        return;
      }
      for (const item of csvPreview) {
        const payload = {
          ticker: item.ticker,
          flow_score: item.flow_score,
          flow_20d_status: item.flow_20d_status,
          note: item.note,
          source_url: item.source_url ?? undefined,
        };
        await saveFlowOverrideToFirestore(ctx.uid, payload);
        await submitFlowOverride(payload, ctx.idToken);
      }
      setFirestoreSynced(true);
      setCsvMsg(`${csvPreview.length} emiten BEI tersimpan & rekomendasi Radar diperbarui.`);
      setCsvPreview([]);
      await loadData(true);
    } catch (err) {
      setCsvMsg(err instanceof Error ? err.message : "Gagal menyimpan batch CSV");
    } finally {
      setCsvSaving(false);
    }
  };

  const selectedMomentum = selectedInst ? momentumCompleteness(selectedInst) : null;

  const verdictBadge = (verdict: string) => {
    if (verdict.startsWith("BUY")) return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    if (verdict.startsWith("WATCH")) return "bg-sky-500/15 text-sky-300 border-sky-500/30";
    return "bg-rose-500/15 text-rose-300 border-rose-500/30";
  };

  const plumbingOrder = [
    { key: "ust_10y", label: "Obligasi AS 10Y", suffix: "%", stress: (v: number) => v >= 5.0 },
    { key: "curve_10y_2y", label: "Kurva 10Y–2Y", suffix: "%", stress: (v: number) => v < 0 },
    { key: "sofr_effr_spread_bps", label: "Spread SOFR", suffix: " bps", stress: (v: number) => v >= 15 },
    { key: "on_rrp", label: "Reverse Repo", suffix: "B", stress: (v: number) => v < 10 },
    { key: "ofr_fsi", label: "Stres Pasar", suffix: "", stress: (v: number) => v >= 1.5 },
    { key: "dxy", label: "Indeks Dolar", suffix: "", stress: (v: number) => v >= 107 },
    { key: "usdidr", label: "USD / IDR", suffix: "", stress: (v: number) => v >= 18500 },
    { key: "stablecoin_mcap", label: "Stablecoin", suffix: "B", stress: () => false },
  ];

  const briefPulseKeys = ["ust_10y", "dxy", "usdidr", "ofr_fsi"];

  const formatPlumbingValue = (key: string, value: number, suffix: string) => {
    if (key === "usdidr") return `Rp ${Math.round(value).toLocaleString("id-ID")}`;
    if (key === "stablecoin_mcap" || key === "on_rrp") return `$${value.toFixed(1)}B`;
    if (suffix === "%") return formatPctId(value, false, 2);
    if (suffix === " bps") return `${formatIdNumber(value, 0)} bps`;
    return formatIdNumber(value, key === "ofr_fsi" ? 3 : 2);
  };

  const totalChecklistCount =
    CHECKLIST_ITEMS.daily.length + CHECKLIST_ITEMS.weekly.length + CHECKLIST_ITEMS.monthly.length;
  const doneChecklistCount = Object.values(checkedMap).filter(Boolean).length;

  const dataHealthWarnings = snapshot?.data_health?.warnings || [];
  const alertCount = (snapshot?.alert_triggers?.length || 0) + dataHealthWarnings.length;
  const quarantineCount = ai.autoStatus?.quarantine_queue?.length || 0;
  const suggestedCount = ai.autoStatus?.suggested_bei_tickers?.length || 0;
  const drawerHasAttention = quarantineCount > 0 || suggestedCount > 0;
  const isInDrawerView = !PRIMARY_NAV.some((p) => p.id === activeView) && activeView !== "alerts";
  const currentMeta = ALL_VIEW_META[activeView];

  // Lookup instrument currency for cleaner alert formatting
  const instrumentCurrencyMap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const i of snapshot?.instruments || []) {
      m[i.ticker] = i.currency;
    }
    return m;
  }, [snapshot]);

  const getDrawerItemBadge = (id: ViewId): number => {
    if (id === "news") return quarantineCount;
    if (id === "watchlist") return suggestedCount;
    return 0;
  };

  return (
    <div className="min-h-screen flex theme-app">
      {/* ==================== DESKTOP COLLAPSIBLE LEFT SIDEBAR (>= lg) ==================== */}
      <aside
        className={`hidden lg:flex flex-col justify-between shrink-0 sticky top-0 h-screen surface-sidebar border-r transition-[width] duration-200 ${
          sidebarCollapsed ? "w-[72px]" : "w-[248px]"
        }`}
      >
        <div className="p-3 space-y-4 overflow-y-auto no-scrollbar">
          {/* Brand + Collapse Button */}
          <div className={`flex items-center ${sidebarCollapsed ? "justify-center" : "justify-between"} gap-2 px-1`}>
            <button
              type="button"
              onClick={() => navigateTo("brief")}
              className="flex items-center gap-2.5 min-w-0 text-left"
              title="Money Flow Radar"
            >
              <div className="w-8 h-8 shrink-0 rounded-lg bg-gradient-to-br from-emerald-400 to-teal-500 flex items-center justify-center font-mono font-bold text-slate-950 text-xs shadow-sm">
                MF
              </div>
              {!sidebarCollapsed && (
                <div className="min-w-0 leading-tight">
                  <div className="text-sm font-bold text-white tracking-tight truncate">Money Flow</div>
                  <div className="text-[11px] text-slate-400 truncate">Capital Radar</div>
                </div>
              )}
            </button>
            {!sidebarCollapsed && (
              <button
                type="button"
                onClick={() => setSidebarCollapsed(true)}
                title="Ciutkan Sidebar"
                aria-label="Ciutkan Sidebar"
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/70 transition"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
            )}
          </div>

          {sidebarCollapsed && (
            <div className="flex justify-center">
              <button
                type="button"
                onClick={() => setSidebarCollapsed(false)}
                title="Lebarkan Sidebar"
                aria-label="Lebarkan Sidebar"
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/70 transition"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          )}

          {/* Group 1: Harian (4 Core Views) */}
          <div className="space-y-1">
            {!sidebarCollapsed && (
              <div className="px-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Harian</div>
            )}
            {PRIMARY_NAV.map((item) => {
              const Icon = item.icon;
              const active = activeView === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => navigateTo(item.id)}
                  title={item.label}
                  className={`w-full flex items-center ${
                    sidebarCollapsed ? "justify-center px-2" : "justify-between px-2.5"
                  } py-2.5 rounded-xl text-xs transition ${
                    active
                      ? "bg-emerald-500/15 text-emerald-300 font-semibold"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-900/80 font-medium"
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon className={`w-4 h-4 shrink-0 ${active ? "text-emerald-400" : "text-slate-400"}`} />
                    {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Group 2: Riset & Kurasi (6 Secondary Modules) */}
          <div className="space-y-1 pt-2 border-t border-slate-800/80">
            {!sidebarCollapsed && (
              <div className="px-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Riset &amp; Kurasi
              </div>
            )}
            {DRAWER_GROUPS.flatMap((g) => g.items).map((item) => {
              const Icon = item.icon;
              const active = activeView === item.id;
              const badge = getDrawerItemBadge(item.id);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => navigateTo(item.id)}
                  title={item.label}
                  className={`relative w-full flex items-center ${
                    sidebarCollapsed ? "justify-center px-2" : "justify-between px-2.5"
                  } py-2 rounded-xl text-xs transition ${
                    active
                      ? "bg-emerald-500/15 text-emerald-300 font-semibold"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-900/80 font-medium"
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon className={`w-4 h-4 shrink-0 ${active ? "text-emerald-400" : "text-slate-400"}`} />
                    {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                  </span>
                  {badge > 0 &&
                    (sidebarCollapsed ? (
                      <span className="absolute top-1.5 right-2 w-2 h-2 rounded-full bg-amber-400" />
                    ) : (
                      <span className="px-1.5 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/20 text-amber-300">
                        {badge}
                      </span>
                    ))}
                </button>
              );
            })}
          </div>
        </div>

        {/* Sidebar Footer: Pengaturan + Live WIB */}
        <div className="p-3 border-t border-slate-800/80 space-y-2">
          <button
            type="button"
            onClick={() => navigateTo("settings")}
            title="Pengaturan & Akun"
            className={`w-full flex items-center ${
              sidebarCollapsed ? "justify-center px-2" : "gap-2.5 px-2.5"
            } py-2 rounded-xl text-xs transition ${
              activeView === "settings"
                ? "bg-emerald-500/15 text-emerald-300 font-semibold"
                : "text-slate-400 hover:text-slate-100 hover:bg-slate-900/80 font-medium"
            }`}
          >
            <Settings className="w-4 h-4 shrink-0" />
            {!sidebarCollapsed && <span className="truncate">Pengaturan</span>}
          </button>

          <div
            className={`text-[11px] text-slate-400 flex items-center ${
              sidebarCollapsed ? "justify-center" : "gap-2 px-2.5"
            }`}
            title={snapshot?.meta.generated_at_utc ? `Diperbarui ${formatWibTime(snapshot.meta.generated_at_utc)}` : "Memuat..."}
          >
            <span className={`w-2 h-2 rounded-full shrink-0 ${wsConnected ? "bg-emerald-400" : "bg-slate-500"}`} />
            {!sidebarCollapsed && (
              <span className="truncate">
                {snapshot?.meta.generated_at_utc ? formatWibTime(snapshot.meta.generated_at_utc) : "Memuat data..."}
              </span>
            )}
          </div>
        </div>
      </aside>

      {/* ==================== MAIN SHELL COLUMN ==================== */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* SLIM TOP BAR (56px — ZERO overflow on 360px/390px Mobile & clean on Desktop!) */}
        <header className="sticky top-0 z-30 h-14 border-b border-slate-800/80 glass-header">
          <div className="max-w-6xl mx-auto h-full px-3 sm:px-5 flex items-center justify-between gap-2">
            {/* Left: Mobile Drawer Trigger + Active Section Title */}
            <div className="flex items-center gap-2.5 min-w-0">
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                aria-label="Buka menu riset dan pengaturan"
                className={`lg:hidden relative shrink-0 w-9 h-9 rounded-lg border flex items-center justify-center transition ${
                  isInDrawerView
                    ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                    : "bg-slate-900/90 border-slate-800 text-slate-200 hover:bg-slate-800"
                }`}
              >
                <Menu className="w-4 h-4" />
                {drawerHasAttention && (
                  <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-amber-400" />
                )}
              </button>

              <div className="min-w-0 leading-tight">
                <h1 className="text-sm font-bold text-white tracking-tight truncate">{currentMeta.label}</h1>
                <p className="text-[11px] text-slate-400 truncate">
                  <span className="lg:hidden">
                    {snapshot?.meta.generated_at_utc ? formatWibTime(snapshot.meta.generated_at_utc) : "Money Flow Radar"}
                  </span>
                  <span className="hidden lg:inline">{currentMeta.desc}</span>
                </p>
              </div>
            </div>

            {/* Right Utilities (Clean mobile header: Bell only; Desktop adds Refresh + Masuk) */}
            <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
              <button
                type="button"
                onClick={() => navigateTo("alerts")}
                aria-label={`Peringatan Aktif (${alertCount})`}
                title="Peringatan Aktif"
                className={`relative w-9 h-9 rounded-lg border flex items-center justify-center transition ${
                  activeView === "alerts"
                    ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                    : "bg-slate-900/90 border-slate-800 text-slate-200 hover:bg-slate-800"
                }`}
              >
                <Bell className="w-4 h-4" />
                {alertCount > 0 && (
                  <span className="badge-alert-count absolute -top-1 -right-1 min-w-[17px] h-[17px] px-1 rounded-full text-[10px] font-bold font-mono flex items-center justify-center leading-none">
                    {alertCount}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => loadData(true)}
                disabled={loading}
                aria-label="Perbarui data pasar"
                title="Perbarui data pasar"
                className="hidden sm:inline-flex w-9 h-9 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 items-center justify-center transition disabled:opacity-50"
              >
                <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
              </button>

              {user ? (
                <button
                  type="button"
                  onClick={() => signOutUser()}
                  title={`Masuk sebagai ${user.email} — klik untuk keluar`}
                  className="hidden lg:inline-flex px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 items-center gap-1.5 transition"
                >
                  <span className="w-2 h-2 rounded-full bg-emerald-400" />
                  <span className="max-w-[90px] truncate">{user.email?.split("@")[0]}</span>
                  <LogOut className="w-3.5 h-3.5 text-slate-400" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleGoogleSignIn}
                  className="hidden lg:inline-flex px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500 hover:bg-emerald-400 text-slate-950 items-center gap-1.5 transition"
                >
                  <LogIn className="w-3.5 h-3.5" />
                  Masuk
                </button>
              )}
            </div>
          </div>
        </header>

        {/* Auth Notice Banner (only when needed) */}
        {(authError || (isEmbedded && !user)) && (
          <div className="border-b border-amber-500/25 bg-amber-950/30">
            <div className="max-w-6xl mx-auto px-4 py-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-200">
              <span>{authError || "Untuk masuk Google & menyimpan perubahan, buka langsung di tab browser baru."}</span>
              <a
                href={typeof window !== "undefined" ? window.location.href : "https://money-flow-radar.cloud.run"}
                target="_blank"
                rel="noopener noreferrer"
                className="font-semibold underline text-amber-300 hover:text-white"
              >
                Buka di Tab Baru
              </a>
            </div>
          </div>
        )}

        {/* Native-feeling Pull-to-Refresh for iOS & Android Home Screen PWA */}
        <PullToRefresh onRefresh={handlePullRefresh} disabled={drawerOpen || Boolean(selectedInst)} />

        {/* ==================== MAIN VIEWPORT CONTENT ==================== */}
        <main className="max-w-6xl w-full mx-auto px-3 sm:px-5 py-4 sm:py-6 pb-28 lg:pb-10 space-y-5 flex-1">
          {error && (
            <div className="surface-card rounded-2xl p-4 border-rose-500/35 flex items-start gap-3 text-sm text-rose-200">
              <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold text-rose-200">Koneksi Data Pasar Terganggu</p>
                <p className="text-xs text-rose-300/90 mt-0.5">
                  {error} ({API_BASE || "proxy lokal"}). Coba perbarui data.
                </p>
              </div>
            </div>
          )}

          {/* ==================== VIEW 1: AI BRIEF (Home / Bottom Tab 1) ==================== */}
          {activeView === "brief" && (
            <section className="space-y-4">
              {snapshot?.macro_plumbing && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  {plumbingOrder
                    .filter((item) => briefPulseKeys.includes(item.key))
                    .map((item) => {
                      const m = snapshot.macro_plumbing[item.key];
                      if (!m || typeof m !== "object" || m.value == null) return null;
                      const stressed = item.stress(m.value);
                      return (
                        <div
                          key={item.key}
                          className={`px-3.5 py-2.5 rounded-xl border ${
                            stressed ? "bg-rose-950/25 border-rose-500/35" : "bg-slate-900/65 border-slate-800/80"
                          }`}
                        >
                          <span className="text-xs text-slate-400 block truncate">{item.label}</span>
                          <span
                            className={`font-mono font-bold text-sm sm:text-base tabular-nums mt-0.5 block ${
                              stressed ? "text-rose-200" : "text-white"
                            }`}
                          >
                            {formatPlumbingValue(item.key, m.value, item.suffix)}
                          </span>
                        </div>
                      );
                    })}
                </div>
              )}

              <AIBriefSection
                ai={ai}
                baseCurrency={baseCurrency}
                onNavigate={(v) => navigateTo(v)}
              />
            </section>
          )}

          {/* ==================== VIEW 2: RADAR PELUANG (Bottom Tab 2) ==================== */}
          {activeView === "radar" && (
            <section className="space-y-5">
              {/* 8-Card Macro Pulse */}
              {snapshot?.macro_plumbing && (
                <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2">
                  {plumbingOrder.map((item) => {
                    const m = snapshot.macro_plumbing[item.key];
                    if (!m || typeof m !== "object" || m.value == null) return null;
                    const stressed = item.stress(m.value);
                    return (
                      <div
                        key={item.key}
                        className={`px-3 py-2.5 rounded-xl border ${
                          stressed ? "bg-rose-950/25 border-rose-500/35" : "bg-slate-900/65 border-slate-800/80"
                        }`}
                      >
                        <span className="text-[11px] text-slate-400 block truncate">{item.label}</span>
                        <span
                          className={`font-mono font-bold text-sm tabular-nums mt-0.5 block ${
                            stressed ? "text-rose-200" : "text-white"
                          }`}
                        >
                          {formatPlumbingValue(item.key, m.value, item.suffix)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Summary + Verdict Pills */}
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="text-base sm:text-lg font-bold text-white tracking-tight">
                    Radar Peluang Lintas Aset ({filteredInstruments.length} Instrumen)
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Risiko disesuaikan mata uang {baseCurrency}. Ketuk aset untuk melihat area beli, batas stop, dan dampak kurs.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 tabular-nums">
                    Beli: {verdictCounts.buy}
                  </span>
                  <span className="px-2.5 py-1 rounded-full text-xs font-semibold bg-sky-500/15 text-sky-300 border border-sky-500/30 tabular-nums">
                    Pantau: {verdictCounts.watch}
                  </span>
                  <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-800/90 text-slate-300 border border-slate-700/80 tabular-nums">
                    Tunggu: {verdictCounts.wait}
                  </span>
                </div>
              </div>

              {/* Search + Bucket Filter + Verdict + Sort */}
              <div className="space-y-2.5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                  <div className="relative w-full sm:w-72">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Cari ticker / nama (BBCA, Gold)..."
                      aria-label="Cari instrumen"
                      className="w-full pl-9 pr-8 py-2 rounded-xl bg-slate-900/90 border border-slate-800 text-xs text-white placeholder:text-slate-500"
                    />
                    {searchQuery && (
                      <button
                        type="button"
                        onClick={() => setSearchQuery("")}
                        aria-label="Hapus pencarian"
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex rounded-lg border border-slate-800 bg-slate-900/80 p-0.5 text-xs">
                      {[
                        { k: "ALL", l: "Semua" },
                        { k: "BUY", l: "Beli" },
                        { k: "WATCH", l: "Pantau" },
                        { k: "WAIT", l: "Tunggu" },
                      ].map((vf) => (
                        <button
                          key={vf.k}
                          type="button"
                          onClick={() => setVerdictFilter(vf.k)}
                          className={`px-2.5 py-1 rounded-md font-medium transition ${
                            verdictFilter === vf.k
                              ? "bg-sky-500/20 text-sky-300 font-semibold"
                              : "text-slate-400 hover:text-white"
                          }`}
                        >
                          {vf.l}
                        </button>
                      ))}
                    </div>

                    <select
                      aria-label="Urutkan instrumen"
                      value={sortBy}
                      onChange={(e) => setSortBy(e.target.value as SortKey)}
                      className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-200"
                    >
                      <option value="opportunity">Urut: Skor Peluang</option>
                      <option value="momentum">Urut: Momentum Tertinggi</option>
                      <option value="risk_low">Urut: Risiko Terendah</option>
                    </select>
                  </div>
                </div>

                {/* Horizontally scrollable category pills on mobile */}
                <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
                  {[
                    { k: "ALL", l: "Semua Aset" },
                    { k: "CAPITAL_PRESERVATION", l: "Preservasi Modal" },
                    { k: "EARLY_CAPITAL_ROTATION", l: "Rotasi Awal" },
                    { k: "INDONESIA_ROTATION", l: "Saham Indonesia" },
                    { k: "SPECULATIVE_ASYMMETRIC", l: "Spekulatif" },
                  ].map((f) => (
                    <button
                      key={f.k}
                      type="button"
                      onClick={() => setBucketFilter(f.k)}
                      className={`shrink-0 px-3 py-1.5 rounded-lg text-xs font-medium border transition ${
                        bucketFilter === f.k
                          ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40 font-semibold"
                          : "bg-slate-900/70 text-slate-400 border-slate-800 hover:text-slate-200"
                      }`}
                    >
                      {f.l}
                    </button>
                  ))}
                </div>
              </div>

              {/* Chart: Top 10 Scores */}
              {filteredInstruments.length > 0 && (
                <div className="surface-card rounded-2xl p-4 sm:p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                    <h3 className="text-sm font-semibold text-slate-200">
                      Perbandingan Skor {Math.min(10, filteredInstruments.length)} Instrumen Teratas
                    </h3>
                    <span className="text-xs text-slate-400">Skala 0–100 (Risiko lebih rendah lebih aman)</span>
                  </div>
                  <RadarScoresChart instruments={filteredInstruments} theme={resolvedTheme} />
                  {filteredInstruments.slice(0, 10).some((i) => momentumCompleteness(i)?.isComplete === false) && (
                    <p className="text-[11px] text-amber-300 mt-2">
                      * Momentum parsial: riwayat harga atau data pembanding belum lengkap.
                    </p>
                  )}
                </div>
              )}

              {/* Empty state */}
              {filteredInstruments.length === 0 ? (
                <div className="surface-card rounded-2xl p-8 text-center text-sm text-slate-400">
                  Tidak ada instrumen yang cocok dengan filter atau pencarian Anda.
                </div>
              ) : (
                <>
                  {/* MOBILE CARD LIST (< md — zero horizontal table scroll, decision badges front & center!) */}
                  <div className="md:hidden space-y-2.5">
                    {filteredInstruments.map((inst) => {
                      const live = liveTicks[inst.ticker] || inst.live_tick;
                      const dispPrice = live ? live.price : inst.price_action.last_close;
                      const momentum = momentumCompleteness(inst);
                      return (
                        <button
                          key={inst.ticker}
                          type="button"
                          onClick={() => setSelectedInst(inst)}
                          className="w-full text-left surface-card rounded-xl p-3.5 hover:border-emerald-500/40 transition space-y-2.5"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="font-mono font-bold text-sm text-white">
                                  {cleanTicker(inst.ticker)}
                                </span>
                                {isIndonesianInstrument(inst) && (
                                  <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-slate-800 text-slate-300">
                                    ID
                                  </span>
                                )}
                                {inst.is_custom && (
                                  <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-300">
                                    Watchlist
                                  </span>
                                )}
                              </div>
                              <p className="text-xs text-slate-400 truncate mt-0.5">{inst.name}</p>
                            </div>
                            <span
                              className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-semibold border whitespace-nowrap ${verdictBadge(
                                inst.verdict
                              )}`}
                            >
                              {formatVerdictLabel(inst.verdict)}
                            </span>
                          </div>

                          <div className="grid grid-cols-3 gap-2 pt-2.5 border-t border-slate-800/80 text-xs">
                            <div>
                              <span className="text-slate-400 block text-[11px]">Harga Asli</span>
                              <span className="font-mono font-semibold tabular-nums text-slate-100 block mt-0.5">
                                {formatPrice(dispPrice, inst.currency)}
                              </span>
                            </div>
                            <div>
                              <span className="text-slate-400 block text-[11px]">Peluang / Risiko</span>
                              <span className="font-mono tabular-nums font-semibold block mt-0.5">
                                <span className="text-emerald-400">{inst.scores.opportunity_score ?? "-"}</span>
                                <span className="text-slate-600"> / </span>
                                <span className="text-rose-400">{inst.scores.risk_score ?? "-"}</span>
                              </span>
                            </div>
                            <div className="text-right">
                              <span className="text-slate-400 block text-[11px]">Arus 20H</span>
                              <span
                                className={`font-medium block mt-0.5 ${
                                  inst.flow_and_positioning.flow_20d_status === "POSITIVE"
                                    ? "text-emerald-400"
                                    : inst.flow_and_positioning.flow_20d_status === "NEGATIVE"
                                    ? "text-rose-400"
                                    : "text-slate-300"
                                }`}
                              >
                                {formatFlowStatusLabel(inst.flow_and_positioning.flow_20d_status)}
                              </span>
                            </div>
                          </div>
                          {momentum && (
                            <p className="text-[11px] text-slate-400">
                              Momentum{" "}
                              <span className="font-mono tabular-nums font-semibold text-sky-300">
                                {inst.scores.momentum_score}
                              </span>
                              <span className={momentum.isComplete ? "text-slate-400" : "text-amber-300"}>
                                {" "}
                                · {momentum.shortLabel}
                              </span>
                            </p>
                          )}
                        </button>
                      );
                    })}
                  </div>

                  {/* DESKTOP SCREENER TABLE (>= md) */}
                  <div className="hidden md:block surface-card rounded-2xl overflow-hidden">
                    <div className="overflow-x-auto slim-scroll">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold bg-slate-950/50">
                            <th className="py-3.5 px-4">Instrumen</th>
                            <th className="py-3.5 px-4">Harga Asli</th>
                            <th className="py-3.5 px-4">Peluang / Mom / Risiko</th>
                            <th className="py-3.5 px-4">Arus 20 Hari</th>
                            <th className="py-3.5 px-4">Risk / Reward</th>
                            <th className="py-3.5 px-4">Keyakinan</th>
                            <th className="py-3.5 px-4 text-right">Rekomendasi</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {filteredInstruments.map((inst) => {
                            const live = liveTicks[inst.ticker] || inst.live_tick;
                            const dispPrice = live ? live.price : inst.price_action.last_close;
                            const momentum = momentumCompleteness(inst);
                            return (
                              <tr
                                key={inst.ticker}
                                onClick={() => setSelectedInst(inst)}
                                className="hover:bg-slate-900/70 cursor-pointer transition"
                              >
                                <td className="py-3.5 px-4">
                                  <div className="flex items-center gap-2">
                                    <span className="font-bold font-mono text-white text-sm">
                                      {cleanTicker(inst.ticker)}
                                    </span>
                                    {inst.is_custom && (
                                      <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-300">
                                        Watchlist
                                      </span>
                                    )}
                                  </div>
                                  <span className="text-xs text-slate-400 block mt-0.5 line-clamp-1">{inst.name}</span>
                                </td>
                                <td className="py-3.5 px-4 font-mono tabular-nums">
                                  <span className="text-slate-100 font-semibold block">
                                    {formatPrice(dispPrice, inst.currency)}
                                  </span>
                                  <span
                                    className={`text-[11px] font-sans ${
                                      inst.price_action.is_stale ? "text-rose-400" : "text-slate-400"
                                    }`}
                                  >
                                    {live ? "Live" : formatShortDate(inst.price_action.observation_date)}
                                  </span>
                                </td>
                                <td className="py-3.5 px-4 font-mono tabular-nums">
                                  <span className="text-emerald-400 font-bold">{inst.scores.opportunity_score ?? "-"}</span>
                                  <span className="text-slate-600 mx-1">/</span>
                                  <span className="text-sky-300">{inst.scores.momentum_score ?? "-"}</span>
                                  <span className="text-slate-600 mx-1">/</span>
                                  <span className="text-rose-400">{inst.scores.risk_score ?? "-"}</span>
                                  {momentum && !momentum.isComplete && (
                                    <span className="block text-[11px] font-sans text-amber-300 mt-0.5" title={momentum.detail}>
                                      Momentum {momentum.shortLabel.toLowerCase()}
                                    </span>
                                  )}
                                </td>
                                <td className="py-3.5 px-4">
                                  <span
                                    className={`text-xs font-medium ${
                                      inst.flow_and_positioning.flow_20d_status === "POSITIVE"
                                        ? "text-emerald-400"
                                        : inst.flow_and_positioning.flow_20d_status === "NEGATIVE"
                                        ? "text-rose-400"
                                        : "text-slate-300"
                                    }`}
                                  >
                                    {formatFlowStatusLabel(inst.flow_and_positioning.flow_20d_status)}
                                  </span>
                                </td>
                                <td className="py-3.5 px-4 font-mono tabular-nums text-slate-300">
                                  {inst.bucket === "CAPITAL_PRESERVATION"
                                    ? "Pendapatan Tetap"
                                    : `${inst.execution_levels.rr_current ?? "-"} / ${inst.execution_levels.rr_pullback ?? "-"} / ${inst.execution_levels.rr_breakout ?? "-"}`}
                                </td>
                                <td className="py-3.5 px-4 text-slate-300">
                                  {formatConfidenceLabel(inst.scores.evidence_confidence)}
                                </td>
                                <td className="py-3.5 px-4 text-right">
                                  <span
                                    className={`inline-block px-2.5 py-1 rounded-full text-[11px] font-semibold border whitespace-nowrap ${verdictBadge(
                                      inst.verdict
                                    )}`}
                                  >
                                    {formatVerdictLabel(inst.verdict)}
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}

              {/* Collapsible Methodology */}
              <details className="disclosure">
                <summary className="text-xs font-semibold text-slate-300 hover:text-white">
                  Cara Kerja Penilaian &amp; Aturan Pengaman Risiko
                </summary>
                <div className="px-5 pb-5 pt-3 border-t border-slate-800/70 grid grid-cols-1 md:grid-cols-3 gap-4 text-xs text-slate-300 leading-relaxed">
                  <div>
                    <p className="font-semibold text-emerald-300 mb-1">Skor Peluang (0–100)</p>
                    <p>
                      Menggabungkan bobot 35% arus modal, 35% rasio imbal hasil terhadap risiko (R:R), dan 30% kekuatan
                      fundamental. Rekomendasi Beli mensyaratkan skor minimal 75 dan R:R minimal 2,0.
                    </p>
                  </div>
                  <div>
                    <p className="font-semibold text-sky-300 mb-1">Skor Momentum &amp; Area Beli</p>
                    <p>
                      Mengukur kekuatan relatif terhadap indeks acuan (20, 60, dan 120 hari) serta struktur tren harga. Area
                      Pullback, Breakout, dan batas Stop dihitung berbasis volatilitas harian (ATR).
                    </p>
                  </div>
                  <div>
                    <p className="font-semibold text-rose-300 mb-1">Skor Risiko &amp; Pengaman</p>
                    <p>
                      Memperhitungkan volatilitas/durasi, risiko kebijakan &amp; nilai tukar, serta likuiditas. Instrumen
                      dengan R:R di bawah 1,5 atau data tertunda otomatis ditahan ke status Tunggu. Skor risiko 80 ke atas
                      menahan rekomendasi Beli menjadi Pantau.
                    </p>
                  </div>
                </div>
              </details>
            </section>
          )}

          {/* ==================== VIEW 3: BEI & SBN (Bottom Tab 3 — Focused Local Market) ==================== */}
          {activeView === "indonesia" && snapshot && (
            <section className="space-y-5">
              {snapshot.indonesia_deep_dive && (
                <>
                  {/* 6 Consistent Indonesian-Locale KPI Cards */}
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 sm:gap-3">
                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">IHSG Terkini</span>
                      <span className="text-base sm:text-lg font-bold font-mono tabular-nums text-white mt-0.5 block">
                        {formatIdNumber(snapshot.indonesia_deep_dive.macro_kpis.ihsg_close, 1)}
                      </span>
                      <span className="block text-[11px] text-slate-400 mt-0.5 font-mono tabular-nums">
                        1H{" "}
                        <span
                          className={
                            snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct >= 0
                              ? "text-emerald-400"
                              : "text-rose-400"
                          }
                        >
                          {formatPctId(snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct, true, 2)}
                        </span>{" "}
                        · YTD {formatPctId(snapshot.indonesia_deep_dive.macro_kpis.ihsg_ytd_pct, false, 1)}
                      </span>
                    </div>

                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">Arus Asing BEI (All Market)</span>
                      <span
                        className={`text-base sm:text-lg font-bold font-mono tabular-nums mt-0.5 block ${
                          snapshot.indonesia_deep_dive.macro_kpis.net_foreign_1d_idr_b >= 0
                            ? "text-emerald-400"
                            : "text-rose-400"
                        }`}
                      >
                        {formatIdrBillions(snapshot.indonesia_deep_dive.macro_kpis.net_foreign_1d_idr_b)}
                      </span>
                      <span className="block text-[11px] text-slate-400 mt-0.5 font-mono tabular-nums">
                        YTD {formatIdrTrillions(snapshot.indonesia_deep_dive.macro_kpis.net_foreign_ytd_idr_t)}
                      </span>
                    </div>

                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">BI-Rate / SBN 10Y</span>
                      <span className="text-base sm:text-lg font-bold font-mono tabular-nums text-amber-300 mt-0.5 block">
                        {formatPctId(snapshot.indonesia_deep_dive.macro_kpis.bi_rate_pct, false, 2)} /{" "}
                        {formatPctId(snapshot.indonesia_deep_dive.macro_kpis.sbn_10y_yield_pct, false, 2)}
                      </span>
                      <span className="block text-[11px] text-slate-400 mt-0.5 tabular-nums">
                        Selisih{" "}
                        {(() => {
                          const bps = Math.round(
                            (snapshot.indonesia_deep_dive.macro_kpis.sbn_10y_yield_pct -
                              snapshot.indonesia_deep_dive.macro_kpis.bi_rate_pct) *
                              100
                          );
                          return `${bps >= 0 ? "+" : ""}${bps} bps`;
                        })()}
                      </span>
                    </div>

                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">Cadangan Devisa</span>
                      <span className="text-base sm:text-lg font-bold font-mono tabular-nums text-white mt-0.5 block">
                        ${formatIdNumber(snapshot.indonesia_deep_dive.macro_kpis.fx_reserves_usd_b, 1)}B
                      </span>
                      <span className="block text-[11px] text-emerald-400 mt-0.5">Bank Indonesia</span>
                    </div>

                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">Kurs USD / IDR</span>
                      <span className="text-base sm:text-lg font-bold font-mono tabular-nums text-amber-300 mt-0.5 block">
                        Rp {Math.round(snapshot.indonesia_deep_dive.macro_kpis.usdidr).toLocaleString("id-ID")}
                      </span>
                      <span className="block text-[11px] text-slate-400 mt-0.5">Acuan Risiko Kurs</span>
                    </div>

                    <div className="surface-card rounded-xl p-3.5 sm:p-4">
                      <span className="text-xs text-slate-400 block">Asing di SBN</span>
                      <span className="text-base sm:text-lg font-bold font-mono tabular-nums text-emerald-400 mt-0.5 block">
                        Rp 943,2 T
                      </span>
                      <span className="block text-[11px] text-emerald-300 mt-0.5">+Rp 27,1 T bulanan</span>
                    </div>
                  </div>

                  {/* BEI Foreign Flow — Mobile Card List + Desktop Table (100% live & sinkron AI Validator / CSV) */}
                  <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h2 className="text-sm sm:text-base font-bold text-white">
                          Arus Dana Asing Emiten BEI ({snapshot.indonesia_deep_dive.idx_stocks.length})
                        </h2>
                        <p className="text-xs text-slate-400 mt-0.5">
                          Harga terkini, skor &amp; arah arus 20H, serta bukti aliran asing terbaru.
                        </p>
                      </div>
                      <div className="flex items-center gap-3 text-xs">
                        <button
                          type="button"
                          onClick={() => navigateTo("calendar")}
                          className="text-amber-300 hover:underline font-medium"
                        >
                          Kalender &amp; 14 Blacklist →
                        </button>
                        <button
                          type="button"
                          onClick={() => navigateTo("settings")}
                          className="text-sky-300 hover:underline font-medium hidden sm:inline"
                        >
                          Upload CSV →
                        </button>
                      </div>
                    </div>

                    {/* Mobile Cards (< md) */}
                    <div className="md:hidden space-y-2.5">
                      {snapshot.indonesia_deep_dive.idx_stocks.map((st) => {
                        const matchedInst = snapshot.instruments.find((i) => i.ticker === st.ticker) || null;
                        const flowTone =
                          st.flow_20d_status === "POSITIVE"
                            ? "text-emerald-400"
                            : st.flow_20d_status === "NEGATIVE"
                              ? "text-rose-400"
                              : "text-slate-300";
                        const cleanProof = st.has_manual_override
                          ? cleanBackendNote(st.note)
                          : "Belum ada pembaruan arus khusus (netral).";
                        return (
                          <button
                            key={st.ticker}
                            type="button"
                            onClick={() => matchedInst && setSelectedInst(matchedInst)}
                            className="w-full text-left p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80 hover:border-slate-700 transition space-y-2.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span className="font-mono font-bold text-sm text-white">{cleanTicker(st.ticker)}</span>
                                {st.has_manual_override && (
                                  <span className="px-1.5 py-0.5 text-[10px] font-medium rounded bg-sky-500/15 text-sky-300">
                                    Terbaru
                                  </span>
                                )}
                              </div>
                              <span
                                className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${verdictBadge(
                                  st.verdict
                                )}`}
                              >
                                {formatVerdictLabel(st.verdict)}
                              </span>
                            </div>
                            <div className="grid grid-cols-3 gap-2 pt-2 border-t border-slate-800/80 text-xs tabular-nums">
                              <div>
                                <span className="text-[11px] text-slate-400 block">Harga</span>
                                <span className="font-mono font-semibold text-slate-100">
                                  {st.last_close ? formatPrice(st.last_close, "IDR") : "—"}
                                </span>
                              </div>
                              <div>
                                <span className="text-[11px] text-slate-400 block">Skor Arus</span>
                                <span className={`font-mono font-semibold ${flowTone}`}>
                                  {st.flow_score != null ? `${formatIdNumber(st.flow_score, 0)} / 100` : "—"}
                                </span>
                              </div>
                              <div className="text-right">
                                <span className="text-[11px] text-slate-400 block">Arah 20H</span>
                                <span className={`font-semibold ${flowTone}`}>
                                  {formatFlowStatusLabel(st.flow_20d_status)}
                                </span>
                              </div>
                            </div>
                            <p className="text-[11px] text-slate-400 leading-relaxed line-clamp-2 pt-1.5 border-t border-slate-800/60">
                              {cleanProof}
                            </p>
                          </button>
                        );
                      })}
                    </div>

                    {/* Desktop Table (>= md) */}
                    <div className="hidden md:block overflow-x-auto slim-scroll">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold">
                            <th className="py-2.5 px-2.5">Saham</th>
                            <th className="py-2.5 px-2.5 text-right">Harga</th>
                            <th className="py-2.5 px-2.5 text-right">Skor Arus</th>
                            <th className="py-2.5 px-2.5">Arah 20H</th>
                            <th className="py-2.5 px-2.5">Bukti Arus Terbaru</th>
                            <th className="py-2.5 px-2.5 text-right">Rekomendasi</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {snapshot.indonesia_deep_dive.idx_stocks.map((st) => {
                            const matchedInst = snapshot.instruments.find((i) => i.ticker === st.ticker) || null;
                            const flowTone =
                              st.flow_20d_status === "POSITIVE"
                                ? "text-emerald-400"
                                : st.flow_20d_status === "NEGATIVE"
                                  ? "text-rose-400"
                                  : "text-slate-300";
                            const cleanProof = st.has_manual_override
                              ? cleanBackendNote(st.note)
                              : "Belum ada pembaruan arus khusus (netral).";
                            return (
                              <tr
                                key={st.ticker}
                                onClick={() => matchedInst && setSelectedInst(matchedInst)}
                                className="hover:bg-slate-900/60 transition cursor-pointer"
                              >
                                <td className="py-3 px-2.5 font-mono font-bold text-white whitespace-nowrap">
                                  {cleanTicker(st.ticker)}
                                  {st.has_manual_override && (
                                    <span className="ml-1.5 px-1.5 py-0.5 text-[10px] font-sans font-medium rounded bg-sky-500/15 text-sky-300">
                                      Terbaru
                                    </span>
                                  )}
                                </td>
                                <td className="py-3 px-2.5 text-right font-mono tabular-nums text-slate-100 whitespace-nowrap">
                                  {st.last_close ? formatPrice(st.last_close, "IDR") : "—"}
                                </td>
                                <td className={`py-3 px-2.5 text-right font-mono tabular-nums font-semibold whitespace-nowrap ${flowTone}`}>
                                  {st.flow_score != null ? `${formatIdNumber(st.flow_score, 0)}` : "—"}
                                </td>
                                <td className={`py-3 px-2.5 font-medium whitespace-nowrap ${flowTone}`}>
                                  {formatFlowStatusLabel(st.flow_20d_status)}
                                </td>
                                <td className="py-3 px-2.5 text-slate-400 max-w-md truncate" title={cleanProof}>
                                  {cleanProof}
                                </td>
                                <td className="py-3 px-2.5 text-right">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${verdictBadge(
                                      st.verdict
                                    )}`}
                                  >
                                    {formatVerdictLabel(st.verdict)}
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}

              {/* SBN Bond Calculator */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                <form onSubmit={handleBondCalc} className="lg:col-span-5 surface-card rounded-2xl p-4 sm:p-5 space-y-3.5 text-xs">
                  <h2 className="text-sm font-bold text-white flex items-center gap-2">
                    <Calculator className="w-4 h-4 text-emerald-400" />
                    Simulasi Obligasi Negara (SBN Seri FR)
                  </h2>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Seri SBN</span>
                      <input
                        value={bondForm.series_code}
                        onChange={(e) => setBondForm({ ...bondForm, series_code: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Harga Bersih (%)</span>
                      <input
                        type="number"
                        step="0.01"
                        value={bondForm.clean_price_pct}
                        onChange={(e) => setBondForm({ ...bondForm, clean_price_pct: +e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Bunga Berjalan (%)</span>
                      <input
                        type="number"
                        step="0.01"
                        placeholder="Otomatis"
                        value={bondForm.accrued_interest_pct ?? ""}
                        onChange={(e) =>
                          setBondForm({
                            ...bondForm,
                            accrued_interest_pct: e.target.value === "" ? null : +e.target.value,
                          })
                        }
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Kupon Tahunan (%)</span>
                      <input
                        type="number"
                        step="0.01"
                        value={bondForm.coupon_rate_pct}
                        onChange={(e) => setBondForm({ ...bondForm, coupon_rate_pct: +e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Target Turun Yield (bps)</span>
                      <input
                        type="number"
                        value={bondForm.target_yield_bps}
                        onChange={(e) => setBondForm({ ...bondForm, target_yield_bps: +e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Batas Naik Yield (bps)</span>
                      <input
                        type="number"
                        value={bondForm.stop_yield_bps}
                        onChange={(e) => setBondForm({ ...bondForm, stop_yield_bps: +e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                  </div>
                  {bondError && (
                    <p className="p-2.5 rounded-lg bg-rose-950/40 border border-rose-500/30 text-rose-200">{bondError}</p>
                  )}
                  <button
                    type="submit"
                    disabled={bondLoading}
                    className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold transition"
                  >
                    {bondLoading ? "Menghitung..." : "Hitung Imbal Hasil & Risiko"}
                  </button>
                </form>

                <div className="lg:col-span-7 surface-card rounded-2xl p-4 sm:p-5 flex flex-col justify-between gap-4">
                  {bondResult ? (
                    <>
                      <div className="flex flex-wrap justify-between items-start gap-2 border-b border-slate-800/80 pb-3.5">
                        <div>
                          <h3 className="text-base font-bold text-white">{bondResult.name}</h3>
                          <p className="text-xs text-amber-300/90 mt-1 flex items-center gap-1.5">
                            <Shield className="w-3.5 h-3.5 shrink-0" /> {bondResult.warning}
                          </p>
                        </div>
                        <span
                          className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${verdictBadge(
                            bondResult.verdict
                          )}`}
                        >
                          {formatVerdictLabel(bondResult.verdict)}
                        </span>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                        <div>
                          <span className="text-slate-400 block text-[11px]">Imbal Hasil (YTM)</span>
                          <span className="text-lg font-bold font-mono tabular-nums text-emerald-400">
                            {formatPctId(bondResult.bond_specs.ytm_gross_pct, false, 2)}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[11px]">Harga Kotor</span>
                          <span className="text-lg font-bold font-mono tabular-nums text-white">
                            {formatPctId(
                              bondResult.bond_specs.dirty_price_pct ?? bondResult.bond_specs.clean_price_pct,
                              false,
                              2
                            )}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[11px]">Yield Bersih</span>
                          <span className="text-lg font-bold font-mono tabular-nums text-sky-300">
                            {formatPctId(bondResult.bond_specs.net_current_yield_pct, false, 2)}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[11px]">Durasi</span>
                          <span className="text-lg font-bold font-mono tabular-nums text-amber-300">
                            {formatIdNumber(bondResult.bond_specs.modified_duration_yrs, 2)} thn
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[11px]">Rasio R:R</span>
                          <span className="text-lg font-bold font-mono tabular-nums text-emerald-400">
                            1 : {formatIdNumber(bondResult.scenario_math.risk_reward_ratio, 2)}
                          </span>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-1">
                        <div className="p-3.5 rounded-xl bg-emerald-950/25 border border-emerald-500/25">
                          <p className="font-semibold text-emerald-300">
                            Skenario Target ({bondResult.scenario_math.target_yield_shift_bps} bps →{" "}
                            {formatPctId(bondResult.scenario_math.target_yield_pct, false, 2)})
                          </p>
                          <p className="mt-1 font-mono tabular-nums text-white text-sm">
                            Potensi Return {bondResult.scenario_math.horizon_months} Bln:{" "}
                            {formatPctId(bondResult.scenario_math.target_total_return_net_pct, true, 2)}
                          </p>
                        </div>
                        <div className="p-3.5 rounded-xl bg-rose-950/25 border border-rose-500/25">
                          <p className="font-semibold text-rose-300">
                            Skenario Risiko (+{bondResult.scenario_math.stop_yield_shift_bps} bps →{" "}
                            {formatPctId(bondResult.scenario_math.stop_yield_pct, false, 2)})
                          </p>
                          <p className="mt-1 font-mono tabular-nums text-white text-sm">
                            Penurunan Harga: {formatPctId(bondResult.scenario_math.stop_mtm_drawdown_pct, false, 2)}
                          </p>
                        </div>
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-slate-400">
                      Klik tombol hitung untuk melihat simulasi imbal hasil &amp; risiko obligasi.
                    </p>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* ==================== VIEW 4: ARUS DANA GLOBAL (Bottom Tab 4) ==================== */}
          {activeView === "flows" && snapshot && (
            <section className="space-y-5">
              <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-5">
                <div>
                  <h2 className="text-base sm:text-lg font-bold text-white tracking-tight">
                    Arus Dana Institusi Global
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Laporan mingguan BofA (EPFR), LSEG (Lipper), &amp; ICI.
                  </p>
                </div>

                {combinedFlows.length > 0 && (
                  <>
                    <FlowReconciliationChart items={combinedFlows} theme={resolvedTheme} />

                    {/* Mobile Cards (< md) */}
                    <div className="md:hidden space-y-2.5 pt-3 border-t border-slate-800/70">
                      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Rincian Lengkap ({combinedFlows.length} Laporan)
                      </h3>
                      {combinedFlows.map((r, idx) => (
                        <div
                          key={`${r.provider}-${r.asset_class}-${idx}`}
                          className="p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-2"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <span className="text-[11px] font-medium text-slate-400 block">{r.provider}</span>
                              <span className="text-sm font-semibold text-white block leading-snug">
                                {formatFundAssetClassLabel(r.asset_class)}
                              </span>
                              <span className="text-[11px] text-slate-400">{r.period}</span>
                            </div>
                            <div className="text-right shrink-0 font-mono tabular-nums">
                              <span
                                className={`text-sm font-bold block ${
                                  r.net_flow_usd_b >= 0 ? "text-emerald-400" : "text-rose-400"
                                }`}
                              >
                                {formatUsdBillions(r.net_flow_usd_b)}
                              </span>
                              <span className="text-[11px] font-sans text-slate-400">
                                {r.dimension === "STOCK" ? "Total Saldo" : "Mingguan"}
                              </span>
                            </div>
                          </div>
                          {r.interpretation && (
                            <p className="text-xs text-slate-300 leading-relaxed pt-1.5 border-t border-slate-800/70">
                              {r.interpretation}
                            </p>
                          )}
                        </div>
                      ))}
                    </div>

                    {/* Desktop Table (>= md) */}
                    <div className="hidden md:block overflow-x-auto slim-scroll pt-3 border-t border-slate-800/70">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold">
                            <th className="py-3 px-3">Sumber</th>
                            <th className="py-3 px-3">Kelas Aset &amp; Periode</th>
                            <th className="py-3 px-3">Jenis</th>
                            <th className="py-3 px-3 text-right">Arus Bersih</th>
                            <th className="py-3 px-3">Interpretasi</th>
                            <th className="py-3 px-3 text-right">Keyakinan</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {combinedFlows.map((r, idx) => (
                            <tr key={`${r.provider}-${r.asset_class}-${idx}`} className="hover:bg-slate-900/60 transition">
                              <td className="py-3 px-3 font-medium text-slate-300 whitespace-nowrap">{r.provider}</td>
                              <td className="py-3 px-3">
                                <span className="font-semibold text-white block">
                                  {formatFundAssetClassLabel(r.asset_class)}
                                </span>
                                <span className="text-[11px] text-slate-400">{r.period}</span>
                              </td>
                              <td className="py-3 px-3 whitespace-nowrap">
                                <span className="px-2 py-0.5 rounded-md text-[11px] font-medium bg-slate-900 text-slate-300 border border-slate-800">
                                  {r.dimension === "STOCK" ? "Total Saldo" : "Mingguan"}
                                </span>
                              </td>
                              <td className="py-3 px-3 font-mono font-bold tabular-nums text-right whitespace-nowrap">
                                <span className={r.net_flow_usd_b >= 0 ? "text-emerald-400" : "text-rose-400"}>
                                  {formatUsdBillions(r.net_flow_usd_b)}
                                </span>
                                {r.stock_usd_t != null && (
                                  <span className="block text-[11px] font-normal text-amber-300">
                                    Saldo ${r.stock_usd_t}T
                                  </span>
                                )}
                              </td>
                              <td className="py-3 px-3 text-slate-300 max-w-md leading-relaxed">{r.interpretation}</td>
                              <td className="py-3 px-3 text-right text-slate-400 whitespace-nowrap">
                                {formatConfidenceLabel(r.confidence)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </div>

              <details className="disclosure">
                <summary className="text-sm font-semibold text-slate-200 hover:text-white">
                  Tambah Data Arus Dana Mingguan Secara Manual
                </summary>
                <form onSubmit={handleFundFlowSubmit} className="px-5 pb-5 pt-4 border-t border-slate-800/70 space-y-4 text-xs">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Penyedia Laporan</span>
                      <input
                        value={fundForm.provider}
                        onChange={(e) => setFundForm({ ...fundForm, provider: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Kelas Aset / Wilayah</span>
                      <input
                        value={fundForm.asset_class}
                        onChange={(e) => setFundForm({ ...fundForm, asset_class: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Arus Bersih (Miliar USD)</span>
                      <input
                        type="number"
                        step="0.01"
                        value={fundForm.net_flow_usd_b}
                        onChange={(e) => setFundForm({ ...fundForm, net_flow_usd_b: +e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Cakupan Data</span>
                      <input
                        value={fundForm.universe_note}
                        onChange={(e) => setFundForm({ ...fundForm, universe_note: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                      />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Interpretasi Ringkas</span>
                      <input
                        value={fundForm.interpretation}
                        onChange={(e) => setFundForm({ ...fundForm, interpretation: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                      />
                    </label>
                  </div>
                  <div className="flex items-center gap-3">
                    <button
                      type="submit"
                      className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold transition"
                    >
                      Simpan ke Rekonsiliasi
                    </button>
                    {fundMsg && <p className="text-emerald-300">{fundMsg}</p>}
                  </div>
                </form>
              </details>
            </section>
          )}

          {/* ==================== VIEW 5: MAKRO & CFTC COT (Drawer Module) ==================== */}
          {activeView === "macro" && snapshot && (
            <section className="space-y-6">
              {snapshot.matrix_4d && (
                <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
                  <div>
                    <h2 className="text-base sm:text-lg font-bold text-white tracking-tight">
                      Matriks 4 Dimensi Lintas Aset
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Memisahkan saldo kepemilikan, arus dana terbaru, posisi institusi, dan pergerakan harga.
                    </p>
                  </div>

                  {/* Mobile Cards (< md) */}
                  <div className="md:hidden space-y-2.5">
                    {snapshot.matrix_4d.map((row) => (
                      <div key={row.market} className="p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-2 text-xs">
                        <div className="font-bold text-white text-sm">{row.market}</div>
                        <div className="space-y-1.5 pt-1 border-t border-slate-800/70">
                          <p><span className="text-slate-400">Kepemilikan:</span> <span className="text-amber-200/90">{cleanMatrixText(row.stock_ownership)}</span></p>
                          <p><span className="text-slate-400">Arus Dana:</span> <span className="text-emerald-300">{cleanMatrixText(row.net_flow)}</span></p>
                          <p><span className="text-slate-400">Posisi:</span> <span className="text-slate-300">{cleanMatrixText(row.positioning)}</span></p>
                          <p><span className="text-slate-400">Harga:</span> <span className="text-sky-300">{cleanMatrixText(row.price_action)}</span></p>
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* Desktop Table (>= md) */}
                  <div className="hidden md:block overflow-x-auto slim-scroll">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold">
                          <th className="py-3 px-3">Pasar / Aset</th>
                          <th className="py-3 px-3">Kepemilikan / Saldo</th>
                          <th className="py-3 px-3">Arus Dana Terbaru</th>
                          <th className="py-3 px-3">Posisi Institusi</th>
                          <th className="py-3 px-3">Pergerakan Harga</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60">
                        {snapshot.matrix_4d.map((row) => (
                          <tr key={row.market} className="hover:bg-slate-900/60 transition">
                            <td className="py-3 px-3 font-semibold text-white whitespace-nowrap">{row.market}</td>
                            <td className="py-3 px-3 text-amber-200/90 leading-relaxed">{cleanMatrixText(row.stock_ownership)}</td>
                            <td className="py-3 px-3 text-emerald-300 leading-relaxed">{cleanMatrixText(row.net_flow)}</td>
                            <td className="py-3 px-3 text-slate-300 leading-relaxed">{cleanMatrixText(row.positioning)}</td>
                            <td className="py-3 px-3 text-sky-300 leading-relaxed">{cleanMatrixText(row.price_action)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* CFTC COT Komoditas */}
              <div className="space-y-3">
                <div>
                  <h2 className="text-base font-bold text-white">Posisi Institusi Komoditas (CFTC COT)</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Persentil 52 minggu &amp; 3 tahun: skor Produsen/Hedger tinggi saat Spekulan rendah menandai akumulasi nilai.
                  </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
                  {Object.entries(snapshot.cftc_cot).map(([mkt, c]) => (
                    <div key={mkt} className="surface-card rounded-2xl p-4 space-y-3">
                      <div className="flex justify-between items-center">
                        <span className="font-bold text-white text-sm">{mkt}</span>
                        <span className="text-xs font-mono tabular-nums text-emerald-400">
                          Divergensi {formatIdNumber(c.divergence_score, 1)}
                        </span>
                      </div>
                      <div className="space-y-2.5 text-xs">
                        <div>
                          <div className="flex justify-between text-slate-300 mb-1">
                            <span>Dana Spekulan</span>
                            <span className="font-mono tabular-nums">{formatIdNumber(c.managed_money_52w_index, 1)}</span>
                          </div>
                          <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                            <div className="h-full bg-rose-400 rounded-full" style={{ width: `${c.managed_money_52w_index}%` }} />
                          </div>
                        </div>
                        <div>
                          <div className="flex justify-between text-slate-300 mb-1">
                            <span>Produsen &amp; Hedger</span>
                            <span className="font-mono tabular-nums">{formatIdNumber(c.producers_52w_index, 1)}</span>
                          </div>
                          <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-400 rounded-full" style={{ width: `${c.producers_52w_index}%` }} />
                          </div>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* CFTC Financial Futures (TFF) */}
              {snapshot.cftc_tff && Object.keys(snapshot.cftc_tff).length > 0 && (
                <div className="space-y-3">
                  <div>
                    <h2 className="text-base font-bold text-white">Posisi Kontrak Keuangan AS (CFTC TFF)</h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Perbandingan posisi Manajer Aset jangka panjang terhadap Hedge Fund di indeks S&amp;P 500 dan Obligasi AS.
                    </p>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
                    {Object.entries(snapshot.cftc_tff).map(([mkt, t]) => {
                      if (!t || t.error || t.asset_mgr_52w_index == null || t.lev_funds_52w_index == null) return null;
                      return (
                        <div key={mkt} className="surface-card rounded-2xl p-4 space-y-3">
                          <div className="flex justify-between items-center">
                            <span className="font-bold text-white text-sm">{mkt.replace(/_/g, " ")}</span>
                            <span className="text-xs font-mono tabular-nums text-sky-300">
                              Selisih {formatIdNumber(t.divergence_score, 1)}
                            </span>
                          </div>
                          <div className="space-y-2.5 text-xs">
                            <div>
                              <div className="flex justify-between text-slate-300 mb-1">
                                <span>Manajer Aset (Institusi)</span>
                                <span className="font-mono tabular-nums">{formatIdNumber(t.asset_mgr_52w_index, 1)}</span>
                              </div>
                              <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                                <div className="h-full bg-sky-400 rounded-full" style={{ width: `${t.asset_mgr_52w_index}%` }} />
                              </div>
                            </div>
                            <div>
                              <div className="flex justify-between text-slate-300 mb-1">
                                <span>Hedge Fund</span>
                                <span className="font-mono tabular-nums">{formatIdNumber(t.lev_funds_52w_index, 1)}</span>
                              </div>
                              <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                                <div className="h-full bg-amber-400 rounded-full" style={{ width: `${t.lev_funds_52w_index}%` }} />
                              </div>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Indikator Makro & Sumber Resmi */}
              <div className="space-y-3">
                <h2 className="text-base font-bold text-white flex items-center gap-2">
                  <Database className="w-4 h-4 text-sky-400" />
                  Indikator Makro &amp; Sumber Resmi
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {Object.entries(snapshot.macro_plumbing).map(([key, m]) => {
                    if (!m || typeof m !== "object" || !("metric_id" in m)) return null;
                    const deltaLabel = formatWeeklyDelta(m.weekly_flow);
                    return (
                      <div key={key} className="surface-card rounded-xl p-4 flex flex-col justify-between gap-2">
                        <div className="flex justify-between items-center text-[11px] text-slate-400">
                          <span className="font-medium text-slate-300">{formatProviderShort(m.provider)}</span>
                          <span>{formatShortDate(m.observation_date)}</span>
                        </div>
                        <div>
                          <p className="text-xs text-slate-300">{formatMacroMetricLabel(m.metric_id)}</p>
                          <div className="flex items-baseline justify-between gap-2 mt-1">
                            <p className="text-xl font-bold font-mono tabular-nums text-white">
                              {formatUnitClean(m.value, m.unit)}
                            </p>
                            {deltaLabel && (
                              <span
                                className={`text-xs font-mono tabular-nums ${
                                  (m.weekly_flow ?? 0) > 0 ? "text-emerald-400" : "text-rose-400"
                                }`}
                              >
                                {deltaLabel}
                              </span>
                            )}
                          </div>
                        </div>
                        <a
                          href={m.source_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] text-sky-400 hover:underline w-fit"
                        >
                          Sumber Resmi <ArrowUpRight className="w-3 h-3" />
                        </a>
                      </div>
                    );
                  })}
                </div>
              </div>
            </section>
          )}

          {/* ==================== VIEW 6: KRIPTO & DERIVATIF 24 JAM (Drawer Module) ==================== */}
          {activeView === "crypto" && (
            <section className="space-y-4">
              <div className="surface-card rounded-2xl p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white flex items-center gap-2">
                    <Zap className="w-4 h-4 text-amber-300" />
                    Pantauan Kripto &amp; Derivatif Real-Time (24 Jam)
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Dipisah dari Radar agar screener lintas aset tetap fokus. Menampilkan harga langsung, perubahan 24 jam, Funding Rate, dan Open Interest.
                  </p>
                </div>
                <span
                  className={`px-2.5 py-1 rounded-full text-xs font-medium border ${
                    wsConnected
                      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                      : "bg-slate-800 text-slate-400 border-slate-700"
                  }`}
                >
                  {wsConnected ? "Terhubung Langsung" : "Menyambung..."}
                </span>
              </div>

              {Object.keys(liveTicks).length > 0 ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                  {Object.values(liveTicks).map((tk) => {
                    const chg = tk.open_24h ? ((tk.price - tk.open_24h) / tk.open_24h) * 100 : 0;
                    return (
                      <div key={tk.ticker} className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <p className="text-base font-bold font-mono text-white">{tk.ticker.replace("-USD", "")}</p>
                            <p className="text-xs text-slate-400">Kontrak Perpetual 24 Jam</p>
                          </div>
                          <div className="text-right font-mono tabular-nums">
                            <p className="text-base font-bold text-white">{formatPrice(tk.price, "USD")}</p>
                            <p className={`text-xs font-semibold ${chg >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                              {formatPctId(chg, true, 2)}
                            </p>
                          </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3 pt-3 border-t border-slate-800/80 text-xs font-mono tabular-nums">
                          <div>
                            <span className="font-sans text-slate-400 block text-[11px]">Funding Rate</span>
                            <span className="text-slate-200 font-semibold mt-0.5 block">
                              {tk.funding_rate_pct != null ? formatPctId(tk.funding_rate_pct, true, 4) : "-"}
                            </span>
                          </div>
                          <div className="text-right">
                            <span className="font-sans text-slate-400 block text-[11px]">Open Interest</span>
                            <span className="text-slate-200 font-semibold mt-0.5 block">
                              {tk.open_interest != null
                                ? (() => {
                                    const oiUsd = tk.open_interest * tk.price;
                                    return oiUsd >= 1e9
                                      ? `$${(oiUsd / 1e9).toFixed(2)}B`
                                      : `$${(oiUsd / 1e6).toFixed(1)}M`;
                                  })()
                                : "-"}
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="surface-card rounded-2xl p-6 text-center text-xs text-slate-400">
                  Menunggu aliran harga real-time kripto...
                </div>
              )}
            </section>
          )}

          {/* ==================== VIEW 7: KALENDER & RISIKO BEI (Drawer Module) ==================== */}
          {activeView === "calendar" && snapshot?.indonesia_deep_dive && (
            <section className="space-y-5">
              <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
                <div>
                  <h2 className="text-base font-bold text-amber-300 flex items-center gap-2">
                    <Calendar className="w-4 h-4" />
                    Kalender Indeks &amp; Bank Indonesia
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Jadwal penting yang berpotensi memicu volatilitas arus asing dan nilai tukar Rupiah.
                  </p>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  {snapshot.indonesia_deep_dive.index_review_calendar.map((ev, i) => {
                    const parsed = parseCalendarImpact(ev.impact);
                    const sevClass =
                      parsed.severityTone === "error"
                        ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
                        : parsed.severityTone === "warning"
                        ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                        : "bg-sky-500/15 text-sky-300 border-sky-500/30";
                    return (
                      <div key={i} className="p-4 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-1.5">
                        <div className="flex flex-wrap justify-between items-center gap-2 text-[11px]">
                          <span className="text-sky-300 font-semibold">{ev.index_provider}</span>
                          <div className="flex items-center gap-2">
                            {parsed.severityLabel && (
                              <span className={`px-2 py-0.5 rounded-full border font-medium ${sevClass}`}>
                                {parsed.severityLabel}
                              </span>
                            )}
                            <span className="text-amber-300 font-mono">{ev.target_date}</span>
                          </div>
                        </div>
                        <p className="font-semibold text-white text-sm">{ev.event}</p>
                        <p className="text-slate-300 leading-relaxed">{parsed.body}</p>
                      </div>
                    );
                  })}
                </div>
              </div>

              {snapshot.indonesia_deep_dive.hsc_blacklist &&
                snapshot.indonesia_deep_dive.hsc_blacklist.length > 0 && (
                  <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
                    <div>
                      <h2 className="text-base font-bold text-rose-300 flex items-center gap-2">
                        <Shield className="w-4 h-4" />
                        14 Saham BEI Daftar Risiko Konsentrasi Tinggi
                      </h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Otomatis diblokir dari rekomendasi Radar &amp; saran AI untuk menghindari risiko pembekuan bobot indeks global (FTSE Russell &amp; S&amp;P DJI).
                      </p>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
                      {snapshot.indonesia_deep_dive.hsc_blacklist.map((b) => (
                        <div key={b.ticker} className="p-3.5 rounded-xl bg-rose-950/20 border border-rose-500/25">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-bold text-rose-200">{cleanTicker(b.ticker)}</span>
                            <span className="text-[11px] text-slate-400">{b.sector}</span>
                          </div>
                          <p className="text-xs text-slate-300 mt-1 leading-relaxed">{b.risk}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
            </section>
          )}

          {/* ==================== VIEW 8A: BERITA PASAR TERBARU (RSS — Drawer Module) ==================== */}
          {activeView === "rss" && (
            <AIRssFeedSection
              ai={ai}
              onLoadToExtractor={() => {
                setNewsInitialSubTab("manual");
                navigateTo("news");
              }}
            />
          )}

          {/* ==================== VIEW 8B: PUSAT BERITA & VALIDASI AI (Drawer Module) ==================== */}
          {activeView === "news" && (
            <AINewsSection
              ai={ai}
              initialSubTab={newsInitialSubTab}
              onOpenSettings={() => navigateTo("settings")}
              onOpenRss={() => navigateTo("rss")}
            />
          )}

          {/* ==================== VIEW 9: WATCHLIST & SARAN BEI (Drawer Module) ==================== */}
          {activeView === "watchlist" && <AIWatchlistSection ai={ai} />}

          {/* ==================== VIEW 10: CHECKLIST & RIWAYAT (Drawer Module) ==================== */}
          {activeView === "checklist" && (() => {
            const autoMap = Object.fromEntries((snapshot?.checklist_auto || []).map((c) => [c.id, c]));
            const autoList = snapshot?.checklist_auto || [];
            const okCount = autoList.filter((c) => c.status === "OK").length;
            const watchCount = autoList.filter((c) => c.status === "WATCH").length;
            const actionCount = autoList.filter((c) => c.status === "ACTION").length;

            const badgeMeta = (st?: "OK" | "WATCH" | "ACTION") => {
              if (st === "OK") return { label: "Aman", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30" };
              if (st === "ACTION") return { label: "Perlu Cek", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" };
              return { label: "Waspada", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" };
            };

            return (
              <section className="space-y-5">
                <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h2 className="text-base font-bold text-white flex items-center gap-2">
                        <CheckSquare className="w-4 h-4 text-slate-400" />
                        Checklist Rutin Investor
                      </h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Evaluasi otomatis 12 indikator pasar.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      {autoList.length > 0 && (
                        <div className="flex items-center gap-1.5 mr-1">
                          <span className="px-2 py-0.5 rounded-md bg-emerald-500/12 text-emerald-300 border border-emerald-500/25 font-semibold tabular-nums">
                            {okCount} Aman
                          </span>
                          <span className="px-2 py-0.5 rounded-md bg-amber-500/12 text-amber-300 border border-amber-500/25 font-semibold tabular-nums">
                            {watchCount} Waspada
                          </span>
                          {actionCount > 0 && (
                            <span className="px-2 py-0.5 rounded-md bg-rose-500/12 text-rose-300 border border-rose-500/25 font-semibold tabular-nums">
                              {actionCount} Perlu Cek
                            </span>
                          )}
                        </div>
                      )}
                      <span className="font-mono font-semibold text-slate-300 tabular-nums">
                        {doneChecklistCount}/{totalChecklistCount}
                      </span>
                      {autoList.length > 0 && (
                        <button
                          type="button"
                          onClick={applyAutoChecklist}
                          className="px-3 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 font-semibold transition"
                        >
                          Cek Otomatis
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={resetChecklist}
                        className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium transition"
                      >
                        Reset
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
                    {(
                      [
                        { title: "Harian", color: "text-slate-400", items: CHECKLIST_ITEMS.daily },
                        { title: "Mingguan", color: "text-slate-400", items: CHECKLIST_ITEMS.weekly },
                        { title: "Bulanan", color: "text-slate-400", items: CHECKLIST_ITEMS.monthly },
                      ] as const
                    ).map((group) => (
                      <div key={group.title} className="space-y-2.5">
                        <h3 className={`text-xs font-semibold uppercase tracking-wider ${group.color}`}>{group.title}</h3>
                        {group.items.map((item) => {
                          const auto = autoMap[item.id];
                          const b = auto ? badgeMeta(auto.status) : null;
                          return (
                            <label
                              key={item.id}
                              className="flex items-start gap-2.5 p-3 rounded-xl bg-slate-900/70 border border-slate-800/80 cursor-pointer hover:border-slate-700 transition"
                            >
                              <input
                                type="checkbox"
                                checked={!!checkedMap[item.id]}
                                onChange={() => toggleChecklist(item.id)}
                                className="mt-0.5 accent-emerald-500 shrink-0"
                              />
                              <div className="min-w-0 flex-1 space-y-1.5">
                                <div className="flex flex-wrap items-center justify-between gap-1.5">
                                  <span
                                    className={`leading-relaxed font-medium ${
                                      checkedMap[item.id] ? "line-through text-slate-500" : "text-slate-100"
                                    }`}
                                  >
                                    {item.text}
                                  </span>
                                  {b && (
                                    <span className={`px-1.5 py-0.5 rounded-md text-[10px] font-semibold border shrink-0 ${b.cls}`}>
                                      {b.label}
                                    </span>
                                  )}
                                </div>
                                {auto?.summary && (
                                  <p className="text-[11px] text-slate-400 leading-relaxed border-t border-slate-800/70 pt-1.5">
                                    {cleanAiBriefText(auto.summary)}
                                  </p>
                                )}
                              </div>
                            </label>
                          );
                        })}
                      </div>
                    ))}
                  </div>
                </div>

              {history.length > 0 && (
                <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
                  <h3 className="text-sm font-bold text-white">Riwayat Pembaruan Data Pasar ({history.length})</h3>
                  <div className="flex flex-wrap gap-2 text-xs">
                    {history.map((h) => (
                      <span
                        key={h.id}
                        className="px-3 py-1.5 rounded-lg bg-slate-900/80 border border-slate-800 text-slate-300 font-mono tabular-nums"
                      >
                        {formatWibTime(h.generated_at_utc)} · {h.base_currency}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              </section>
            );
          })()}

          {/* ==================== VIEW 11: PERINGATAN AKTIF (Top Bar Bell) ==================== */}
          {activeView === "alerts" && (
            <section className="space-y-5">
              <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                      <Bell className="w-5 h-5 text-emerald-400" />
                      Peringatan Kedekatan Level Penting ({alertCount})
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Deteksi otomatis instrumen dalam jarak 2,5% dari area beli Pullback, Breakout, atau batas Stop Loss.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => navigateTo("settings")}
                    className="text-xs text-emerald-400 hover:underline font-medium inline-flex items-center gap-1"
                  >
                    Atur Notifikasi Push <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>

                {dataHealthWarnings.length > 0 && (
                  <div className="p-4 rounded-xl bg-amber-950/25 border border-amber-500/35 space-y-2 text-xs">
                    <div className="flex items-center gap-2 text-amber-300 font-semibold">
                      <AlertTriangle className="w-4 h-4 shrink-0" />
                      <span>Audit Kualitas Data ({dataHealthWarnings.length} temuan)</span>
                    </div>
                    <ul className="space-y-1.5 text-slate-200 list-disc pl-4 marker:text-amber-400 leading-relaxed">
                      {dataHealthWarnings.map((w, idx) => (
                        <li key={`${w.source}-${w.target}-${idx}`}>{w.message}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {snapshot?.alert_triggers && snapshot.alert_triggers.length > 0 ? (
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5 text-xs">
                    {snapshot.alert_triggers.map((al) => {
                      const ccy = instrumentCurrencyMap[al.ticker] || (al.ticker.endsWith(".JK") ? "IDR" : "USD");
                      return (
                        <div
                          key={`${al.ticker}-${al.trigger_type}`}
                          className={`p-4 rounded-xl border flex flex-col justify-between gap-3 ${
                            al.severity === "RISK"
                              ? "bg-rose-950/25 border-rose-500/35"
                              : al.severity === "OPPORTUNITY"
                              ? "bg-emerald-950/25 border-emerald-500/35"
                              : "bg-sky-950/25 border-sky-500/35"
                          }`}
                        >
                          <div className="space-y-2">
                            <div className="flex justify-between items-center gap-2">
                              <span className="font-mono font-bold text-sm text-white">{cleanTicker(al.ticker)}</span>
                              <span
                                className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${verdictBadge(
                                  al.verdict
                                )}`}
                              >
                                {formatVerdictLabel(al.verdict)}
                              </span>
                            </div>
                            <p className="text-[11px] font-semibold uppercase tracking-wider text-amber-300">
                              {formatAlertTypeLabel(al.trigger_type)}
                            </p>
                            <p className="text-slate-200 leading-relaxed">
                              {cleanAlertMessage(al.message, al.ticker, al.trigger_level, ccy)}
                            </p>
                          </div>
                          <p className="text-[11px] font-mono tabular-nums text-slate-300 pt-2 border-t border-slate-800/70 flex justify-between">
                            <span>Harga: {formatPrice(al.current_price, ccy)}</span>
                            <span className="text-slate-400">Level: {formatPrice(al.trigger_level, ccy)}</span>
                          </p>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="text-sm text-slate-400">
                    Belum ada instrumen yang berada dalam radius 2,5% dari level penting pada pembaruan ini.
                  </p>
                )}
              </div>
            </section>
          )}

          {/* ==================== VIEW 12: PENGATURAN & AKUN (Settings) ==================== */}
          {activeView === "settings" && (
            <section className="space-y-4">
              {/* 1. Akun & Sinkronisasi */}
              <div className="surface-card rounded-2xl p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h2 className="text-sm font-bold text-white">Akun Google &amp; Sinkronisasi Data</h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    {user
                      ? `Masuk sebagai ${user.email}${firestoreSynced ? " · Tersinkronisasi otomatis" : ""}`
                      : "Masuk dengan akun Google untuk menyimpan watchlist, checklist, & menjalankan pembaruan manual."}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => loadData(true)}
                    disabled={loading}
                    className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-700 text-xs font-medium inline-flex items-center gap-1.5 transition disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
                    Perbarui Data Pasar
                  </button>
                  {user ? (
                    <button
                      type="button"
                      onClick={() => signOutUser()}
                      className="px-3.5 py-2 rounded-xl bg-rose-950/40 hover:bg-rose-900/50 text-rose-200 border border-rose-500/30 text-xs font-semibold inline-flex items-center gap-1.5 transition"
                    >
                      <LogOut className="w-3.5 h-3.5" /> Keluar
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={handleGoogleSignIn}
                      className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-semibold inline-flex items-center gap-1.5 transition"
                    >
                      <LogIn className="w-3.5 h-3.5" /> Masuk dengan Google
                    </button>
                  )}
                </div>
              </div>

              {/* 2. Preferensi Investor */}
              <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
                <h2 className="text-sm font-bold text-white">Preferensi Investor</h2>

                <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div>
                    <p className="font-medium text-slate-100">Basis Mata Uang Portofolio</p>
                    <p className="text-slate-400 mt-0.5">Menyesuaikan skor risiko kurs USD/IDR di seluruh Radar.</p>
                  </div>
                  <div className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 font-medium">
                    {(["IDR", "USD"] as BaseCurrency[]).map((ccy) => (
                      <button
                        key={ccy}
                        type="button"
                        onClick={() => setBaseCurrency(ccy)}
                        className={`px-3 py-1.5 rounded-md transition ${
                          baseCurrency === ccy ? "bg-emerald-500/20 text-emerald-300 font-semibold" : "text-slate-400 hover:text-white"
                        }`}
                      >
                        {ccy}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-3.5 border-t border-slate-800/80 text-xs">
                  <div>
                    <p className="font-medium text-slate-100">Tema Tampilan</p>
                    <p className="text-slate-400 mt-0.5">
                      Ikuti pengaturan perangkat ({systemTheme === "dark" ? "saat ini Gelap" : "saat ini Terang"}) atau pilih permanen.
                    </p>
                  </div>
                  <div className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 font-medium">
                    {(
                      [
                        { id: "system", label: "Sistem", Icon: Monitor },
                        { id: "light", label: "Terang", Icon: Sun },
                        { id: "dark", label: "Gelap", Icon: Moon },
                      ] as { id: ThemePreference; label: string; Icon: React.ComponentType<{ className?: string }> }[]
                    ).map(({ id, label, Icon }) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setThemePreference(id)}
                        aria-pressed={themePreference === id}
                        className={`px-2.5 py-1.5 rounded-md transition inline-flex items-center gap-1.5 ${
                          themePreference === id
                            ? "bg-emerald-500/20 text-emerald-300 font-semibold"
                            : "text-slate-400 hover:text-white"
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" />
                        <span>{label}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="space-y-2.5 pt-3.5 border-t border-slate-800/80 text-xs">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-slate-100">Notifikasi Push (PWA)</p>
                      <p className="text-slate-400 mt-0.5 leading-relaxed">
                        Ringkasan pagi 08:00 WIB &amp; peringatan level harga.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={pushBusy}
                        onClick={requestPushNotif}
                        className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 transition disabled:opacity-50"
                      >
                        {pushBusy
                          ? "Memproses..."
                          : pushSubscribed
                            ? "Push Aktif · Perbarui"
                            : formatNotifLabel(notifStatus)}
                      </button>
                      <button
                        type="button"
                        disabled={pushBusy}
                        onClick={handleSendTestPush}
                        className="px-3 py-2 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition disabled:opacity-50"
                      >
                        Tes Notif
                      </button>
                    </div>
                  </div>
                  {pushMsg && (
                    <div className="px-3 py-2 rounded-lg bg-slate-900/90 border border-slate-800 text-emerald-300 text-xs">
                      {pushMsg}
                    </div>
                  )}
                </div>
              </div>

              {/* 3. Koneksi & Model AI */}
              <AIConnectionSettingsCard ai={ai} isSignedIn={!!user} />

              {/* 4. Input Manual & Upload CSV BEI */}
              <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-4 text-xs">
                <div>
                  <h2 className="text-sm font-bold text-white">Input Manual &amp; CSV BEI</h2>
                  <p className="text-slate-400 mt-0.5">
                    Perbarui arus asing emiten BEI secara manual atau lewat file CSV.
                  </p>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 pt-2 border-t border-slate-800/70">
                  <form onSubmit={handleFlowSubmit} className="space-y-3">
                    <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                      <Sliders className="w-4 h-4 text-sky-400" /> Input Manual Per Emiten
                    </h3>
                    <div className="grid grid-cols-2 gap-3">
                      <label className="block">
                        <span className="text-slate-300 block mb-1">Kode Saham</span>
                        <input
                          value={flowForm.ticker}
                          onChange={(e) => setFlowForm({ ...flowForm, ticker: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                        />
                      </label>
                      <label className="block">
                        <span className="text-slate-300 block mb-1">Arah Arus 20 Hari</span>
                        <select
                          value={flowForm.flow_20d_status}
                          onChange={(e) =>
                            setFlowForm({
                              ...flowForm,
                              flow_20d_status: e.target.value as "POSITIVE" | "NEUTRAL" | "NEGATIVE",
                            })
                          }
                          className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                        >
                          <option value="POSITIVE">Arus Masuk</option>
                          <option value="NEUTRAL">Netral</option>
                          <option value="NEGATIVE">Arus Keluar</option>
                        </select>
                      </label>
                      <label className="block">
                        <span className="text-slate-300 block mb-1">Skor Arus (0–100)</span>
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={flowForm.flow_score}
                          onChange={(e) => setFlowForm({ ...flowForm, flow_score: +e.target.value })}
                          className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                        />
                      </label>
                      <label className="block">
                        <span className="text-slate-300 block mb-1">Fundamental (0–100)</span>
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={flowForm.fundamental_score}
                          onChange={(e) => setFlowForm({ ...flowForm, fundamental_score: +e.target.value })}
                          className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                        />
                      </label>
                    </div>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Catatan &amp; Sumber</span>
                      <input
                        value={flowForm.note}
                        onChange={(e) => setFlowForm({ ...flowForm, note: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                      />
                    </label>
                    <button
                      type="submit"
                      className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold transition"
                    >
                      Simpan &amp; Hitung Ulang
                    </button>
                    {flowMsg && <p className="text-emerald-300">{flowMsg}</p>}
                  </form>

                  <div className="space-y-3 border-t lg:border-t-0 lg:border-l border-slate-800/80 pt-4 lg:pt-0 lg:pl-5">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                          <Upload className="w-4 h-4 text-emerald-400" /> Unggah CSV Data Asing BEI
                        </h3>
                        <p className="text-slate-400 mt-1 leading-relaxed">
                          Dukung kolom <span className="font-mono text-slate-300">ticker, net_foreign, note</span> untuk memperbarui beberapa emiten sekaligus.
                        </p>
                      </div>
                      <label className="cursor-pointer shrink-0 px-3 py-2 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 font-semibold inline-flex items-center gap-1.5">
                        <Upload className="w-3.5 h-3.5" /> Pilih CSV
                        <input type="file" accept=".csv,text/csv" onChange={handleBeiCsvUpload} className="hidden" />
                      </label>
                    </div>
                    {csvMsg && <p className="text-sky-300">{csvMsg}</p>}
                    {csvPreview.length > 0 && (
                      <div className="space-y-2.5 pt-2">
                        <div className="max-h-40 overflow-y-auto slim-scroll space-y-1.5">
                          {csvPreview.map((r) => (
                            <div
                              key={r.ticker}
                              className="flex justify-between p-2 rounded-lg bg-slate-900/80 border border-slate-800 font-mono text-[11px]"
                            >
                              <span className="font-bold text-white">{cleanTicker(r.ticker)}</span>
                              <span className="text-sky-300">
                                Skor {r.flow_score} ({formatFlowStatusLabel(r.flow_20d_status)})
                              </span>
                            </div>
                          ))}
                        </div>
                        <button
                          type="button"
                          disabled={csvSaving}
                          onClick={handleSaveCsvBatch}
                          className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold disabled:opacity-50"
                        >
                          {csvSaving ? "Menyimpan..." : `Simpan Semua (${csvPreview.length} Emiten)`}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </section>
          )}
        </main>
      </div>

      {/* ==================== MOBILE FLOATING FROSTED-GLASS BOTTOM DOCK (< lg) ==================== */}
      <div className="lg:hidden fixed inset-x-0 bottom-0 z-30 pointer-events-none px-5 floating-dock-offset">
        <nav
          aria-label="Navigasi harian"
          className="pointer-events-auto max-w-[332px] mx-auto floating-dock rounded-2xl p-1 grid grid-cols-4 gap-0.5"
        >
          {PRIMARY_NAV.map((item) => {
            const Icon = item.icon;
            const active = activeView === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => navigateTo(item.id)}
                aria-current={active ? "page" : undefined}
                className={`flex flex-col items-center justify-center gap-0.5 py-1.5 px-1 rounded-xl border transition ${
                  active
                    ? "text-emerald-300 bg-emerald-500/15 border-emerald-400/25 font-semibold"
                    : "text-slate-300/80 border-transparent hover:text-white hover:bg-slate-800/40 font-medium"
                }`}
              >
                <Icon className={`w-[18px] h-[18px] ${active ? "text-emerald-400" : "text-slate-400"}`} />
                <span className="text-[11px] leading-tight truncate max-w-full">{item.shortLabel}</span>
              </button>
            );
          })}
        </nav>
      </div>

      {/* ==================== MOBILE SLIDE-OVER SIDE DRAWER (ZERO DUPLICATION WITH BOTTOM BAR!) ==================== */}
      {drawerOpen && (
        <div
          onClick={() => setDrawerOpen(false)}
          className="lg:hidden fixed inset-0 z-50 bg-black/65 backdrop-blur-xs flex justify-start"
        >
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="Menu Riset dan Pengaturan"
            onClick={(e) => e.stopPropagation()}
            className="w-[308px] max-w-[86vw] h-full surface-sidebar border-r flex flex-col justify-between p-4 shadow-2xl"
          >
            <div className="space-y-4 overflow-y-auto slim-scroll pr-0.5">
              <div className="flex items-center justify-between pb-3 border-b border-slate-800/80">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-emerald-400 to-teal-500 flex items-center justify-center font-mono font-bold text-slate-950 text-xs">
                    MF
                  </div>
                  <div className="leading-tight">
                    <p className="text-sm font-bold text-white">Riset &amp; Alat Bantu</p>
                    <p className="text-[11px] text-slate-400">Modul lanjutan &amp; kurasi</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  aria-label="Tutup menu"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/80 transition"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {DRAWER_GROUPS.map((group) => (
                <div key={group.title} className="space-y-1">
                  <div className="px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    {group.title}
                  </div>
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    const active = activeView === item.id;
                    const badge = getDrawerItemBadge(item.id);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => navigateTo(item.id)}
                        className={`w-full flex items-center justify-between gap-2 px-2.5 py-2.5 rounded-xl text-left transition ${
                          active
                            ? "bg-emerald-500/15 text-emerald-300 font-semibold"
                            : "text-slate-200 hover:bg-slate-900/80"
                        }`}
                      >
                        <span className="flex items-center gap-2.5 min-w-0">
                          <Icon className={`w-4 h-4 shrink-0 ${active ? "text-emerald-400" : "text-slate-400"}`} />
                          <span className="min-w-0">
                            <span className="text-xs font-semibold block truncate">{item.label}</span>
                            <span className="text-[11px] text-slate-400 font-normal block truncate">{item.desc}</span>
                          </span>
                        </span>
                        {badge > 0 && (
                          <span className="shrink-0 px-1.5 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/20 text-amber-300">
                            {badge}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>

            {/* Pinned Settings Footer */}
            <div className="pt-3 border-t border-slate-800/80 space-y-2">
              <button
                type="button"
                onClick={() => navigateTo("settings")}
                className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-xs font-semibold transition ${
                  activeView === "settings"
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/35"
                    : "bg-slate-900/90 text-slate-100 border border-slate-800 hover:border-slate-700"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Settings className="w-4 h-4 text-emerald-400" />
                  <span>Pengaturan &amp; Akun</span>
                </span>
                <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
              </button>
            </div>
          </aside>
        </div>
      )}

      {/* ==================== INSTRUMENT DETAIL MODAL (Bottom Sheet on Mobile, Centered on Desktop) ==================== */}
      {selectedInst && (
        <div
          onClick={() => setSelectedInst(null)}
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Detail ${cleanTicker(selectedInst.ticker)}`}
            onClick={(e) => e.stopPropagation()}
            className="surface-card rounded-t-2xl sm:rounded-2xl max-w-2xl w-full max-h-[88vh] overflow-y-auto slim-scroll p-5 sm:p-6 border border-slate-700/80 space-y-4 sm:space-y-5 text-xs"
          >
            <div className="flex justify-between items-start gap-3 border-b border-slate-800 pb-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-bold text-white font-mono">{cleanTicker(selectedInst.ticker)}</h3>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${verdictBadge(
                      selectedInst.verdict
                    )}`}
                  >
                    {formatVerdictLabel(selectedInst.verdict)}
                  </span>
                </div>
                <p className="text-sm text-slate-200 mt-0.5">{selectedInst.name}</p>
                <p className="text-xs text-slate-400 mt-1">
                  {formatBucketLabel(selectedInst.bucket)} · {selectedInst.fx_exposure_note}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedInst(null)}
                aria-label="Tutup detail"
                className="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white flex items-center justify-center transition shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-3 gap-2.5 sm:gap-3 font-mono tabular-nums">
              <div className="p-3 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Area Beli Pullback</span>
                <span className="text-emerald-400 font-bold text-sm sm:text-base block mt-0.5">
                  {selectedInst.execution_levels.pullback_entry != null
                    ? formatPrice(selectedInst.execution_levels.pullback_entry, selectedInst.currency)
                    : "N/A"}
                </span>
                <span className="block text-[11px] text-slate-400 mt-0.5">
                  R:R {selectedInst.execution_levels.rr_pullback ?? "-"}
                </span>
              </div>
              <div className="p-3 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Area Breakout</span>
                <span className="text-sky-300 font-bold text-sm sm:text-base block mt-0.5">
                  {selectedInst.execution_levels.breakout_entry != null
                    ? formatPrice(selectedInst.execution_levels.breakout_entry, selectedInst.currency)
                    : "N/A"}
                </span>
                <span className="block text-[11px] text-slate-400 mt-0.5">
                  R:R {selectedInst.execution_levels.rr_breakout ?? "-"}
                </span>
              </div>
              <div className="p-3 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Batas Stop / Target</span>
                <span className="text-rose-400 font-bold text-sm sm:text-base block mt-0.5">
                  {selectedInst.execution_levels.stop_loss != null
                    ? formatPrice(selectedInst.execution_levels.stop_loss, selectedInst.currency)
                    : "N/A"}
                </span>
                <span className="block text-[11px] text-emerald-300 mt-0.5">
                  Target:{" "}
                  {selectedInst.execution_levels.target_2 != null
                    ? formatPrice(selectedInst.execution_levels.target_2, selectedInst.currency)
                    : "-"}
                </span>
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800 space-y-1.5">
              <span className="text-slate-400 font-semibold block">Catatan Arus Dana &amp; Posisi</span>
              <p className="text-slate-200 leading-relaxed">
                {cleanBackendNote(selectedInst.flow_and_positioning.detail)}
              </p>
            </div>

            {selectedMomentum && (
              <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800 space-y-1.5">
                <span className="text-slate-400 font-semibold block">
                  Skor Momentum{" "}
                  <span className="font-mono tabular-nums text-sky-300">{selectedInst.scores.momentum_score}</span>
                  <span className={selectedMomentum.isComplete ? "text-slate-400" : "text-amber-300"}>
                    {" "}
                    · {selectedMomentum.shortLabel}
                  </span>
                </span>
                <p className="text-slate-200 leading-relaxed">{selectedMomentum.detail}</p>
              </div>
            )}

            {selectedInst.scores.risk_gate_triggered && (
              <p className="p-4 rounded-xl bg-rose-950/20 border border-rose-500/25 text-rose-200 leading-relaxed">
                Skor risiko {selectedInst.scores.risk_score} mencapai batas 80, jadi rekomendasi Beli tidak diberikan.
              </p>
            )}

            {selectedInst.fx_carry_simulation && (
              <div className="p-4 rounded-xl bg-amber-950/20 border border-amber-500/25 space-y-2.5">
                <span className="text-amber-200 font-semibold block">
                  Simulasi Dampak Kurs {selectedInst.fx_carry_simulation.pair} (Asumsi Imbal Hasil{" "}
                  {formatPctId(selectedInst.fx_carry_simulation.assumed_asset_carry_pct, false, 1)})
                </span>
                <div className="grid grid-cols-3 gap-2 font-mono tabular-nums">
                  {selectedInst.fx_carry_simulation.scenarios.map((sc) => (
                    <div key={sc.label} className="p-2.5 rounded-lg bg-slate-900/80">
                      <span className="text-slate-400 block text-[11px] font-sans">{sc.label}</span>
                      <span
                        className={`font-bold text-sm block mt-0.5 ${
                          sc.net_return_in_base_pct >= 0 ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        {formatPctId(sc.net_return_in_base_pct, true, 1)}
                      </span>
                      {sc.projected_rate && (
                        <span className="block text-[10px] text-slate-400">
                          Rp {Math.round(sc.projected_rate).toLocaleString("id-ID")}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <details className="disclosure">
              <summary className="text-xs font-semibold text-slate-300 hover:text-white">
                Lihat Rincian Teknikal &amp; Rumus Penilaian
              </summary>
              <div className="px-4 pb-4 pt-3 border-t border-slate-800/70 space-y-2 font-mono text-[11px] text-slate-300">
                <p>
                  EMA 20: {formatPrice(selectedInst.price_action.ema20, selectedInst.currency)} · SMA 50:{" "}
                  {formatPrice(selectedInst.price_action.sma50, selectedInst.currency)} · SMA 200:{" "}
                  {formatPrice(selectedInst.price_action.sma200, selectedInst.currency)}
                </p>
                <p>
                  ATR(14): {formatPrice(selectedInst.price_action.atr14, selectedInst.currency)} · Volatilitas 60H:{" "}
                  {formatPctId(selectedInst.price_action.realized_vol_60d_pct, false, 1)}
                </p>
                <p className="text-sky-300">
                  Kekuatan Relatif (20H / 60H / 120H):{" "}
                  {formatPctId(selectedInst.price_action.relative_strength?.rs_20d, true, 1)} /{" "}
                  {formatPctId(selectedInst.price_action.relative_strength?.rs_60d, true, 1)} /{" "}
                  {formatPctId(selectedInst.price_action.relative_strength?.rs_120d, true, 1)}
                </p>
                {selectedInst.formula_breakdown && (
                  <div className="pt-2 border-t border-slate-800 space-y-1 text-slate-400 font-sans">
                    {selectedInst.formula_breakdown.opportunity && (
                      <p>Peluang: {cleanFormulaText(selectedInst.formula_breakdown.opportunity)}</p>
                    )}
                    {selectedInst.formula_breakdown.momentum && (
                      <p>Momentum: {cleanFormulaText(selectedInst.formula_breakdown.momentum)}</p>
                    )}
                    {selectedInst.formula_breakdown.risk && (
                      <p>Risiko: {cleanFormulaText(selectedInst.formula_breakdown.risk)}</p>
                    )}
                  </div>
                )}
              </div>
            </details>
          </div>
        </div>
      )}
    </div>
  );
}
