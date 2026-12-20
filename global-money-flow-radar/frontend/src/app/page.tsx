"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Bell,
  Calculator,
  Calendar,
  CheckSquare,
  Database,
  Layers,
  LogIn,
  LogOut,
  RefreshCw,
  Shield,
  Sliders,
  Sparkles,
  Upload,
} from "lucide-react";
import { onAuthStateChanged, type User } from "firebase/auth";
import {
  API_BASE,
  calculateBondMath,
  fetchAutoPipelineStatus,
  fetchHealth,
  fetchHistory,
  fetchSnapshot,
  submitFlowOverride,
  submitFundFlowEntry,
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
  formatAlertTypeLabel,
  formatBucketLabel,
  formatConfidenceLabel,
  formatFlowStatusLabel,
  formatIdrBillions,
  formatIdrTrillions,
  formatMacroMetricLabel,
  formatNotifLabel,
  formatPrice,
  formatProviderShort,
  formatShortDate,
  formatUnitClean,
  formatUsdBillions,
  formatVerdictLabel,
  formatWibTime,
} from "@/lib/format";
import { AIStudioTab } from "@/components/AIStudioTab";
import { FlowReconciliationChart, RadarScoresChart } from "@/components/RadarCharts";
import type {
  BaseCurrency,
  ExtractedFlowOverride,
  ExtractedFundFlow,
  FlowReconciliationItem,
  HealthStatus,
  InstrumentItem,
  LiveTick,
  RadarSnapshot,
  SbnBondResult,
  SnapshotHistoryItem,
} from "@/types/radar";

type TabId = "radar" | "flows_lab" | "matrix_4d" | "indonesia" | "alerts" | "ai_studio";
type SortKey = "opportunity" | "momentum" | "risk_low";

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

export default function HomePage() {
  const [baseCurrency, setBaseCurrency] = useState<BaseCurrency>("IDR");
  const [activeTab, setActiveTab] = useState<TabId>("radar");
  const [snapshot, setSnapshot] = useState<RadarSnapshot | null>(null);
  const [_health, setHealth] = useState<HealthStatus | null>(null);
  const [history, setHistory] = useState<SnapshotHistoryItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [quarantineBadge, setQuarantineBadge] = useState<number>(0);

  // Live WebSocket state (dengan exponential backoff)
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [liveTicks, setLiveTicks] = useState<Record<string, LiveTick>>({});

  // Radar filter, sort & detail modal state
  const [bucketFilter, setBucketFilter] = useState<string>("ALL");
  const [verdictFilter, setVerdictFilter] = useState<string>("ALL");
  const [sortBy, setSortBy] = useState<SortKey>("opportunity");
  const [selectedInst, setSelectedInst] = useState<InstrumentItem | null>(null);

  // Bond Math Calculator state (termasuk accrued_interest_pct sesuai PRD v1.1 §6C)
  const [bondForm, setBondForm] = useState({
    series_code: "FR0103",
    clean_price_pct: 91.2,
    coupon_rate_pct: 6.75,
    maturity_date: "2035-07-15",
    tax_rate: 0.1,
    accrued_interest_pct: 2.87,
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

  // Weekly Fund Flow Entry form state (PRD §7.2)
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

  // Monitoring checklist & Firebase Auth / Firestore state
  const [checkedMap, setCheckedMap] = useState<Record<string, boolean>>({});
  const [notifStatus, setNotifStatus] = useState<string>("OFF");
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
      // ignore localStorage errors
    }
    if (typeof window !== "undefined") {
      if ("Notification" in window) {
        setNotifStatus(Notification.permission.toUpperCase());
      }
      try {
        setIsEmbedded(window.self !== window.top);
      } catch {
        setIsEmbedded(true);
      }
    }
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
        // Re-hydrate backend overrides from Firestore after Cloud Run scale-to-zero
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
      const signedUser = await signInWithGoogle();
      return signedUser;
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

  const requestPushNotif = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) {
      setNotifStatus("UNSUPPORTED");
      return;
    }
    const perm = await Notification.requestPermission();
    setNotifStatus(perm.toUpperCase());
    if (perm === "granted" && snapshot?.alert_triggers?.length) {
      new Notification("Global Money Flow Radar", {
        body: `${snapshot.alert_triggers.length} sinyal kedekatan level aktif terdeteksi.`,
      });
    }
  };

  const loadData = useCallback(
    async (force = false) => {
      setLoading(true);
      setError(null);
      try {
        const [snap, h, hist, autoSt] = await Promise.all([
          fetchSnapshot(baseCurrency, force),
          fetchHealth().catch(() => null),
          fetchHistory(10).catch(() => []),
          fetchAutoPipelineStatus().catch(() => null),
        ]);
        setSnapshot(snap);
        if (h) setHealth(h);
        setHistory(hist);
        if (autoSt) setQuarantineBadge((autoSt.quarantine_queue || []).length);
        if (snap.fixed_income_sbn?.length > 0) {
          setBondResult((prev) => prev || snap.fixed_income_sbn[0]);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Gagal terhubung ke server data");
      } finally {
        setLoading(false);
      }
    },
    [baseCurrency]
  );

  useEffect(() => {
    loadData(false);
  }, [baseCurrency, loadData]);

  // WebSocket Live Crypto Connection dengan Exponential Backoff (maks 5 retry)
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

  const filteredInstruments = useMemo(() => {
    if (!snapshot) return [];
    let list =
      bucketFilter === "ALL"
        ? snapshot.instruments
        : snapshot.instruments.filter((i) => i.bucket === bucketFilter);
    if (verdictFilter === "BUY") list = list.filter((i) => i.verdict.startsWith("BUY"));
    else if (verdictFilter === "WATCH") list = list.filter((i) => i.verdict.startsWith("WATCH"));
    else if (verdictFilter === "WAIT") list = list.filter((i) => i.verdict.startsWith("WAIT"));
    return [...list].sort((a, b) => {
      if (sortBy === "momentum") return (b.scores.momentum_score ?? -1) - (a.scores.momentum_score ?? -1);
      if (sortBy === "risk_low") return (a.scores.risk_score ?? 999) - (b.scores.risk_score ?? 999);
      return (b.scores.opportunity_score ?? -1) - (a.scores.opportunity_score ?? -1);
    });
  }, [snapshot, bucketFilter, verdictFilter, sortBy]);

  const verdictCounts = useMemo(() => {
    const inst = snapshot?.instruments || [];
    return {
      buy: inst.filter((i) => i.verdict.startsWith("BUY")).length,
      watch: inst.filter((i) => i.verdict.startsWith("WATCH")).length,
      wait: inst.filter((i) => i.verdict.startsWith("WAIT")).length,
    };
  }, [snapshot]);

  const handleBondCalc = async (e: React.FormEvent) => {
    e.preventDefault();
    setBondLoading(true);
    setBondError(null);
    try {
      const res = await calculateBondMath(bondForm);
      setBondResult(res);
    } catch (err) {
      setBondError(err instanceof Error ? err.message : "Error perhitungan Bond Math");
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
        setFlowMsg("Sign in dengan Google diperlukan untuk menyimpan override.");
        return;
      }
      const idToken = await activeUser.getIdToken();
      await saveFlowOverrideToFirestore(activeUser.uid, flowForm);
      await submitFlowOverride(flowForm, idToken);
      setFirestoreSynced(true);
      setFlowMsg(`Override ${flowForm.ticker} tersimpan permanen ke Firestore & Gatekeeper Verdict diperbarui!`);
      await loadData(true);
    } catch (err) {
      setFlowMsg(err instanceof Error ? err.message : "Gagal menyimpan override");
    }
  };

  const handleFundFlowSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFundMsg(null);
    try {
      const activeUser = user || (await handleGoogleSignIn());
      if (!activeUser) {
        setFundMsg("Sign in dengan Google diperlukan untuk menyimpan fund flow.");
        return;
      }
      const idToken = await activeUser.getIdToken();
      await saveFundFlowToFirestore(activeUser.uid, fundForm);
      setUserFundFlows((prev) => [...prev, fundForm]);
      await submitFundFlowEntry(fundForm, idToken).catch(() => null);
      setFirestoreSynced(true);
      setFundMsg(`Entri ${fundForm.provider} (${fundForm.asset_class}) tersimpan permanen ke Firestore!`);
      await loadData(true);
    } catch (err) {
      setFundMsg(err instanceof Error ? err.message : "Gagal menyimpan fund flow");
    }
  };

  // CSV BEI Upload state (client-side parser -> preview -> batch save to Firestore + backend)
  const [csvPreview, setCsvPreview] = useState<ExtractedFlowOverride[]>([]);
  const [csvMsg, setCsvMsg] = useState<string | null>(null);
  const [csvSaving, setCsvSaving] = useState(false);

  const ensureAuthContext = async (): Promise<{ uid: string; idToken: string } | null> => {
    const activeUser = user || (await handleGoogleSignIn());
    if (!activeUser) return null;
    const idToken = await activeUser.getIdToken();
    return { uid: activeUser.uid, idToken };
  };

  const handleApproveExtractedOverride = async (item: ExtractedFlowOverride) => {
    const ctx = await ensureAuthContext();
    if (!ctx) throw new Error("Sign in dengan Google diperlukan.");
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
    if (!ctx) throw new Error("Sign in dengan Google diperlukan.");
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
          } else {
            // Konversi angka nominal net foreign (+/-) menjadi skor 0-100 & status
            if (rawNum > 0) {
              status = "POSITIVE";
              flowScore = Math.min(92, Math.round(68 + Math.min(24, Math.log10(Math.abs(rawNum) + 1) * 6)));
            } else if (rawNum < 0) {
              status = "NEGATIVE";
              flowScore = Math.max(12, Math.round(35 - Math.min(23, Math.log10(Math.abs(rawNum) + 1) * 6)));
            }
          }
        }
        if (statusIdx >= 0) {
          const s = (cols[statusIdx] || "").toUpperCase();
          if (s === "POSITIVE" || s === "NEGATIVE" || s === "NEUTRAL") status = s;
        }
        const note =
          (noteIdx >= 0 && cols[noteIdx]) ||
          `CSV BEI Upload (${file.name}): ${!Number.isNaN(rawNum) ? `Net ${rawNum >= 0 ? "+" : ""}${rawNum}` : status}`;
        parsed.push({
          ticker: tk,
          flow_score: flowScore,
          flow_20d_status: status,
          note,
          source_url: "https://www.idx.co.id/",
        });
      }

      if (parsed.length === 0) {
        setCsvMsg("Tidak ada ticker yang cocok dengan universe radar (mis. ADRO, BBCA, BMRI, BBRI, INCO, TINS, MDKA, MEDC).");
      } else {
        setCsvPreview(parsed);
        setCsvMsg(`Berhasil membaca ${parsed.length} emiten dari ${file.name}. Cek preview lalu klik Simpan Semua.`);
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
        setCsvMsg("Sign in dengan Google diperlukan untuk menyimpan batch CSV.");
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
      setCsvMsg(`${csvPreview.length} emiten BEI tersimpan permanen ke Firestore & Gatekeeper Verdict diperbarui!`);
      setCsvPreview([]);
      await loadData(true);
    } catch (err) {
      setCsvMsg(err instanceof Error ? err.message : "Gagal menyimpan batch CSV");
    } finally {
      setCsvSaving(false);
    }
  };

  const verdictBadge = (verdict: string) => {
    if (verdict.startsWith("BUY"))
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    if (verdict.startsWith("WATCH"))
      return "bg-sky-500/15 text-sky-300 border-sky-500/30";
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

  const totalChecklistCount =
    CHECKLIST_ITEMS.daily.length + CHECKLIST_ITEMS.weekly.length + CHECKLIST_ITEMS.monthly.length;
  const doneChecklistCount = Object.values(checkedMap).filter(Boolean).length;

  const navTabs: { id: TabId; label: string; icon: React.ComponentType<{ className?: string }>; badge?: number }[] = [
    { id: "radar", label: "Radar", icon: Activity },
    { id: "flows_lab", label: "Arus Dana", icon: BarChart3 },
    { id: "matrix_4d", label: "Makro & COT", icon: Layers },
    { id: "indonesia", label: "Indonesia & SBN", icon: Calculator },
    { id: "alerts", label: "Peringatan", icon: Bell, badge: snapshot?.alert_triggers?.length || 0 },
    { id: "ai_studio", label: "Ringkasan AI", icon: Sparkles, badge: quarantineBadge },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      {/* COMPACT SINGLE-ROW STICKY HEADER (<10% viewport height, zero scrollbars on desktop) */}
      <header className="sticky top-0 z-40 border-b border-slate-800/80 bg-[#070b14]/92 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 h-16 flex items-center justify-between gap-4">
          {/* Brand */}
          <div className="flex items-center gap-2.5 shrink-0">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-emerald-400 to-teal-500 flex items-center justify-center font-mono font-bold text-slate-950 text-xs shadow-sm">
              MF
            </div>
            <div className="leading-tight">
              <h1 className="text-sm font-bold text-white tracking-tight flex items-center gap-1.5">
                Money Flow Radar
                <span
                  className={`w-2 h-2 rounded-full ${wsConnected ? "bg-emerald-400" : "bg-slate-600"}`}
                  title={wsConnected ? "Data pasar terhubung real-time" : "Memuat koneksi pasar"}
                />
              </h1>
              <p className="text-[11px] text-slate-400 hidden sm:block">
                {snapshot?.meta.generated_at_utc ? `Diperbarui ${formatWibTime(snapshot.meta.generated_at_utc)}` : "Memuat data pasar..."}
              </p>
            </div>
          </div>

          {/* Primary Single-Row Tabs (Desktop center) */}
          <nav
            role="tablist"
            aria-label="Navigasi utama"
            className="hidden lg:flex items-center gap-1 h-full"
          >
            {navTabs.map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveTab(t.id)}
                  className={`nav-tab h-full px-3 text-xs font-semibold transition flex items-center gap-1.5 ${
                    active ? "text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Icon className={`w-3.5 h-3.5 ${active ? "text-emerald-400" : "text-slate-500"}`} />
                  <span>{t.label}</span>
                  {t.badge != null && t.badge > 0 && (
                    <span
                      className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono tabular-nums ${
                        t.id === "ai_studio"
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-emerald-500/15 text-emerald-300"
                      }`}
                    >
                      {t.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Right Utilities */}
          <div className="flex items-center gap-2 shrink-0">
            <div className="flex rounded-lg border border-slate-800 bg-slate-900/90 p-0.5 text-xs font-medium">
              {(["IDR", "USD"] as BaseCurrency[]).map((ccy) => (
                <button
                  key={ccy}
                  type="button"
                  onClick={() => setBaseCurrency(ccy)}
                  className={`px-2.5 py-1 rounded-md transition ${
                    baseCurrency === ccy ? "bg-emerald-500/20 text-emerald-300 font-semibold" : "text-slate-400 hover:text-white"
                  }`}
                >
                  {ccy}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => loadData(true)}
              disabled={loading}
              aria-label="Segarkan data pasar"
              title="Segarkan data pasar"
              className="p-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 transition disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>

            {user ? (
              <button
                type="button"
                onClick={() => signOutUser()}
                title={
                  firestoreSynced
                    ? `Masuk sebagai ${user.email} (tersinkronisasi) — klik untuk keluar`
                    : `Masuk sebagai ${user.email} — klik untuk keluar`
                }
                className="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 flex items-center gap-1.5 transition"
              >
                <span className="w-2 h-2 rounded-full bg-emerald-400" />
                <span className="hidden sm:inline max-w-[90px] truncate">{user.email?.split("@")[0]}</span>
                <LogOut className="w-3.5 h-3.5 text-slate-400" />
              </button>
            ) : (
              <button
                type="button"
                onClick={handleGoogleSignIn}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500 hover:bg-emerald-400 text-slate-950 flex items-center gap-1.5 transition"
              >
                <LogIn className="w-3.5 h-3.5" />
                Masuk
              </button>
            )}
          </div>
        </div>

        {/* Mobile / Tablet Single-Row Scrollable Tab Bar (smooth edge fades, zero visible scrollbar) */}
        <div className="lg:hidden border-t border-slate-800/70">
          <nav role="tablist" aria-label="Navigasi utama" className="tab-scroller px-3">
            {navTabs.map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveTab(t.id)}
                  className={`nav-tab py-2.5 px-3 text-xs font-semibold transition flex items-center gap-1.5 ${
                    active ? "text-white" : "text-slate-400"
                  }`}
                >
                  <Icon className={`w-3.5 h-3.5 ${active ? "text-emerald-400" : "text-slate-500"}`} />
                  <span>{t.label}</span>
                  {t.badge != null && t.badge > 0 && (
                    <span className="px-1.5 rounded-full text-[10px] font-mono bg-emerald-500/15 text-emerald-300">
                      {t.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {(authError || (isEmbedded && !user)) && (
          <div className="border-t border-amber-500/25 bg-amber-950/30">
            <div className="max-w-7xl mx-auto px-4 py-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-200">
              <span>{authError || "Untuk masuk dengan akun Google & menyimpan perubahan, buka langsung di tab browser baru."}</span>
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
      </header>

      <main className="max-w-7xl w-full mx-auto px-4 py-6 space-y-6 flex-1">
        {error && (
          <div className="surface-card rounded-2xl p-4 border-rose-500/35 flex items-start gap-3 text-sm text-rose-200">
            <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-rose-200">Koneksi Data Pasar Terganggu</p>
              <p className="text-xs text-rose-300/90 mt-0.5">
                {error} ({API_BASE || "proxy lokal"}). Coba klik tombol segarkan di kanan atas.
              </p>
            </div>
          </div>
        )}

        {/* ==================== TAB 1: RADAR & SINYAL ==================== */}
        {activeTab === "radar" && (
          <section className="space-y-6">
            {/* Scrollable Market Pulse Grid (Clean, zero horizontal scrollbar) */}
            {snapshot?.macro_plumbing && (
              <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
                {plumbingOrder.map((item) => {
                  const m = snapshot.macro_plumbing[item.key];
                  if (!m || typeof m !== "object" || m.value == null) return null;
                  const stressed = item.stress(m.value);
                  return (
                    <div
                      key={item.key}
                      className={`px-3 py-2.5 rounded-xl border transition ${
                        stressed
                          ? "bg-rose-950/25 border-rose-500/35"
                          : "bg-slate-900/65 border-slate-800/80"
                      }`}
                    >
                      <span className="text-[11px] text-slate-400 block truncate">{item.label}</span>
                      <span className={`font-mono font-bold text-sm tabular-nums mt-0.5 block ${stressed ? "text-rose-200" : "text-white"}`}>
                        {item.key === "usdidr"
                          ? `Rp ${Math.round(m.value).toLocaleString("id-ID")}`
                          : item.key === "stablecoin_mcap" || item.key === "on_rrp"
                          ? `$${m.value.toFixed(1)}B`
                          : `${m.value}${item.suffix}`}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Top Summary & Filter Toolbar */}
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 className="text-lg font-bold text-white tracking-tight">
                  Radar Peluang Lintas Aset ({filteredInstruments.length} Instrumen)
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Berbasis mata uang {baseCurrency}. Klik baris instrumen untuk melihat area beli, batas stop, dan dampak kurs.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="px-3 py-1 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 tabular-nums">
                  Beli: {verdictCounts.buy}
                </span>
                <span className="px-3 py-1 rounded-full text-xs font-semibold bg-sky-500/15 text-sky-300 border border-sky-500/30 tabular-nums">
                  Pantau: {verdictCounts.watch}
                </span>
                <span className="px-3 py-1 rounded-full text-xs font-medium bg-slate-800/90 text-slate-300 border border-slate-700/80 tabular-nums">
                  Tunggu: {verdictCounts.wait}
                </span>
              </div>
            </div>

            {/* Clean Filters & Sort */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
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
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition ${
                      bucketFilter === f.k
                        ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40 font-semibold"
                        : "bg-slate-900/70 text-slate-400 border-slate-800 hover:text-slate-200"
                    }`}
                  >
                    {f.l}
                  </button>
                ))}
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
                  className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-emerald-500/50"
                >
                  <option value="opportunity">Urut: Skor Peluang</option>
                  <option value="momentum">Urut: Momentum Tertinggi</option>
                  <option value="risk_low">Urut: Risiko Terendah</option>
                </select>
              </div>
            </div>

            {/* Chart: Top 10 Scores */}
            {filteredInstruments.length > 0 && (
              <div className="surface-card rounded-2xl p-5">
                <div className="flex items-center justify-between gap-2 mb-3">
                  <h3 className="text-sm font-semibold text-slate-200">
                    Perbandingan Skor 10 Instrumen Teratas
                  </h3>
                  <span className="text-[11px] text-slate-400">Skala 0–100 (Risiko lebih rendah lebih aman)</span>
                </div>
                <RadarScoresChart instruments={filteredInstruments} />
              </div>
            )}

            {/* Screener Table */}
            <div className="surface-card rounded-2xl overflow-hidden">
              <div className="overflow-x-auto slim-scroll">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold bg-slate-950/50">
                      <th className="py-3.5 px-4">Instrumen</th>
                      <th className="py-3.5 px-4">Harga Terkini</th>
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
                      return (
                        <tr
                          key={inst.ticker}
                          onClick={() => setSelectedInst(inst)}
                          className="hover:bg-slate-900/70 cursor-pointer transition"
                        >
                          <td className="py-3.5 px-4">
                            <div className="flex items-center gap-2">
                              <span className="font-bold font-mono text-white text-sm">
                                {inst.ticker.replace(".JK", "")}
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
                            <span className={`text-[11px] font-sans ${inst.price_action.is_stale ? "text-rose-400" : "text-slate-400"}`}>
                              {live ? "Live" : formatShortDate(inst.price_action.observation_date)}
                            </span>
                          </td>
                          <td className="py-3.5 px-4 font-mono tabular-nums">
                            <span className="text-emerald-400 font-bold">{inst.scores.opportunity_score ?? "-"}</span>
                            <span className="text-slate-600 mx-1">/</span>
                            <span className="text-sky-300">{inst.scores.momentum_score ?? "-"}</span>
                            <span className="text-slate-600 mx-1">/</span>
                            <span className="text-rose-400">{inst.scores.risk_score ?? "-"}</span>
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

            {/* Live Crypto Strip — contextual only on Radar when All or Speculative is active */}
            {Object.keys(liveTicks).length > 0 && (bucketFilter === "ALL" || bucketFilter === "SPECULATIVE_ASYMMETRIC") && (
              <div className="space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Harga Kripto Real-Time (24 Jam)
                </h3>
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                  {Object.values(liveTicks).map((tk) => {
                    const chg = tk.open_24h ? ((tk.price - tk.open_24h) / tk.open_24h) * 100 : 0;
                    return (
                      <div key={tk.ticker} className="surface-card rounded-xl px-4 py-3 flex items-center justify-between">
                        <div>
                          <p className="text-xs text-slate-400 font-medium">{tk.ticker.replace("-USD", "")}</p>
                          <p className="text-sm font-bold font-mono tabular-nums text-white mt-0.5">
                            {formatPrice(tk.price, "USD")}
                          </p>
                        </div>
                        <span className={`text-xs font-mono font-semibold tabular-nums ${chg >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                          {chg >= 0 ? "+" : ""}
                          {chg.toFixed(2)}%
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Collapsible Methodology Explanation (replaces "Rumus PRD §6" dev button) */}
            <details className="disclosure">
              <summary className="text-xs font-semibold text-slate-300 hover:text-white">
                Cara Kerja Penilaian &amp; Aturan Pengaman Risiko
              </summary>
              <div className="px-5 pb-5 pt-3 border-t border-slate-800/70 grid grid-cols-1 md:grid-cols-3 gap-4 text-xs text-slate-300 leading-relaxed">
                <div>
                  <p className="font-semibold text-emerald-300 mb-1">Skor Peluang (0–100)</p>
                  <p>Menggabungkan bobot 35% arus modal, 35% rasio imbal hasil terhadap risiko (R:R), dan 30% kekuatan fundamental. Rekomendasi Beli mensyaratkan skor minimal 75 dan R:R minimal 2,0.</p>
                </div>
                <div>
                  <p className="font-semibold text-sky-300 mb-1">Skor Momentum &amp; Area Beli</p>
                  <p>Mengukur kekuatan relatif terhadap indeks acuan (20, 60, dan 120 hari) serta struktur tren harga. Area Pullback, Breakout, dan batas Stop dihitung berbasis volatilitas harian (ATR).</p>
                </div>
                <div>
                  <p className="font-semibold text-rose-300 mb-1">Skor Risiko &amp; Pengaman</p>
                  <p>Memperhitungkan volatilitas/durasi, risiko kebijakan &amp; nilai tukar, serta likuiditas. Instrumen dengan R:R di bawah 1,5 atau data harga tertunda otomatis ditahan ke status Tunggu.</p>
                </div>
              </div>
            </details>
          </section>
        )}

        {/* ==================== TAB 2: ARUS DANA GLOBAL ==================== */}
        {activeTab === "flows_lab" && snapshot && (
          <section className="space-y-6">
            <div className="surface-card rounded-2xl p-6 space-y-5">
              <div>
                <h2 className="text-lg font-bold text-white tracking-tight">
                  Rekonsiliasi Arus Dana Global
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Perbandingan laporan mingguan BofA (EPFR), LSEG (Lipper), dan ICI dengan pemisahan tegas antara arus mingguan dan total saldo dana.
                </p>
              </div>

              {(() => {
                const combinedFlows = [
                  ...(snapshot.flow_reconciliation || []),
                  ...userFundFlows.filter(
                    (uf) =>
                      !(snapshot.flow_reconciliation || []).some(
                        (sf) => sf.provider === uf.provider && sf.asset_class === uf.asset_class && sf.period === uf.period
                      )
                  ),
                ];
                if (combinedFlows.length === 0) return null;
                return (
                  <>
                    <FlowReconciliationChart items={combinedFlows} />
                    <div className="overflow-x-auto slim-scroll pt-2 border-t border-slate-800/70">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold">
                            <th className="py-3 px-3">Sumber</th>
                            <th className="py-3 px-3">Kelas Aset &amp; Periode</th>
                            <th className="py-3 px-3">Jenis</th>
                            <th className="py-3 px-3 text-right">Arus Bersih</th>
                            <th className="py-3 px-3">Catatan &amp; Interpretasi</th>
                            <th className="py-3 px-3 text-right">Keyakinan</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {combinedFlows.map((r, idx) => (
                            <tr key={`${r.provider}-${r.asset_class}-${idx}`} className="hover:bg-slate-900/60 transition">
                              <td className="py-3 px-3 font-semibold text-sky-300 whitespace-nowrap">{r.provider}</td>
                              <td className="py-3 px-3">
                                <span className="font-semibold text-white block">{r.asset_class}</span>
                                <span className="text-[11px] text-slate-400">{r.period}</span>
                              </td>
                              <td className="py-3 px-3 whitespace-nowrap">
                                <span
                                  className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                                    r.dimension === "STOCK"
                                      ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                                      : "bg-sky-500/15 text-sky-300 border-sky-500/30"
                                  }`}
                                >
                                  {r.dimension === "STOCK" ? "Total Saldo" : "Arus Mingguan"}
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
                              <td className="py-3 px-3 text-slate-300 max-w-md leading-relaxed">
                                {r.interpretation}
                              </td>
                              <td className="py-3 px-3 text-right text-slate-300 whitespace-nowrap">
                                {formatConfidenceLabel(r.confidence)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                );
              })()}
            </div>

            {/* Collapsible Manual Entry Form */}
            <details className="disclosure">
              <summary className="text-sm font-semibold text-slate-200 hover:text-white">
                Tambah Data Arus Dana Mingguan Secara Manual
              </summary>
              <form onSubmit={handleFundFlowSubmit} className="px-5 pb-5 pt-4 border-t border-slate-800/70 space-y-4 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Penyedia Laporan</span>
                    <input value={fundForm.provider} onChange={(e) => setFundForm({ ...fundForm, provider: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Kelas Aset / Wilayah</span>
                    <input value={fundForm.asset_class} onChange={(e) => setFundForm({ ...fundForm, asset_class: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Arus Bersih (Miliar USD)</span>
                    <input type="number" step="0.01" value={fundForm.net_flow_usd_b} onChange={(e) => setFundForm({ ...fundForm, net_flow_usd_b: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Cakupan Data</span>
                    <input value={fundForm.universe_note} onChange={(e) => setFundForm({ ...fundForm, universe_note: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Interpretasi Ringkas</span>
                    <input value={fundForm.interpretation} onChange={(e) => setFundForm({ ...fundForm, interpretation: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                  </label>
                </div>
                <div className="flex items-center gap-3">
                  <button type="submit" className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold transition">
                    Simpan ke Rekonsiliasi
                  </button>
                  {fundMsg && <p className="text-emerald-300">{fundMsg}</p>}
                </div>
              </form>
            </details>
          </section>
        )}

        {/* ==================== TAB 3: MAKRO & COT ==================== */}
        {activeTab === "matrix_4d" && snapshot && (
          <section className="space-y-6">
            {snapshot.matrix_4d && (
              <div className="surface-card rounded-2xl p-6 space-y-4">
                <div>
                  <h2 className="text-lg font-bold text-white tracking-tight">
                    Matriks 4 Dimensi Lintas Aset
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Memisahkan saldo kepemilikan, arus dana terbaru, posisi institusi, dan pergerakan harga agar arah pasar lebih jernih.
                  </p>
                </div>
                <div className="overflow-x-auto slim-scroll">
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
                          <td className="py-3 px-3 text-amber-200/90 leading-relaxed">{row.stock_ownership}</td>
                          <td className="py-3 px-3 text-emerald-300 leading-relaxed">{row.net_flow}</td>
                          <td className="py-3 px-3 text-slate-300 leading-relaxed">{row.positioning}</td>
                          <td className="py-3 px-3 text-sky-300 leading-relaxed">{row.price_action}</td>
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
                  Persentil 52 minggu &amp; 3 tahun: skor Produsen/Hedger tinggi saat Spekulan rendah sering menandai akumulasi nilai.
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {Object.entries(snapshot.cftc_cot).map(([mkt, c]) => (
                  <div key={mkt} className="surface-card rounded-2xl p-4 space-y-3">
                    <div className="flex justify-between items-center">
                      <span className="font-bold text-white text-sm">{mkt}</span>
                      <span className="text-xs font-mono tabular-nums text-emerald-400">
                        Divergensi {c.divergence_score}
                      </span>
                    </div>
                    <div className="space-y-2.5 text-xs">
                      <div>
                        <div className="flex justify-between text-slate-300 mb-1">
                          <span>Dana Spekulan (Managed Money)</span>
                          <span className="font-mono tabular-nums">{c.managed_money_52w_index}</span>
                        </div>
                        <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                          <div className="h-full bg-rose-400 rounded-full" style={{ width: `${c.managed_money_52w_index}%` }} />
                        </div>
                      </div>
                      <div>
                        <div className="flex justify-between text-slate-300 mb-1">
                          <span>Produsen &amp; Hedger</span>
                          <span className="font-mono tabular-nums">{c.producers_52w_index}</span>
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
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  {Object.entries(snapshot.cftc_tff).map(([mkt, t]) => {
                    if (!t || t.error || t.asset_mgr_52w_index == null || t.lev_funds_52w_index == null) return null;
                    return (
                      <div key={mkt} className="surface-card rounded-2xl p-4 space-y-3">
                        <div className="flex justify-between items-center">
                          <span className="font-bold text-white text-sm">{mkt.replace(/_/g, " ")}</span>
                          <span className="text-xs font-mono tabular-nums text-sky-300">
                            Selisih {t.divergence_score}
                          </span>
                        </div>
                        <div className="space-y-2.5 text-xs">
                          <div>
                            <div className="flex justify-between text-slate-300 mb-1">
                              <span>Manajer Aset (Institusi)</span>
                              <span className="font-mono tabular-nums">{t.asset_mgr_52w_index}</span>
                            </div>
                            <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                              <div className="h-full bg-sky-400 rounded-full" style={{ width: `${t.asset_mgr_52w_index}%` }} />
                            </div>
                          </div>
                          <div>
                            <div className="flex justify-between text-slate-300 mb-1">
                              <span>Hedge Fund (Leveraged)</span>
                              <span className="font-mono tabular-nums">{t.lev_funds_52w_index}</span>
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

            {/* Macro Indicators Grid (Auto-fill balanced, human labels & units) */}
            <div className="space-y-3">
              <h2 className="text-base font-bold text-white flex items-center gap-2">
                <Database className="w-4 h-4 text-sky-400" />
                Indikator Makro &amp; Sumber Resmi
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {Object.entries(snapshot.macro_plumbing).map(([key, m]) => {
                  if (!m || typeof m !== "object" || !("metric_id" in m)) return null;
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
                          {m.weekly_flow != null && m.weekly_flow !== 0 && (
                            <span className={`text-xs font-mono tabular-nums ${m.weekly_flow > 0 ? "text-emerald-400" : "text-rose-400"}`}>
                              {m.weekly_flow > 0 ? "+" : ""}
                              {m.weekly_flow} /mgg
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

        {/* ==================== TAB 4: INDONESIA & SBN ==================== */}
        {activeTab === "indonesia" && snapshot && (
          <section className="space-y-6">
            {snapshot.indonesia_deep_dive && (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">IHSG Terkini</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-white mt-0.5 block">
                      {snapshot.indonesia_deep_dive.macro_kpis.ihsg_close.toLocaleString("id-ID")}
                    </span>
                    <span className="block text-[11px] text-slate-400 mt-0.5 font-mono tabular-nums">
                      1H{" "}
                      <span className={snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct >= 0 ? "text-emerald-400" : "text-rose-400"}>
                        {snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct >= 0 ? "+" : ""}
                        {snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct}%
                      </span>{" "}
                      · YTD {snapshot.indonesia_deep_dive.macro_kpis.ihsg_ytd_pct}%
                    </span>
                  </div>
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">Arus Asing BEI</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-rose-400 mt-0.5 block">
                      {formatIdrBillions(snapshot.indonesia_deep_dive.macro_kpis.net_foreign_1d_idr_b)}
                    </span>
                    <span className="block text-[11px] text-slate-400 mt-0.5 font-mono tabular-nums">
                      YTD {formatIdrTrillions(snapshot.indonesia_deep_dive.macro_kpis.net_foreign_ytd_idr_t)}
                    </span>
                  </div>
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">BI-Rate / SBN 10Y</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-amber-300 mt-0.5 block">
                      {snapshot.indonesia_deep_dive.macro_kpis.bi_rate_pct}% / {snapshot.indonesia_deep_dive.macro_kpis.sbn_10y_yield_pct}%
                    </span>
                    <span className="block text-[11px] text-slate-400 mt-0.5">Selisih +194 bps</span>
                  </div>
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">Cadangan Devisa</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-white mt-0.5 block">
                      ${snapshot.indonesia_deep_dive.macro_kpis.fx_reserves_usd_b}B
                    </span>
                    <span className="block text-[11px] text-emerald-400 mt-0.5">Bank Indonesia</span>
                  </div>
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">Kurs USD / IDR</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-amber-300 mt-0.5 block">
                      Rp {Math.round(snapshot.indonesia_deep_dive.macro_kpis.usdidr).toLocaleString("id-ID")}
                    </span>
                    <span className="block text-[11px] text-slate-400 mt-0.5">Acuan Risiko Kurs</span>
                  </div>
                  <div className="surface-card rounded-xl p-4">
                    <span className="text-xs text-slate-400 block">Asing di SBN</span>
                    <span className="text-lg font-bold font-mono tabular-nums text-emerald-400 mt-0.5 block">
                      Rp 943,2 T
                    </span>
                    <span className="block text-[11px] text-emerald-300 mt-0.5">+Rp 27,1 T bulanan</span>
                  </div>
                </div>

                {/* BEI Foreign Flow Table + Calendar */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                  <div className="lg:col-span-8 surface-card rounded-2xl p-5">
                    <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
                      <h2 className="text-sm font-bold text-white">Arus Dana Asing Emiten BEI</h2>
                      <span className="text-[11px] text-slate-400">1H / 5H / 20H dalam Miliar Rp · YTD dalam Triliun Rp</span>
                    </div>
                    <div className="overflow-x-auto slim-scroll">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800/90 text-slate-400 text-[11px] font-semibold">
                            <th className="py-2.5 px-2.5">Saham</th>
                            <th className="py-2.5 px-2.5 text-right">1 Hari</th>
                            <th className="py-2.5 px-2.5 text-right">5 Hari</th>
                            <th className="py-2.5 px-2.5 text-right">20 Hari</th>
                            <th className="py-2.5 px-2.5 text-right">YTD</th>
                            <th className="py-2.5 px-2.5">Tren 20H</th>
                            <th className="py-2.5 px-2.5 text-right">Rekomendasi</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                          {snapshot.indonesia_deep_dive.idx_stocks.map((st) => (
                            <tr key={st.ticker} className="hover:bg-slate-900/60 transition">
                              <td className="py-3 px-2.5 font-bold text-white">
                                {st.ticker.replace(".JK", "")}
                                {st.has_manual_override && (
                                  <span className="ml-1.5 px-1.5 py-0.5 text-[10px] font-sans font-medium rounded bg-sky-500/15 text-sky-300">
                                    Terbaru
                                  </span>
                                )}
                              </td>
                              <td className={`py-3 px-2.5 text-right ${(st.net_1d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {formatIdrBillions(st.net_1d_idr_b, false)}
                              </td>
                              <td className={`py-3 px-2.5 text-right ${(st.net_5d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {formatIdrBillions(st.net_5d_idr_b, false)}
                              </td>
                              <td className={`py-3 px-2.5 text-right ${(st.net_20d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {formatIdrBillions(st.net_20d_idr_b, false)}
                              </td>
                              <td className={`py-3 px-2.5 text-right ${(st.net_ytd_idr_t ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {st.net_ytd_idr_t != null ? `${st.net_ytd_idr_t >= 0 ? "+" : ""}${st.net_ytd_idr_t}T` : "-"}
                              </td>
                              <td className="py-3 px-2.5 font-sans text-slate-300">
                                {formatFlowStatusLabel(st.flow_20d_status)}
                              </td>
                              <td className="py-3 px-2.5 text-right font-sans">
                                <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${verdictBadge(st.verdict)}`}>
                                  {formatVerdictLabel(st.verdict)}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="lg:col-span-4 surface-card rounded-2xl p-5 space-y-3">
                    <h2 className="text-sm font-bold text-amber-300 flex items-center gap-2">
                      <Calendar className="w-4 h-4" />
                      Kalender Indeks &amp; Bank Indonesia
                    </h2>
                    <div className="space-y-2.5 text-xs">
                      {snapshot.indonesia_deep_dive.index_review_calendar.map((ev, i) => (
                        <div key={i} className="p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80">
                          <div className="flex justify-between items-center text-[11px]">
                            <span className="text-sky-300 font-semibold">{ev.index_provider}</span>
                            <span className="text-amber-300 font-mono">{ev.target_date}</span>
                          </div>
                          <p className="font-semibold text-white mt-1">{ev.event}</p>
                          <p className="text-slate-400 mt-0.5 leading-relaxed">{ev.impact}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </>
            )}

            {/* SBN Bond Calculator */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <form onSubmit={handleBondCalc} className="lg:col-span-5 surface-card rounded-2xl p-5 space-y-3.5 text-xs">
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <Calculator className="w-4 h-4 text-emerald-400" />
                  Simulasi Obligasi Negara (SBN Seri FR)
                </h2>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Seri SBN</span>
                    <input value={bondForm.series_code} onChange={(e) => setBondForm({ ...bondForm, series_code: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Harga Bersih (%)</span>
                    <input type="number" step="0.01" value={bondForm.clean_price_pct} onChange={(e) => setBondForm({ ...bondForm, clean_price_pct: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Bunga Berjalan (%)</span>
                    <input type="number" step="0.01" value={bondForm.accrued_interest_pct} onChange={(e) => setBondForm({ ...bondForm, accrued_interest_pct: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Kupon Tahunan (%)</span>
                    <input type="number" step="0.01" value={bondForm.coupon_rate_pct} onChange={(e) => setBondForm({ ...bondForm, coupon_rate_pct: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Jatuh Tempo</span>
                    <input type="date" value={bondForm.maturity_date} onChange={(e) => setBondForm({ ...bondForm, maturity_date: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Horizon (Bulan)</span>
                    <input type="number" min={1} max={60} value={bondForm.horizon_months} onChange={(e) => setBondForm({ ...bondForm, horizon_months: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Target Turun Yield (bps)</span>
                    <input type="number" value={bondForm.target_yield_bps} onChange={(e) => setBondForm({ ...bondForm, target_yield_bps: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Batas Naik Yield (bps)</span>
                    <input type="number" value={bondForm.stop_yield_bps} onChange={(e) => setBondForm({ ...bondForm, stop_yield_bps: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                </div>
                {bondError && (
                  <p className="p-2.5 rounded-lg bg-rose-950/40 border border-rose-500/30 text-rose-200">{bondError}</p>
                )}
                <button type="submit" disabled={bondLoading} className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold transition">
                  {bondLoading ? "Menghitung..." : "Hitung Imbal Hasil & Risiko"}
                </button>
              </form>

              <div className="lg:col-span-7 surface-card rounded-2xl p-5 flex flex-col justify-between gap-4">
                {bondResult ? (
                  <>
                    <div className="flex flex-wrap justify-between items-start gap-2 border-b border-slate-800/80 pb-3.5">
                      <div>
                        <h3 className="text-base font-bold text-white">{bondResult.name}</h3>
                        <p className="text-xs text-amber-300/90 mt-1 flex items-center gap-1.5">
                          <Shield className="w-3.5 h-3.5 shrink-0" /> {bondResult.warning}
                        </p>
                      </div>
                      <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${verdictBadge(bondResult.verdict)}`}>
                        {formatVerdictLabel(bondResult.verdict)}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                      <div>
                        <span className="text-slate-400 block text-[11px]">Imbal Hasil (YTM)</span>
                        <span className="text-lg font-bold font-mono tabular-nums text-emerald-400">{bondResult.bond_specs.ytm_gross_pct}%</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block text-[11px]">Harga Kotor</span>
                        <span className="text-lg font-bold font-mono tabular-nums text-white">{bondResult.bond_specs.dirty_price_pct ?? bondResult.bond_specs.clean_price_pct}%</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block text-[11px]">Yield Bersih</span>
                        <span className="text-lg font-bold font-mono tabular-nums text-sky-300">{bondResult.bond_specs.net_current_yield_pct}%</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block text-[11px]">Durasi</span>
                        <span className="text-lg font-bold font-mono tabular-nums text-amber-300">{bondResult.bond_specs.modified_duration_yrs} thn</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block text-[11px]">Rasio R:R</span>
                        <span className="text-lg font-bold font-mono tabular-nums text-emerald-400">1 : {bondResult.scenario_math.risk_reward_ratio}</span>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-1">
                      <div className="p-3.5 rounded-xl bg-emerald-950/25 border border-emerald-500/25">
                        <p className="font-semibold text-emerald-300">
                          Skenario Target ({bondResult.scenario_math.target_yield_shift_bps} bps → {bondResult.scenario_math.target_yield_pct}%)
                        </p>
                        <p className="mt-1 font-mono tabular-nums text-white text-sm">
                          Potensi Return {bondResult.scenario_math.horizon_months} Bln: +{bondResult.scenario_math.target_total_return_net_pct}%
                        </p>
                      </div>
                      <div className="p-3.5 rounded-xl bg-rose-950/25 border border-rose-500/25">
                        <p className="font-semibold text-rose-300">
                          Skenario Risiko (+{bondResult.scenario_math.stop_yield_shift_bps} bps → {bondResult.scenario_math.stop_yield_pct}%)
                        </p>
                        <p className="mt-1 font-mono tabular-nums text-white text-sm">
                          Penurunan Harga: {bondResult.scenario_math.stop_mtm_drawdown_pct}%
                        </p>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">Klik tombol hitung untuk melihat simulasi imbal hasil &amp; risiko obligasi.</p>
                )}
              </div>
            </div>

            {/* Balanced 2-Column Collapsible Manual Override & CSV Upload */}
            <details className="disclosure">
              <summary className="text-sm font-semibold text-slate-200 hover:text-white">
                Perbarui Data Arus Asing Manual atau Unggah File CSV BEI
              </summary>
              <div className="px-5 pb-5 pt-4 border-t border-slate-800/70 grid grid-cols-1 lg:grid-cols-2 gap-5 text-xs">
                <form onSubmit={handleFlowSubmit} className="space-y-3">
                  <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                    <Sliders className="w-4 h-4 text-sky-400" /> Input Manual Per Emiten
                  </h3>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Kode Saham</span>
                      <input value={flowForm.ticker} onChange={(e) => setFlowForm({ ...flowForm, ticker: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Arah Arus 20 Hari</span>
                      <select value={flowForm.flow_20d_status} onChange={(e) => setFlowForm({ ...flowForm, flow_20d_status: e.target.value as "POSITIVE" | "NEUTRAL" | "NEGATIVE" })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white">
                        <option value="POSITIVE">Arus Masuk</option>
                        <option value="NEUTRAL">Netral</option>
                        <option value="NEGATIVE">Arus Keluar</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Skor Arus (0–100)</span>
                      <input type="number" min={0} max={100} value={flowForm.flow_score} onChange={(e) => setFlowForm({ ...flowForm, flow_score: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                    </label>
                    <label className="block">
                      <span className="text-slate-300 block mb-1">Fundamental (0–100)</span>
                      <input type="number" min={0} max={100} value={flowForm.fundamental_score} onChange={(e) => setFlowForm({ ...flowForm, fundamental_score: +e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Catatan &amp; Sumber</span>
                    <input value={flowForm.note} onChange={(e) => setFlowForm({ ...flowForm, note: e.target.value })} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                  </label>
                  <button type="submit" className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold transition">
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
                          <div key={r.ticker} className="flex justify-between p-2 rounded-lg bg-slate-900/80 border border-slate-800 font-mono text-[11px]">
                            <span className="font-bold text-white">{r.ticker}</span>
                            <span className="text-sky-300">Skor {r.flow_score} ({formatFlowStatusLabel(r.flow_20d_status)})</span>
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
            </details>

            {/* 14 High Shareholding Concentration Warning */}
            {snapshot.indonesia_deep_dive?.hsc_blacklist && snapshot.indonesia_deep_dive.hsc_blacklist.length > 0 && (
              <details className="disclosure">
                <summary className="text-sm font-semibold text-rose-300 hover:text-rose-200">
                  14 Saham BEI Berisiko Konsentrasi Kepemilikan Tinggi (Hindari Alokasi Indeks)
                </summary>
                <div className="px-5 pb-5 pt-3 border-t border-slate-800/70 space-y-3">
                  <p className="text-xs text-slate-400">
                    Hindari mengejar momentum pada 14 emiten ini karena risiko pembekuan bobot atau penghapusan dari indeks global (FTSE Russell &amp; S&amp;P DJI).
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
                    {snapshot.indonesia_deep_dive.hsc_blacklist.map((b) => (
                      <div key={b.ticker} className="p-3 rounded-xl bg-rose-950/20 border border-rose-500/25">
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-bold text-rose-200">{b.ticker.replace(".JK", "")}</span>
                          <span className="text-[11px] text-slate-400">{b.sector}</span>
                        </div>
                        <p className="text-[11px] text-slate-300 mt-1 leading-relaxed">{b.risk}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </details>
            )}
          </section>
        )}

        {/* ==================== TAB 5: PERINGATAN & RUTINITAS ==================== */}
        {activeTab === "alerts" && (
          <section className="space-y-6">
            <div className="surface-card rounded-2xl p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold text-white flex items-center gap-2">
                    <Bell className="w-5 h-5 text-emerald-400" />
                    Peringatan Kedekatan Level Penting
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Deteksi otomatis instrumen dalam jarak 2,5% dari area beli Pullback, Breakout, atau batas Stop Loss.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={requestPushNotif}
                  className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 transition"
                >
                  {formatNotifLabel(notifStatus)}
                </button>
              </div>

              {snapshot?.alert_triggers && snapshot.alert_triggers.length > 0 ? (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5 text-xs">
                  {snapshot.alert_triggers.map((al) => (
                    <div
                      key={`${al.ticker}-${al.trigger_type}`}
                      className={`p-4 rounded-xl border space-y-2 ${
                        al.severity === "RISK"
                          ? "bg-rose-950/25 border-rose-500/35"
                          : al.severity === "OPPORTUNITY"
                          ? "bg-emerald-950/25 border-emerald-500/35"
                          : "bg-sky-950/25 border-sky-500/35"
                      }`}
                    >
                      <div className="flex justify-between items-center gap-2">
                        <span className="font-mono font-bold text-sm text-white">{al.ticker.replace(".JK", "")}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${verdictBadge(al.verdict)}`}>
                          {formatVerdictLabel(al.verdict)}
                        </span>
                      </div>
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-amber-300">
                        {formatAlertTypeLabel(al.trigger_type)}
                      </p>
                      <p className="text-slate-200 leading-relaxed">{al.message}</p>
                      <p className="text-[11px] font-mono tabular-nums text-slate-400 pt-1 border-t border-slate-800/70">
                        Harga: {al.current_price.toLocaleString("id-ID")} · Level: {al.trigger_level.toLocaleString("id-ID")}
                      </p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-slate-400">
                  Belum ada instrumen yang berada dalam radius 2,5% dari level penting pada pembaruan ini.
                </p>
              )}
            </div>

            {/* Monitoring Checklist */}
            <div className="surface-card rounded-2xl p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white flex items-center gap-2">
                    <CheckSquare className="w-4 h-4 text-sky-400" />
                    Daftar Pantauan Rutin Investor
                  </h2>
                  <p className="text-xs text-slate-400 mt-0.5">Tersimpan otomatis di perangkat &amp; akun Anda.</p>
                </div>
                <div className="flex items-center gap-3 text-xs">
                  <span className="font-mono font-semibold text-emerald-400 tabular-nums">
                    {doneChecklistCount} / {totalChecklistCount} selesai
                  </span>
                  <button
                    type="button"
                    onClick={resetChecklist}
                    className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium transition"
                  >
                    Atur Ulang
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
                {(
                  [
                    { title: "Harian", color: "text-sky-300", items: CHECKLIST_ITEMS.daily },
                    { title: "Mingguan", color: "text-amber-300", items: CHECKLIST_ITEMS.weekly },
                    { title: "Bulanan", color: "text-emerald-400", items: CHECKLIST_ITEMS.monthly },
                  ] as const
                ).map((group) => (
                  <div key={group.title} className="space-y-2">
                    <h3 className={`text-xs font-semibold uppercase tracking-wider ${group.color}`}>{group.title}</h3>
                    {group.items.map((item) => (
                      <label
                        key={item.id}
                        className="flex items-start gap-2.5 p-3 rounded-xl bg-slate-900/70 border border-slate-800/80 cursor-pointer hover:border-slate-700 transition"
                      >
                        <input
                          type="checkbox"
                          checked={!!checkedMap[item.id]}
                          onChange={() => toggleChecklist(item.id)}
                          className="mt-0.5 accent-emerald-500"
                        />
                        <span className={`leading-relaxed ${checkedMap[item.id] ? "line-through text-slate-500" : "text-slate-200"}`}>
                          {item.text}
                        </span>
                      </label>
                    ))}
                  </div>
                ))}
              </div>
            </div>

            {history.length > 0 && (
              <details className="disclosure">
                <summary className="text-xs font-semibold text-slate-300 hover:text-white">
                  Riwayat Pembaruan Data ({history.length})
                </summary>
                <div className="px-5 pb-4 pt-3 border-t border-slate-800/70 flex flex-wrap gap-2 text-xs">
                  {history.map((h) => (
                    <span
                      key={h.id}
                      className="px-3 py-1.5 rounded-lg bg-slate-900/80 border border-slate-800 text-slate-300 font-mono tabular-nums"
                    >
                      {formatWibTime(h.generated_at_utc)} · {h.base_currency}
                    </span>
                  ))}
                </div>
              </details>
            )}
          </section>
        )}

        {/* ==================== TAB 6: RINGKASAN AI ==================== */}
        {activeTab === "ai_studio" && (
          <AIStudioTab
            baseCurrency={baseCurrency}
            isSignedIn={!!user}
            onEnsureAuth={ensureAuthContext}
            onApproveFlowOverride={handleApproveExtractedOverride}
            onApproveFundFlow={handleApproveExtractedFundFlow}
            onRefreshSnapshot={() => loadData(true)}
          />
        )}
      </main>

      {/* INSTRUMENT DETAIL MODAL (Clean Executive Layout) */}
      {selectedInst && (
        <div
          onClick={() => setSelectedInst(null)}
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Detail ${selectedInst.ticker}`}
            onClick={(e) => e.stopPropagation()}
            className="surface-card rounded-2xl max-w-2xl w-full max-h-[88vh] overflow-y-auto slim-scroll p-6 border border-slate-700/80 space-y-5 text-xs"
          >
            <div className="flex justify-between items-start gap-3 border-b border-slate-800 pb-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-bold text-white font-mono">
                    {selectedInst.ticker.replace(".JK", "")}
                  </h3>
                  <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${verdictBadge(selectedInst.verdict)}`}>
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
                className="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white flex items-center justify-center font-bold transition"
              >
                ✕
              </button>
            </div>

            <div className="grid grid-cols-3 gap-3 font-mono tabular-nums">
              <div className="p-3.5 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Area Beli Pullback</span>
                <span className="text-emerald-400 font-bold text-base block mt-0.5">
                  {selectedInst.execution_levels.pullback_entry != null
                    ? formatPrice(selectedInst.execution_levels.pullback_entry, selectedInst.currency)
                    : "N/A"}
                </span>
                <span className="block text-[11px] text-slate-400 mt-0.5">
                  R:R {selectedInst.execution_levels.rr_pullback ?? "-"}
                </span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Area Breakout</span>
                <span className="text-sky-300 font-bold text-base block mt-0.5">
                  {selectedInst.execution_levels.breakout_entry != null
                    ? formatPrice(selectedInst.execution_levels.breakout_entry, selectedInst.currency)
                    : "N/A"}
                </span>
                <span className="block text-[11px] text-slate-400 mt-0.5">
                  R:R {selectedInst.execution_levels.rr_breakout ?? "-"}
                </span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-900/75 border border-slate-800">
                <span className="text-slate-400 block text-[11px] font-sans">Batas Stop / Target</span>
                <span className="text-rose-400 font-bold text-base block mt-0.5">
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
              <p className="text-slate-200 leading-relaxed">{selectedInst.flow_and_positioning.detail}</p>
            </div>

            {selectedInst.fx_carry_simulation && (
              <div className="p-4 rounded-xl bg-amber-950/20 border border-amber-500/25 space-y-2.5">
                <span className="text-amber-200 font-semibold block">
                  Simulasi Dampak Kurs {selectedInst.fx_carry_simulation.pair} (Asumsi Imbal Hasil {selectedInst.fx_carry_simulation.assumed_asset_carry_pct}%)
                </span>
                <div className="grid grid-cols-3 gap-2.5 font-mono tabular-nums">
                  {selectedInst.fx_carry_simulation.scenarios.map((sc) => (
                    <div key={sc.label} className="p-2.5 rounded-lg bg-slate-900/80">
                      <span className="text-slate-400 block text-[11px] font-sans">{sc.label}</span>
                      <span className={`font-bold text-sm block mt-0.5 ${sc.net_return_in_base_pct >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                        {sc.net_return_in_base_pct >= 0 ? "+" : ""}
                        {sc.net_return_in_base_pct}%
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

            {/* Collapsible Technical Details (EMA/SMA + Formula Breakdown) */}
            <details className="disclosure">
              <summary className="text-xs font-semibold text-slate-300 hover:text-white">
                Lihat Rincian Teknikal &amp; Rumus Penilaian
              </summary>
              <div className="px-4 pb-4 pt-3 border-t border-slate-800/70 space-y-2.5 font-mono text-[11px] text-slate-300">
                <p>
                  EMA20: {selectedInst.price_action.ema20} · SMA50: {selectedInst.price_action.sma50} · SMA200: {selectedInst.price_action.sma200}
                </p>
                <p>
                  ATR(14): {selectedInst.price_action.atr14} · Volatilitas 60H: {selectedInst.price_action.realized_vol_60d_pct}%
                </p>
                <p className="text-sky-300">
                  Kekuatan Relatif (20H / 60H / 120H): {selectedInst.price_action.relative_strength?.rs_20d ?? "-"}% /{" "}
                  {selectedInst.price_action.relative_strength?.rs_60d ?? "-"}% /{" "}
                  {selectedInst.price_action.relative_strength?.rs_120d ?? "-"}%
                </p>
                {selectedInst.formula_breakdown && (
                  <div className="pt-2 border-t border-slate-800 space-y-1 text-slate-400">
                    {selectedInst.formula_breakdown.opportunity && <p>Peluang: {selectedInst.formula_breakdown.opportunity}</p>}
                    {selectedInst.formula_breakdown.momentum && <p>Momentum: {selectedInst.formula_breakdown.momentum}</p>}
                    {selectedInst.formula_breakdown.risk && <p>Risiko: {selectedInst.formula_breakdown.risk}</p>}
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
