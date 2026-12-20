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
  Cloud,
  Database,
  Info,
  Layers,
  LogIn,
  LogOut,
  RefreshCw,
  Shield,
  Sliders,
  Sparkles,
  Upload,
  Wifi,
  WifiOff,
} from "lucide-react";
import { onAuthStateChanged, type User } from "firebase/auth";
import {
  API_BASE,
  calculateBondMath,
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

const CHECKLIST_ITEMS = {
  daily: [
    { id: "m1", text: "US 10Y (ambang 4,70% / 5,15%) & Kurva 10Y–2Y" },
    { id: "m2", text: "SOFR–IORB Spread (<+20 bps) & Standing Repo Facility (SRF)" },
    { id: "m3", text: "Arus Asing Harian BEI (cek konfirmasi >=5 sesi di BMRI/BBCA/ADRO)" },
    { id: "m4", text: "USD/IDR & Harga aktual instrumen watchlist (tanpa data stale >2 hari)" },
  ],
  weekly: [
    { id: "m5", text: "ICI US MMF (Kamis): pisahkan Stock ($8T+) vs Weekly Flow" },
    { id: "m6", text: "Rekonsiliasi BofA (EPFR) vs LSEG (Lipper) setiap Jumat" },
    { id: "m7", text: "CFTC COT Disaggregated (52W & 3Y): Emas, Tembaga, WTI" },
    { id: "m8", text: "Suplai Stablecoin DefiLlama (7D/30D) & US High Yield OAS (<400 bps)" },
  ],
  monthly: [
    { id: "m9", text: "DJPPR Kemenkeu: Kepemilikan Asing SBN (Stock vs perubahan MoM)" },
    { id: "m10", text: "Bank Indonesia: Cadangan Devisa & RDG BI-Rate / Operasi SRBI" },
    { id: "m11", text: "World Gold Council: Pembelian fisik Bank Sentral & arus ETF" },
    { id: "m12", text: "Progres OJK/BEI & kalender review MSCI Indonesia / FTSE Russell" },
  ],
};

const CHECKLIST_STORAGE_KEY = "gm_radar_prd11_checklist";

export default function HomePage() {
  const [baseCurrency, setBaseCurrency] = useState<BaseCurrency>("IDR");
  const [activeTab, setActiveTab] = useState<TabId>("radar");
  const [snapshot, setSnapshot] = useState<RadarSnapshot | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [history, setHistory] = useState<SnapshotHistoryItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Live WebSocket state (dengan exponential backoff)
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [liveTicks, setLiveTicks] = useState<Record<string, LiveTick>>({});

  // Radar filter & detail modal state
  const [bucketFilter, setBucketFilter] = useState<string>("ALL");
  const [verdictFilter, setVerdictFilter] = useState<string>("ALL");
  const [showFormulaLegend, setShowFormulaLegend] = useState<boolean>(false);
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
        const [snap, h, hist] = await Promise.all([
          fetchSnapshot(baseCurrency, force),
          fetchHealth().catch(() => null),
          fetchHistory(10).catch(() => []),
        ]);
        setSnapshot(snap);
        if (h) setHealth(h);
        setHistory(hist);
        if (snap.fixed_income_sbn?.length > 0) {
          setBondResult((prev) => prev || snap.fixed_income_sbn[0]);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Gagal terhubung ke backend FastAPI");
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
    return [...list].sort(
      (a, b) => (b.scores.opportunity_score ?? -1) - (a.scores.opportunity_score ?? -1)
    );
  }, [snapshot, bucketFilter, verdictFilter]);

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
      return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40";
    if (verdict.startsWith("WATCH"))
      return "bg-cyan-500/20 text-cyan-300 border-cyan-500/40";
    return "bg-rose-500/20 text-rose-300 border-rose-500/40";
  };

  const plumbingOrder = [
    { key: "ust_10y", label: "UST 10Y", suffix: "%", stress: (v: number) => v >= 5.0 },
    { key: "curve_10y_2y", label: "10Y–2Y", suffix: "%", stress: (v: number) => v < 0 },
    { key: "sofr_effr_spread_bps", label: "SOFR–EFFR", suffix: " bps", stress: (v: number) => v >= 15 },
    { key: "on_rrp", label: "ON RRP", suffix: "B", stress: (v: number) => v < 10 },
    { key: "ofr_fsi", label: "OFR FSI", suffix: "", stress: (v: number) => v >= 1.5 },
    { key: "dxy", label: "DXY", suffix: "", stress: (v: number) => v >= 107 },
    { key: "usdidr", label: "USD/IDR", suffix: "", stress: (v: number) => v >= 18500 },
    { key: "stablecoin_mcap", label: "Stablecoin", suffix: "B", stress: () => false },
  ];

  const totalChecklistCount =
    CHECKLIST_ITEMS.daily.length + CHECKLIST_ITEMS.weekly.length + CHECKLIST_ITEMS.monthly.length;
  const doneChecklistCount = Object.values(checkedMap).filter(Boolean).length;

  return (
    <div className="min-h-screen flex flex-col">
      {/* MODULE 1: GLOBAL PULSE & REGIME HEADER */}
      <header className="sticky top-0 z-40 border-b border-terminal-border bg-terminal-bg/95 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-emerald-500 to-cyan-500 flex items-center justify-center font-mono font-bold text-slate-950 text-sm">
              MR
            </div>
            <div>
              <h1 className="text-sm sm:text-base font-bold text-white flex flex-wrap items-center gap-2">
                GLOBAL MONEY FLOW RADAR
                <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-emerald-500/15 text-emerald-300 border border-emerald-500/40">
                  {snapshot?.meta.mode || "CONNECTING"}
                </span>
                <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                  PRD v1.1
                </span>
              </h1>
              <p className="text-[11px] text-slate-400 font-mono">
                Update: {snapshot?.meta.generated_at_utc || "-"} &bull; DB: {health?.database_backend || "-"} &bull; Cache: {health?.cache_backend || "-"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex rounded-lg border border-terminal-border bg-slate-900 p-0.5 text-xs font-mono">
              {(["IDR", "USD"] as BaseCurrency[]).map((ccy) => (
                <button
                  key={ccy}
                  onClick={() => setBaseCurrency(ccy)}
                  className={`px-2.5 py-1 rounded-md font-bold transition ${
                    baseCurrency === ccy
                      ? "bg-emerald-500/25 text-emerald-300"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  {ccy}
                </button>
              ))}
            </div>

            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-mono border ${
                wsConnected
                  ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/30"
                  : "bg-slate-900 text-slate-400 border-slate-700"
              }`}
            >
              {wsConnected ? <Wifi className="w-3.5 h-3.5" /> : <WifiOff className="w-3.5 h-3.5" />}
              {wsConnected ? "WS LIVE" : "WS OFF"}
            </span>

            <button
              onClick={() => loadData(true)}
              disabled={loading}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>

            {user ? (
              <div className="flex items-center gap-1.5">
                <span className="hidden md:inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                  <Cloud className="w-3.5 h-3.5" />
                  {firestoreSynced ? "Firestore Synced" : user.email?.split("@")[0]}
                </span>
                <button
                  onClick={() => signOutUser()}
                  title={`Sign out (${user.email})`}
                  className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 flex items-center gap-1"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  Out
                </button>
              </div>
            ) : (
              <button
                onClick={handleGoogleSignIn}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 flex items-center gap-1.5"
              >
                <LogIn className="w-3.5 h-3.5" />
                Sign In
              </button>
            )}
          </div>
        </div>

        {(authError || (isEmbedded && !user)) && (
          <div className="border-t border-amber-500/30 bg-amber-950/30">
            <div className="max-w-7xl mx-auto px-4 py-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-amber-200">
              <span>{authError || "Untuk Google Sign-In & sinkronisasi Firestore, buka langsung di browser utama."}</span>
              <a
                href={typeof window !== "undefined" ? window.location.href : "https://money-flow-radar.cloud.run"}
                target="_blank"
                rel="noopener noreferrer"
                className="font-mono font-bold underline text-amber-300 hover:text-white"
              >
                Open in Browser to Sign In
              </a>
            </div>
          </div>
        )}

        {/* PLUMBING STRESS KPI STRIP */}
        {snapshot?.macro_plumbing && (
          <div className="border-t border-slate-800/70 bg-slate-950/70">
            <div className="max-w-7xl mx-auto px-4 py-2 overflow-x-auto">
              <div className="flex items-center gap-2.5 min-w-max">
                {plumbingOrder.map((item) => {
                  const m = snapshot.macro_plumbing[item.key];
                  if (!m || typeof m !== "object" || m.value == null) return null;
                  const stressed = item.stress(m.value);
                  return (
                    <div
                      key={item.key}
                      className={`px-2.5 py-1 rounded-lg border font-mono text-[11px] flex items-center gap-2 ${
                        stressed
                          ? "bg-rose-950/30 border-rose-500/40 text-rose-200"
                          : "bg-slate-900/80 border-slate-800 text-slate-200"
                      }`}
                    >
                      <span className="text-slate-400 text-[10px]">{item.label}</span>
                      <span className="font-bold">
                        {item.key === "usdidr" ? `Rp${m.value.toLocaleString()}` : `${m.value}${item.suffix}`}
                      </span>
                      <span className="text-[9px] text-slate-500">{m.observation_date?.slice(5)}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {/* NAV TABS (6 MODUL PRD §7) */}
        <div className="max-w-7xl mx-auto px-4 py-2.5 overflow-x-auto">
          <nav className="flex items-center gap-2 min-w-max">
            {[
              { id: "radar", label: "1. Deterministic Radar & R:R", icon: Activity },
              { id: "flows_lab", label: "2. Flow Reconciliation Lab", icon: BarChart3 },
              { id: "matrix_4d", label: "3. 4D Matrix & CFTC COT/TFF", icon: Layers },
              { id: "indonesia", label: "4. Indonesia Deep Dive & SBN FR", icon: Calculator },
              {
                id: "alerts",
                label: `5. Alerts (${snapshot?.alert_triggers?.length || 0}) & Checklist`,
                icon: Bell,
              },
              { id: "ai_studio", label: "6. AI Studio (Brief & Extractor)", icon: Sparkles },
            ].map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id as TabId)}
                  className={`px-3.5 py-2 rounded-lg text-xs font-semibold border transition flex items-center gap-1.5 ${
                    active
                      ? "bg-emerald-500/15 border-emerald-500 text-emerald-300"
                      : "border-terminal-border text-slate-400 hover:text-white"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {t.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-4 py-6 space-y-6 flex-1">
        {error && (
          <div className="glass-card rounded-xl p-4 border-l-4 border-l-rose-500 flex items-start gap-3 text-xs text-rose-200">
            <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0" />
            <div>
              <p className="font-bold text-rose-300">Koneksi Backend FastAPI Bermasalah</p>
              <p className="mt-1">
                {error}. Endpoint aktif: <code>{API_BASE || "(same-origin proxy)"}</code>.
              </p>
            </div>
          </div>
        )}

        {/* LIVE CRYPTO TICKER BAR (BTC, ETH, ALGO, NEAR + Funding/OI) */}
        {Object.keys(liveTicks).length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {Object.values(liveTicks).map((tk) => {
              const chg = tk.open_24h ? ((tk.price - tk.open_24h) / tk.open_24h) * 100 : 0;
              return (
                <div key={tk.ticker} className="glass-card rounded-xl px-3.5 py-2.5 flex items-center justify-between">
                  <div>
                    <p className="text-[10px] font-mono text-slate-400">{tk.ticker} (LIVE BINANCE)</p>
                    <p className="text-sm font-bold font-mono text-white">${tk.price.toLocaleString()}</p>
                    {tk.funding_rate_pct != null && (
                      <p className="text-[10px] font-mono text-cyan-300">
                        Funding: {tk.funding_rate_pct > 0 ? "+" : ""}
                        {tk.funding_rate_pct}% {tk.open_interest != null ? `• OI: ${tk.open_interest.toLocaleString()}` : ""}
                      </p>
                    )}
                  </div>
                  <span className={`text-xs font-mono font-bold ${chg >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                    {chg >= 0 ? "+" : ""}
                    {chg.toFixed(2)}%
                  </span>
                </div>
              );
            })}
          </div>
        )}

        {/* ==================== TAB 1: DETERMINISTIC RADAR & R:R SIMULATOR ==================== */}
        {activeTab === "radar" && (
          <section className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-bold text-white flex items-center gap-2">
                  Tradable Universe Indonesia ({filteredInstruments.length} Instrumen) — Basis {baseCurrency}
                  <button
                    onClick={() => setShowFormulaLegend((v) => !v)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-mono bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700"
                  >
                    <Info className="w-3 h-3" /> Rumus PRD §6
                  </button>
                </h2>
                <p className="text-xs text-slate-400">
                  Klik baris instrumen untuk rincian EMA/SMA, RS 20D/60D/120D, 3 skenario R:R, transparansi rumus, &amp; simulasi FX Carry.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="px-2.5 py-1 rounded-lg text-[11px] font-mono bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  BUY: {verdictCounts.buy}
                </span>
                <span className="px-2.5 py-1 rounded-lg text-[11px] font-mono bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                  WATCH: {verdictCounts.watch}
                </span>
                <span className="px-2.5 py-1 rounded-lg text-[11px] font-mono bg-rose-500/15 text-rose-300 border border-rose-500/30">
                  WAIT: {verdictCounts.wait}
                </span>
              </div>
            </div>

            {showFormulaLegend && (
              <div className="glass-card rounded-xl p-4 border-l-4 border-l-cyan-400 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs text-slate-300">
                <div>
                  <p className="font-bold text-emerald-400">Opportunity (0–100)</p>
                  <p className="mt-1 font-mono text-[11px]">0.35×Flow + 0.35×R:R + 0.30×Fundamental</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">BUY wajib Opp ≥ 75, R:R ≥ 2.0, Flow ≠ NEGATIVE, Conf ≠ LOW.</p>
                </div>
                <div>
                  <p className="font-bold text-cyan-300">Momentum &amp; ATR Levels</p>
                  <p className="mt-1 font-mono text-[11px]">50% RS(20/60/120D) + 50% Trend Structure</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">PB = Sup+0.25·ATR | BO = Res+0.10·ATR | SL = Sup−0.50·ATR.</p>
                </div>
                <div>
                  <p className="font-bold text-rose-400">Risk Score (0–100)</p>
                  <p className="mt-1 font-mono text-[11px]">0.40×Vol/Dur + 0.30×(Policy+FX) + 0.30×ADTV/COT</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">Guardrail: R:R &lt; 1.5 atau data &gt;2 hari bursa otomatis WAIT.</p>
                </div>
              </div>
            )}

            {/* Filters */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-2">
                {[
                  { k: "ALL", l: "Semua Bucket" },
                  { k: "CAPITAL_PRESERVATION", l: "Preservation" },
                  { k: "EARLY_CAPITAL_ROTATION", l: "Early Rotation" },
                  { k: "SPECULATIVE_ASYMMETRIC", l: "Speculative" },
                ].map((f) => (
                  <button
                    key={f.k}
                    onClick={() => setBucketFilter(f.k)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
                      bucketFilter === f.k
                        ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
                        : "bg-slate-900 text-slate-400 border-slate-700"
                    }`}
                  >
                    {f.l}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {["ALL", "BUY", "WATCH", "WAIT"].map((vf) => (
                  <button
                    key={vf}
                    onClick={() => setVerdictFilter(vf)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-mono border ${
                      verdictFilter === vf
                        ? "bg-cyan-500/20 text-cyan-300 border-cyan-500/40"
                        : "bg-slate-900 text-slate-400 border-slate-700"
                    }`}
                  >
                    {vf}
                  </button>
                ))}
              </div>
            </div>

            {/* Chart.js Comparison Bar Chart */}
            {filteredInstruments.length > 0 && (
              <div className="glass-card rounded-xl p-4">
                <p className="text-xs font-bold text-slate-300 mb-2">
                  Visualisasi 4D Scoring (Top 12 Instrumen Terurut Opportunity Score)
                </p>
                <RadarScoresChart instruments={filteredInstruments} />
              </div>
            )}

            {/* Universe Table */}
            <div className="glass-card rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400 font-mono text-[10px] uppercase bg-slate-950/60">
                      <th className="py-3 px-3">Ticker &amp; Aset</th>
                      <th className="py-3 px-3">Harga &amp; Tgl</th>
                      <th className="py-3 px-3">Opp / Mom / Risk</th>
                      <th className="py-3 px-3">Flow 20D</th>
                      <th className="py-3 px-3">R:R (Cur / PB / BO)</th>
                      <th className="py-3 px-3">Conf</th>
                      <th className="py-3 px-3">Gatekeeper Verdict</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {filteredInstruments.map((inst) => {
                      const live = liveTicks[inst.ticker] || inst.live_tick;
                      const dispPrice = live ? live.price : inst.price_action.last_close;
                      return (
                        <tr
                          key={inst.ticker}
                          onClick={() => setSelectedInst(inst)}
                          className="hover:bg-slate-900/70 cursor-pointer transition"
                        >
                          <td className="py-3 px-3">
                            <span className="font-bold font-mono text-white block">{inst.ticker}</span>
                            <span className="text-[11px] text-slate-400">{inst.name}</span>
                          </td>
                          <td className="py-3 px-3 font-mono">
                            <span className="text-slate-100 font-bold block">
                              {dispPrice != null ? `${inst.currency} ${dispPrice.toLocaleString()}` : "N/A"}
                            </span>
                            <span className={`text-[10px] ${inst.price_action.is_stale ? "text-rose-400" : "text-slate-400"}`}>
                              {live ? "LIVE WS" : inst.price_action.observation_date || "STALE"}
                            </span>
                          </td>
                          <td className="py-3 px-3 font-mono">
                            <span className="text-emerald-400 font-bold">{inst.scores.opportunity_score ?? "-"}</span>
                            {" / "}
                            <span className="text-cyan-300">{inst.scores.momentum_score ?? "-"}</span>
                            {" / "}
                            <span className="text-rose-400">{inst.scores.risk_score ?? "-"}</span>
                          </td>
                          <td className="py-3 px-3 font-mono">
                            <span
                              className={`text-[10px] font-bold ${
                                inst.flow_and_positioning.flow_20d_status === "POSITIVE"
                                  ? "text-emerald-400"
                                  : inst.flow_and_positioning.flow_20d_status === "NEGATIVE"
                                  ? "text-rose-400"
                                  : "text-amber-300"
                              }`}
                            >
                              {inst.flow_and_positioning.flow_20d_status}
                            </span>
                          </td>
                          <td className="py-3 px-3 font-mono text-[11px] text-slate-300">
                            {inst.bucket === "CAPITAL_PRESERVATION"
                              ? "Carry (Low Dur)"
                              : `${inst.execution_levels.rr_current ?? "-"} / ${inst.execution_levels.rr_pullback ?? "-"} / ${inst.execution_levels.rr_breakout ?? "-"}`}
                          </td>
                          <td className="py-3 px-3 font-mono text-[10px] text-amber-300">
                            {inst.scores.evidence_confidence}
                          </td>
                          <td className="py-3 px-3">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold border ${verdictBadge(inst.verdict)}`}>
                              {inst.verdict}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {/* ==================== TAB 2: FLOW RECONCILIATION LAB (PRD §7.2) ==================== */}
        {activeTab === "flows_lab" && snapshot && (
          <section className="space-y-6">
            <div className="glass-card rounded-xl p-5 space-y-4">
              <div className="flex flex-wrap justify-between items-start gap-2">
                <div>
                  <h2 className="text-base font-bold text-white">
                    Flow Reconciliation Lab: BofA (EPFR) vs. LSEG (Lipper) vs. ICI
                  </h2>
                  <p className="text-xs text-slate-400">
                    Pemisahan tegas antara penyedia data &amp; dimensi Stock vs. Weekly Net Flow agar tidak terjadi distorsi narasi pasar.
                  </p>
                </div>
                <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  SEPARATE PROVIDERS
                </span>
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
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400 font-mono text-[10px] uppercase">
                            <th className="py-2.5 px-2.5">Provider</th>
                            <th className="py-2.5 px-2.5">Kelas Aset</th>
                            <th className="py-2.5 px-2.5">Dimensi</th>
                            <th className="py-2.5 px-2.5">Weekly Flow / Stock</th>
                            <th className="py-2.5 px-2.5">Universe &amp; Interpretasi</th>
                            <th className="py-2.5 px-2.5">Conf</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70">
                          {combinedFlows.map((r, idx) => (
                          <tr key={`${r.provider}-${r.asset_class}-${idx}`} className="hover:bg-slate-900/60">
                            <td className="py-2.5 px-2.5 font-mono font-bold text-cyan-300">{r.provider}</td>
                            <td className="py-2.5 px-2.5 font-semibold text-white">
                              {r.asset_class}
                              <span className="block text-[10px] font-mono text-slate-500">{r.period}</span>
                            </td>
                            <td className="py-2.5 px-2.5">
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                                  r.dimension === "STOCK"
                                    ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                                    : "bg-cyan-500/15 text-cyan-300 border-cyan-500/30"
                                }`}
                              >
                                {r.dimension}
                              </span>
                            </td>
                            <td className="py-2.5 px-2.5 font-mono font-bold">
                              <span className={r.net_flow_usd_b >= 0 ? "text-emerald-400" : "text-rose-400"}>
                                {r.net_flow_usd_b >= 0 ? "+" : ""}${r.net_flow_usd_b}B
                              </span>
                              {r.stock_usd_t != null && (
                                <span className="block text-[10px] text-amber-300">Stock: ${r.stock_usd_t}T</span>
                              )}
                            </td>
                            <td className="py-2.5 px-2.5 text-slate-300">
                              <span className="block text-slate-400 text-[11px]">{r.universe_note}</span>
                              <span>{r.interpretation}</span>
                            </td>
                            <td className="py-2.5 px-2.5 font-mono text-[10px] text-amber-300">{r.confidence}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
                );
              })()}
            </div>

            {/* Structured Weekly Fund Flow Ingestion Form (PRD §9) */}
            <form onSubmit={handleFundFlowSubmit} className="glass-card rounded-xl p-5 space-y-3 text-xs max-w-3xl">
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Sliders className="w-4 h-4 text-cyan-400" />
                Input Data Fund Flow Mingguan Terstruktur (BofA / LSEG / ICI)
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <label className="block">
                  <span className="text-slate-400">Provider</span>
                  <input value={fundForm.provider} onChange={(e) => setFundForm({ ...fundForm, provider: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                </label>
                <label className="block">
                  <span className="text-slate-400">Kelas Aset / Region</span>
                  <input value={fundForm.asset_class} onChange={(e) => setFundForm({ ...fundForm, asset_class: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                </label>
                <label className="block">
                  <span className="text-slate-400">Weekly Net Flow ($B)</span>
                  <input type="number" step="0.01" value={fundForm.net_flow_usd_b} onChange={(e) => setFundForm({ ...fundForm, net_flow_usd_b: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                </label>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-slate-400">Universe / Metodologi</span>
                  <input value={fundForm.universe_note} onChange={(e) => setFundForm({ ...fundForm, universe_note: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                </label>
                <label className="block">
                  <span className="text-slate-400">Interpretasi</span>
                  <input value={fundForm.interpretation} onChange={(e) => setFundForm({ ...fundForm, interpretation: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
                </label>
              </div>
              <button type="submit" className="px-4 py-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold">
                Tambah ke Rekonsiliasi Flow
              </button>
              {fundMsg && <p className="text-emerald-300 font-mono">{fundMsg}</p>}
            </form>
          </section>
        )}

        {/* ==================== TAB 3: 4D MATRIX & CFTC COT (PRD §7.3) ==================== */}
        {activeTab === "matrix_4d" && snapshot && (
          <section className="space-y-6">
            {/* 4D Cross-Asset Matrix */}
            {snapshot.matrix_4d && (
              <div className="glass-card rounded-xl p-5">
                <h2 className="text-base font-bold text-white mb-1">
                  4D Cross-Asset Matrix: Stock vs. Flow vs. Positioning vs. Price Action
                </h2>
                <p className="text-xs text-slate-400 mb-4">
                  Guardrail PRD §2.2: Mencegah pencampuran antara saldo besar (Stock), arus masuk/keluar baru (Flow), posisi derivatif (Positioning), dan pantulan harga (Price Action).
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs border-collapse">
                    <thead>
                      <tr className="border-b border-slate-800 text-slate-400 font-mono text-[10px] uppercase">
                        <th className="py-2.5 px-2.5">Pasar / Instrumen</th>
                        <th className="py-2.5 px-2.5">A. Stock / Ownership</th>
                        <th className="py-2.5 px-2.5">B. Net Flow Terbaru</th>
                        <th className="py-2.5 px-2.5">C. Positioning (COT/Inst)</th>
                        <th className="py-2.5 px-2.5">D. Price Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {snapshot.matrix_4d.map((row) => (
                        <tr key={row.market} className="hover:bg-slate-900/60">
                          <td className="py-2.5 px-2.5 font-bold text-white">{row.market}</td>
                          <td className="py-2.5 px-2.5 text-amber-200">{row.stock_ownership}</td>
                          <td className="py-2.5 px-2.5 text-emerald-300">{row.net_flow}</td>
                          <td className="py-2.5 px-2.5 text-slate-300">{row.positioning}</td>
                          <td className="py-2.5 px-2.5 font-mono text-cyan-300 text-[11px]">{row.price_action}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* CFTC COT 52W & 3Y */}
            <div>
              <h2 className="text-base font-bold text-white mb-3">
                CFTC Disaggregated COT — Indeks Persentil 52-Minggu &amp; 3-Tahun (156W)
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {Object.entries(snapshot.cftc_cot).map(([mkt, c]) => (
                  <div key={mkt} className="glass-card rounded-xl p-4 space-y-3">
                    <div className="flex justify-between items-center">
                      <span className="font-mono font-bold text-white">{mkt}</span>
                      <span className="text-[10px] font-mono text-emerald-400">
                        Div 52W: {c.divergence_score} {c.divergence_3y_score != null ? `• 3Y: ${c.divergence_3y_score}` : ""}
                      </span>
                    </div>
                    <div className="space-y-2 text-xs font-mono">
                      <div>
                        <div className="flex justify-between text-slate-400 mb-1">
                          <span>Managed Money (52W / 3Y)</span>
                          <span>
                            {c.managed_money_52w_index} / {c.managed_money_3y_index ?? "-"}
                          </span>
                        </div>
                        <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                          <div className="h-full bg-rose-400" style={{ width: `${c.managed_money_52w_index}%` }} />
                        </div>
                      </div>
                      <div>
                        <div className="flex justify-between text-slate-400 mb-1">
                          <span>Producers / Hedgers (52W / 3Y)</span>
                          <span>
                            {c.producers_52w_index} / {c.producers_3y_index ?? "-"}
                          </span>
                        </div>
                        <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                          <div className="h-full bg-emerald-400" style={{ width: `${c.producers_52w_index}%` }} />
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* CFTC Financial Futures (TFF) — S&P 500 E-mini, UST 10Y & UST 2Y */}
            {snapshot.cftc_tff && Object.keys(snapshot.cftc_tff).length > 0 && (
              <div>
                <h2 className="text-base font-bold text-white mb-3">
                  CFTC Financial Futures (TFF) — Asset Managers vs. Leveraged Funds (52W &amp; 3Y)
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  {Object.entries(snapshot.cftc_tff).map(([mkt, t]) => {
                    if (!t || t.error || t.asset_mgr_52w_index == null || t.lev_funds_52w_index == null) return null;
                    return (
                      <div key={mkt} className="glass-card rounded-xl p-4 space-y-3">
                        <div className="flex justify-between items-center">
                          <span className="font-mono font-bold text-white">{mkt.replace(/_/g, " ")}</span>
                          <span className="text-[10px] font-mono text-cyan-300">
                            Div: {t.divergence_score} &bull; {t.observation_date}
                          </span>
                        </div>
                        <div className="space-y-2 text-xs font-mono">
                          <div>
                            <div className="flex justify-between text-slate-400 mb-1">
                              <span>Asset Managers (52W / 3Y)</span>
                              <span>
                                {t.asset_mgr_52w_index} / {t.asset_mgr_3y_index ?? "-"}
                              </span>
                            </div>
                            <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                              <div className="h-full bg-cyan-400" style={{ width: `${t.asset_mgr_52w_index}%` }} />
                            </div>
                          </div>
                          <div>
                            <div className="flex justify-between text-slate-400 mb-1">
                              <span>Leveraged Funds (52W / 3Y)</span>
                              <span>
                                {t.lev_funds_52w_index} / {t.lev_funds_3y_index ?? "-"}
                              </span>
                            </div>
                            <div className="h-2 bg-slate-900 rounded-full overflow-hidden">
                              <div className="h-full bg-amber-400" style={{ width: `${t.lev_funds_52w_index}%` }} />
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Full Macro Plumbing Provenance Grid */}
            <div>
              <h2 className="text-base font-bold text-white mb-3 flex items-center gap-2">
                <Database className="w-4 h-4 text-cyan-400" />
                Macro Plumbing &amp; Full Data Provenance
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {Object.entries(snapshot.macro_plumbing).map(([key, m]) => {
                  if (!m || typeof m !== "object" || !("metric_id" in m)) return null;
                  return (
                    <div key={key} className="glass-card rounded-xl p-4">
                      <div className="flex justify-between items-center text-[10px] font-mono text-slate-400">
                        <span>
                          {m.provider} &bull; {m.dimension}
                        </span>
                        <span>{m.observation_date}</span>
                      </div>
                      <p className="text-xs font-semibold text-slate-200 mt-1 uppercase">
                        {m.metric_id.replace(/_/g, " ")}
                      </p>
                      <p className="text-xl font-bold font-mono text-white mt-1">
                        {m.value != null ? m.value.toLocaleString() : "N/A"}{" "}
                        <span className="text-[11px] text-slate-400">{m.unit}</span>
                      </p>
                      {m.weekly_flow != null && (
                        <p className={`text-xs font-mono mt-1 ${m.weekly_flow >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                          Weekly Chg: {m.weekly_flow >= 0 ? "+" : ""}
                          {m.weekly_flow}
                        </p>
                      )}
                      <a
                        href={m.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-2 inline-flex items-center gap-1 text-[10px] font-mono text-cyan-400 hover:underline"
                      >
                        Sumber Primer <ArrowUpRight className="w-3 h-3" />
                      </a>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        )}

        {/* ==================== TAB 4: INDONESIA DEEP DIVE & SBN FR BOND MATH (PRD §7.5) ==================== */}
        {activeTab === "indonesia" && snapshot && (
          <section className="space-y-6">
            {/* Indonesia Macro Strip */}
            {snapshot.indonesia_deep_dive && (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 font-mono">
                  <div className="glass-card rounded-xl p-3.5">
                    <span className="text-[10px] text-slate-400 block">
                      IHSG Close ({snapshot.indonesia_deep_dive.macro_kpis.ihsg_obs_date || "LIVE"})
                    </span>
                    <span className="text-lg font-bold text-emerald-400">
                      {snapshot.indonesia_deep_dive.macro_kpis.ihsg_close.toLocaleString()}
                    </span>
                    <span className="block text-[10px] text-slate-400">
                      1D {snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct >= 0 ? "+" : ""}
                      {snapshot.indonesia_deep_dive.macro_kpis.ihsg_1d_pct}% | YTD {snapshot.indonesia_deep_dive.macro_kpis.ihsg_ytd_pct}%
                    </span>
                  </div>
                  <div className="glass-card rounded-xl p-3.5 border-rose-500/30">
                    <span className="text-[10px] text-rose-300 block">Net Foreign BEI</span>
                    <span className="text-lg font-bold text-rose-400">
                      Rp{snapshot.indonesia_deep_dive.macro_kpis.net_foreign_1d_idr_b}M
                    </span>
                    <span className="block text-[10px] text-slate-400">
                      YTD Rp{snapshot.indonesia_deep_dive.macro_kpis.net_foreign_ytd_idr_t}T
                    </span>
                  </div>
                  <div className="glass-card rounded-xl p-3.5">
                    <span className="text-[10px] text-slate-400 block">BI-Rate / SBN 10Y</span>
                    <span className="text-lg font-bold text-amber-300">
                      {snapshot.indonesia_deep_dive.macro_kpis.bi_rate_pct}% / {snapshot.indonesia_deep_dive.macro_kpis.sbn_10y_yield_pct}%
                    </span>
                    <span className="block text-[10px] text-slate-400">Spread +194 bps</span>
                  </div>
                  <div className="glass-card rounded-xl p-3.5">
                    <span className="text-[10px] text-slate-400 block">Cadangan Devisa</span>
                    <span className="text-lg font-bold text-white">
                      ${snapshot.indonesia_deep_dive.macro_kpis.fx_reserves_usd_b}B
                    </span>
                    <span className="block text-[10px] text-emerald-400">Bank Indonesia</span>
                  </div>
                  <div className="glass-card rounded-xl p-3.5 border-amber-500/30">
                    <span className="text-[10px] text-amber-300 block">USD/IDR</span>
                    <span className="text-lg font-bold text-amber-300">
                      Rp{snapshot.indonesia_deep_dive.macro_kpis.usdidr.toLocaleString()}
                    </span>
                    <span className="block text-[10px] text-slate-400">Acuan FX Risk</span>
                  </div>
                  <div className="glass-card rounded-xl p-3.5 border-emerald-500/30">
                    <span className="text-[10px] text-emerald-300 block">Asing SBN (STOCK)</span>
                    <span className="text-lg font-bold text-emerald-400">Rp943,16T</span>
                    <span className="block text-[10px] text-emerald-300">+Rp27,06T MoM</span>
                  </div>
                </div>

                {/* BEI Foreign Flow 1D/5D/20D/YTD Table + MSCI/FTSE Calendar */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                  <div className="lg:col-span-8 glass-card rounded-xl p-5">
                    <h2 className="text-sm font-bold text-white mb-3">
                      Pantauan Foreign Flow Emiten BEI (1D / 5D / 20D vs. YTD)
                    </h2>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse font-mono">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400 text-[10px] uppercase">
                            <th className="py-2 px-2">Emiten</th>
                            <th className="py-2 px-2">1D (M)</th>
                            <th className="py-2 px-2">5D (M)</th>
                            <th className="py-2 px-2">20D (M)</th>
                            <th className="py-2 px-2">YTD (T)</th>
                            <th className="py-2 px-2">Status 20D</th>
                            <th className="py-2 px-2">Verdict</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70">
                          {snapshot.indonesia_deep_dive.idx_stocks.map((st) => (
                            <tr key={st.ticker} className="hover:bg-slate-900/60">
                              <td className="py-2.5 px-2 font-bold text-white">
                                {st.ticker}
                                {st.has_manual_override && (
                                  <span className="ml-1.5 px-1 py-0.5 text-[9px] rounded bg-cyan-500/20 text-cyan-300">
                                    OVR
                                  </span>
                                )}
                              </td>
                              <td className={`py-2.5 px-2 ${(st.net_1d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {st.net_1d_idr_b != null ? `${st.net_1d_idr_b >= 0 ? "+" : ""}${st.net_1d_idr_b}` : "-"}
                              </td>
                              <td className={`py-2.5 px-2 ${(st.net_5d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {st.net_5d_idr_b != null ? `${st.net_5d_idr_b >= 0 ? "+" : ""}${st.net_5d_idr_b}` : "-"}
                              </td>
                              <td className={`py-2.5 px-2 ${(st.net_20d_idr_b ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {st.net_20d_idr_b != null ? `${st.net_20d_idr_b >= 0 ? "+" : ""}${st.net_20d_idr_b}` : "-"}
                              </td>
                              <td className={`py-2.5 px-2 ${(st.net_ytd_idr_t ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                                {st.net_ytd_idr_t != null ? `${st.net_ytd_idr_t >= 0 ? "+" : ""}${st.net_ytd_idr_t}T` : "-"}
                              </td>
                              <td className="py-2.5 px-2 text-[10px] text-amber-300">{st.flow_20d_status}</td>
                              <td className="py-2.5 px-2">
                                <span className={`px-1.5 py-0.5 rounded text-[9px] font-bold border ${verdictBadge(st.verdict)}`}>
                                  {st.verdict}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="lg:col-span-4 glass-card rounded-xl p-5 space-y-3">
                    <h2 className="text-sm font-bold text-amber-300 flex items-center gap-2">
                      <Calendar className="w-4 h-4" />
                      Kalender MSCI / FTSE &amp; BI
                    </h2>
                    <div className="space-y-2.5 text-xs">
                      {snapshot.indonesia_deep_dive.index_review_calendar.map((ev, i) => (
                        <div key={i} className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                          <div className="flex justify-between items-center font-mono text-[10px]">
                            <span className="text-cyan-300 font-bold">{ev.index_provider}</span>
                            <span className="text-amber-300">{ev.target_date}</span>
                          </div>
                          <p className="font-semibold text-white mt-1">{ev.event}</p>
                          <p className="text-[11px] text-slate-400 mt-0.5">{ev.impact}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </>
            )}

            {/* SBN FR Bond Math Calculator (dengan Accrued Interest & Dirty Price) */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <form onSubmit={handleBondCalc} className="lg:col-span-5 glass-card rounded-xl p-5 space-y-3 text-xs">
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <Calculator className="w-4 h-4 text-emerald-400" />
                  Kalkulator Bond Math SBN Seri FR (Non-Cash)
                </h2>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block">
                    <span className="text-slate-400">Seri FR</span>
                    <input value={bondForm.series_code} onChange={(e) => setBondForm({ ...bondForm, series_code: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Clean Price (%)</span>
                    <input type="number" step="0.01" value={bondForm.clean_price_pct} onChange={(e) => setBondForm({ ...bondForm, clean_price_pct: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Accrued Interest (%)</span>
                    <input type="number" step="0.01" value={bondForm.accrued_interest_pct} onChange={(e) => setBondForm({ ...bondForm, accrued_interest_pct: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Kupon Bruto (%)</span>
                    <input type="number" step="0.01" value={bondForm.coupon_rate_pct} onChange={(e) => setBondForm({ ...bondForm, coupon_rate_pct: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Jatuh Tempo</span>
                    <input type="date" value={bondForm.maturity_date} onChange={(e) => setBondForm({ ...bondForm, maturity_date: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Horizon (Bulan)</span>
                    <input type="number" min={1} max={60} value={bondForm.horizon_months} onChange={(e) => setBondForm({ ...bondForm, horizon_months: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Target Yield (bps, &lt;0)</span>
                    <input type="number" value={bondForm.target_yield_bps} onChange={(e) => setBondForm({ ...bondForm, target_yield_bps: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Stop Yield (bps, &gt;0)</span>
                    <input type="number" value={bondForm.stop_yield_bps} onChange={(e) => setBondForm({ ...bondForm, stop_yield_bps: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                  </label>
                </div>
                {bondError && (
                  <p className="p-2.5 rounded-lg bg-rose-950/40 border border-rose-500/40 text-rose-300 font-mono">
                    {bondError}
                  </p>
                )}
                <button type="submit" disabled={bondLoading} className="w-full py-2.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold transition">
                  {bondLoading ? "Menghitung..." : "Hitung YTM, Dirty Price, ModDur & R:R"}
                </button>
              </form>

              <div className="lg:col-span-7 glass-card rounded-xl p-5 space-y-4">
                {bondResult ? (
                  <>
                    <div className="flex flex-wrap justify-between items-start gap-2 border-b border-slate-800 pb-3">
                      <div>
                        <h3 className="text-base font-bold text-white">{bondResult.name}</h3>
                        <p className="text-[11px] text-amber-300 mt-0.5 flex items-center gap-1">
                          <Shield className="w-3.5 h-3.5" /> {bondResult.warning}
                        </p>
                      </div>
                      <span className={`px-2.5 py-1 rounded text-[10px] font-mono font-bold border ${verdictBadge(bondResult.verdict)}`}>
                        {bondResult.verdict}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs font-mono">
                      <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                        <span className="text-slate-400 block text-[10px]">YTM Gross</span>
                        <span className="text-base font-bold text-emerald-400">{bondResult.bond_specs.ytm_gross_pct}%</span>
                      </div>
                      <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                        <span className="text-slate-400 block text-[10px]">Dirty Price</span>
                        <span className="text-base font-bold text-white">{bondResult.bond_specs.dirty_price_pct ?? bondResult.bond_specs.clean_price_pct}%</span>
                      </div>
                      <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                        <span className="text-slate-400 block text-[10px]">Net Yield</span>
                        <span className="text-base font-bold text-cyan-300">{bondResult.bond_specs.net_current_yield_pct}%</span>
                      </div>
                      <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                        <span className="text-slate-400 block text-[10px]">Mod. Duration</span>
                        <span className="text-base font-bold text-amber-300">{bondResult.bond_specs.modified_duration_yrs}y</span>
                      </div>
                      <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                        <span className="text-slate-400 block text-[10px]">R:R Simulasi</span>
                        <span className="text-base font-bold text-emerald-400">1 : {bondResult.scenario_math.risk_reward_ratio}</span>
                      </div>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                      <div className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/30">
                        <p className="font-bold text-emerald-300">
                          Skenario Target ({bondResult.scenario_math.target_yield_shift_bps} bps → {bondResult.scenario_math.target_yield_pct}%)
                        </p>
                        <p className="mt-1 font-mono text-white">
                          Total Return {bondResult.scenario_math.horizon_months}M Net: +{bondResult.scenario_math.target_total_return_net_pct}%
                        </p>
                      </div>
                      <div className="p-3 rounded-lg bg-rose-950/30 border border-rose-500/30">
                        <p className="font-bold text-rose-300">
                          Skenario Stop (+{bondResult.scenario_math.stop_yield_shift_bps} bps → {bondResult.scenario_math.stop_yield_pct}%)
                        </p>
                        <p className="mt-1 font-mono text-white">
                          MTM Shock: {bondResult.scenario_math.stop_mtm_drawdown_pct}% (Convexity: {bondResult.bond_specs.convexity})
                        </p>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">Klik tombol hitung untuk menjalankan simulasi Bond Math.</p>
                )}
              </div>
            </div>

            {/* IDX Flow Override Form (Recalculates Opportunity & Gatekeeper Verdict!) */}
            <form onSubmit={handleFlowSubmit} className="glass-card rounded-xl p-5 space-y-3 text-xs max-w-3xl">
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Sliders className="w-4 h-4 text-cyan-400" />
                Override Arus Asing BEI / Fund Flow (Recalculate Verdict Deterministik)
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <label className="block">
                  <span className="text-slate-400">Ticker</span>
                  <input value={flowForm.ticker} onChange={(e) => setFlowForm({ ...flowForm, ticker: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                </label>
                <label className="block">
                  <span className="text-slate-400">Status Flow 20D</span>
                  <select value={flowForm.flow_20d_status} onChange={(e) => setFlowForm({ ...flowForm, flow_20d_status: e.target.value as "POSITIVE" | "NEUTRAL" | "NEGATIVE" })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono">
                    <option value="POSITIVE">POSITIVE</option>
                    <option value="NEUTRAL">NEUTRAL</option>
                    <option value="NEGATIVE">NEGATIVE</option>
                  </select>
                </label>
                <label className="block">
                  <span className="text-slate-400">Flow Score (0–100)</span>
                  <input type="number" min={0} max={100} value={flowForm.flow_score} onChange={(e) => setFlowForm({ ...flowForm, flow_score: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                </label>
                <label className="block">
                  <span className="text-slate-400">Fundamental (0–100)</span>
                  <input type="number" min={0} max={100} value={flowForm.fundamental_score} onChange={(e) => setFlowForm({ ...flowForm, fundamental_score: +e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono" />
                </label>
              </div>
              <label className="block">
                <span className="text-slate-400">Catatan &amp; Bukti Arus</span>
                <input value={flowForm.note} onChange={(e) => setFlowForm({ ...flowForm, note: e.target.value })} className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white" />
              </label>
              <button type="submit" className="px-4 py-2.5 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold">
                Simpan Override &amp; Recalculate Snapshot
              </button>
              {flowMsg && <p className="text-emerald-300 font-mono">{flowMsg}</p>}
            </form>

            {/* Upload CSV BEI di Browser (Batch Foreign Flow Import) */}
            <div className="glass-card rounded-xl p-5 space-y-3 text-xs max-w-4xl">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-bold text-white flex items-center gap-2">
                    <Upload className="w-4 h-4 text-emerald-400" />
                    Upload CSV Foreign Flow BEI (Batch Update via Browser)
                  </h2>
                  <p className="text-slate-400 mt-0.5">
                    Unggah file CSV dengan header seperti <code>ticker,net_foreign,note</code> atau <code>kode,flow_score,status,note</code> (format koma/titik-koma).
                  </p>
                </div>
                <label className="cursor-pointer px-3.5 py-2 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 font-mono font-bold inline-flex items-center gap-1.5">
                  <Upload className="w-3.5 h-3.5" />
                  Pilih File CSV
                  <input type="file" accept=".csv,text/csv" onChange={handleBeiCsvUpload} className="hidden" />
                </label>
              </div>
              {csvMsg && <p className="text-cyan-300 font-mono">{csvMsg}</p>}
              {csvPreview.length > 0 && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-mono text-[11px] border-collapse">
                      <thead>
                        <tr className="border-b border-slate-800 text-slate-400 uppercase">
                          <th className="py-1.5 px-2">Ticker</th>
                          <th className="py-1.5 px-2">Score</th>
                          <th className="py-1.5 px-2">Status 20D</th>
                          <th className="py-1.5 px-2">Catatan</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {csvPreview.map((r) => (
                          <tr key={r.ticker}>
                            <td className="py-1.5 px-2 font-bold text-white">{r.ticker}</td>
                            <td className="py-1.5 px-2 text-cyan-300">{r.flow_score}</td>
                            <td className="py-1.5 px-2 text-amber-300">{r.flow_20d_status}</td>
                            <td className="py-1.5 px-2 text-slate-300">{r.note}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <button
                    type="button"
                    disabled={csvSaving}
                    onClick={handleSaveCsvBatch}
                    className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold disabled:opacity-50"
                  >
                    {csvSaving ? "Menyimpan..." : `Simpan Semua (${csvPreview.length} Emiten) ke Firestore & Recalculate`}
                  </button>
                </div>
              )}
            </div>

            {/* 14 HSC Blacklist Warning Card (FTSE Russell / S&P DJI High Shareholding Concentration) */}
            {snapshot.indonesia_deep_dive?.hsc_blacklist && snapshot.indonesia_deep_dive.hsc_blacklist.length > 0 && (
              <div className="glass-card rounded-xl p-5 border-l-4 border-l-rose-500 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-bold text-rose-300 flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 text-rose-400" />
                      14 Emiten BEI Daftar Blacklist HSC (High Shareholding Concentration)
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Guardrail Deep Research: Hindari alokasi pasif / kejar momentum pada 14 emiten ini karena risiko eksklusi atau pembekuan bobot FTSE Russell &amp; S&amp;P DJI.
                    </p>
                  </div>
                  <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-rose-500/20 text-rose-300 border border-rose-500/40">
                    AVOID / HIGH CONCENTRATION
                  </span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
                  {snapshot.indonesia_deep_dive.hsc_blacklist.map((b) => (
                    <div key={b.ticker} className="p-2.5 rounded-lg bg-rose-950/20 border border-rose-500/30">
                      <div className="flex items-center justify-between font-mono">
                        <span className="font-bold text-rose-200">{b.ticker}</span>
                        <span className="text-[10px] text-slate-400">{b.sector}</span>
                      </div>
                      <p className="text-[11px] text-slate-300 mt-1">{b.risk}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        )}

        {/* ==================== TAB 5: ALERT ENGINE & MONITORING CHECKLIST (PRD §7.6) ==================== */}
        {activeTab === "alerts" && (
          <section className="space-y-6">
            {/* Active Proximity Alert Triggers */}
            <div className="glass-card rounded-xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white flex items-center gap-2">
                    <Bell className="w-4 h-4 text-emerald-400" />
                    Alert Engine — Kedekatan Level Entry &amp; Invalidation
                  </h2>
                  <p className="text-xs text-slate-400">
                    Deteksi otomatis instrumen dalam radius ≤2,5% dari Pullback Entry, Breakout Entry, atau Stop Loss.
                  </p>
                </div>
                <button
                  onClick={requestPushNotif}
                  className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 font-mono"
                >
                  Web Push Alert: {notifStatus}
                </button>
              </div>

              {snapshot?.alert_triggers && snapshot.alert_triggers.length > 0 ? (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  {snapshot.alert_triggers.map((al) => (
                    <div
                      key={`${al.ticker}-${al.trigger_type}`}
                      className={`p-3.5 rounded-xl border ${
                        al.severity === "RISK"
                          ? "bg-rose-950/30 border-rose-500/40"
                          : al.severity === "OPPORTUNITY"
                          ? "bg-emerald-950/30 border-emerald-500/40"
                          : "bg-cyan-950/30 border-cyan-500/40"
                      }`}
                    >
                      <div className="flex justify-between items-center font-mono text-[10px] mb-1">
                        <span className="font-bold text-white">{al.ticker} &bull; {al.trigger_type}</span>
                        <span className="text-amber-300">{al.verdict}</span>
                      </div>
                      <p className="text-slate-200">{al.message}</p>
                      <p className="text-[11px] font-mono text-slate-400 mt-1">
                        Harga: {al.current_price} | Level Trigger: {al.trigger_level}
                      </p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-slate-400">
                  Belum ada instrumen yang berada dalam radius 2,5% dari level Pullback/Breakout/Stop pada snapshot saat ini.
                </p>
              )}
            </div>

            {/* Monitoring Checklist (Harian / Mingguan / Bulanan — Persistent localStorage) */}
            <div className="glass-card rounded-xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white flex items-center gap-2">
                    <CheckSquare className="w-4 h-4 text-cyan-400" />
                    Monitoring Checklist Disiplin Riset (Harian / Mingguan / Bulanan)
                  </h2>
                  <p className="text-xs text-slate-400">Tersimpan otomatis di browser kamu.</p>
                </div>
                <div className="flex items-center gap-3 font-mono text-xs">
                  <span className="text-emerald-400 font-bold">
                    {doneChecklistCount} / {totalChecklistCount} Dicek
                  </span>
                  <button
                    onClick={resetChecklist}
                    className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
                  >
                    Reset
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
                {(
                  [
                    { title: "Harian", color: "text-cyan-300", items: CHECKLIST_ITEMS.daily },
                    { title: "Mingguan", color: "text-amber-300", items: CHECKLIST_ITEMS.weekly },
                    { title: "Bulanan", color: "text-emerald-400", items: CHECKLIST_ITEMS.monthly },
                  ] as const
                ).map((group) => (
                  <div key={group.title} className="space-y-2">
                    <h3 className={`font-mono font-bold uppercase ${group.color}`}>{group.title}</h3>
                    {group.items.map((item) => (
                      <label
                        key={item.id}
                        className="flex items-start gap-2.5 p-2.5 rounded-lg bg-slate-900/80 border border-slate-800 cursor-pointer hover:border-slate-700"
                      >
                        <input
                          type="checkbox"
                          checked={!!checkedMap[item.id]}
                          onChange={() => toggleChecklist(item.id)}
                          className="mt-0.5 accent-emerald-500"
                        />
                        <span className={checkedMap[item.id] ? "line-through text-slate-500" : "text-slate-200"}>
                          {item.text}
                        </span>
                      </label>
                    ))}
                  </div>
                ))}
              </div>
            </div>

            {/* Snapshot History Audit Log */}
            {history.length > 0 && (
              <div className="glass-card rounded-xl p-5">
                <h3 className="text-sm font-bold text-white mb-3">Riwayat Snapshot Backend (/api/v1/history)</h3>
                <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                  {history.map((h) => (
                    <span
                      key={h.id}
                      className="px-2.5 py-1 rounded-lg bg-slate-900 border border-slate-800 text-slate-300"
                    >
                      #{h.id} &bull; {h.generated_at_utc} &bull; {h.base_currency} &bull; {h.mode}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </section>
        )}

        {/* ==================== TAB 6: AI STUDIO (EXECUTIVE BRIEF & NEWS EXTRACTOR) ==================== */}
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

      {/* INSTRUMENT DETAIL MODAL (3 Skenario R:R + Transparansi Rumus + Simulasi FX Carry) */}
      {selectedInst && (
        <div
          onClick={() => setSelectedInst(null)}
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="glass-card rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-5 border border-slate-700 space-y-4 text-xs"
          >
            <div className="flex justify-between items-start border-b border-slate-800 pb-3">
              <div>
                <h3 className="text-base font-bold text-white font-mono">
                  {selectedInst.ticker} — {selectedInst.name}
                </h3>
                <p className="text-slate-400 mt-0.5">
                  {selectedInst.bucket} &bull; {selectedInst.fx_exposure_note}
                </p>
              </div>
              <button onClick={() => setSelectedInst(null)} className="text-slate-400 hover:text-white font-bold px-2">
                ✕
              </button>
            </div>

            <div className="grid grid-cols-3 gap-2 font-mono">
              <div className="p-2.5 rounded-lg bg-slate-900/80 border border-slate-800">
                <span className="text-slate-400 block text-[10px]">Pullback Entry</span>
                <span className="text-emerald-400 font-bold">{selectedInst.execution_levels.pullback_entry ?? "N/A"}</span>
                <span className="block text-[10px] text-slate-400">R:R = {selectedInst.execution_levels.rr_pullback ?? "-"}</span>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-900/80 border border-slate-800">
                <span className="text-slate-400 block text-[10px]">Breakout Entry</span>
                <span className="text-cyan-300 font-bold">{selectedInst.execution_levels.breakout_entry ?? "N/A"}</span>
                <span className="block text-[10px] text-slate-400">R:R = {selectedInst.execution_levels.rr_breakout ?? "-"}</span>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-900/80 border border-slate-800">
                <span className="text-slate-400 block text-[10px]">Stop Loss / T2</span>
                <span className="text-rose-400 font-bold">{selectedInst.execution_levels.stop_loss ?? "N/A"}</span>
                <span className="block text-[10px] text-emerald-300">T2: {selectedInst.execution_levels.target_2 ?? "-"}</span>
              </div>
            </div>

            <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800 space-y-1 font-mono">
              <p className="text-slate-300">
                EMA20: {selectedInst.price_action.ema20} | SMA50: {selectedInst.price_action.sma50} | SMA200: {selectedInst.price_action.sma200}
              </p>
              <p className="text-slate-300">
                ATR(14): {selectedInst.price_action.atr14} | Realized Vol 60D: {selectedInst.price_action.realized_vol_60d_pct}%
              </p>
              <p className="text-cyan-300">
                RS 20D/60D/120D: {selectedInst.price_action.relative_strength?.rs_20d ?? "-"}% /{" "}
                {selectedInst.price_action.relative_strength?.rs_60d ?? "-"}% /{" "}
                {selectedInst.price_action.relative_strength?.rs_120d ?? "-"}%
              </p>
            </div>

            {/* Transparansi Rumus Deterministik (PRD §7.4) */}
            {selectedInst.formula_breakdown && (
              <div className="p-3 rounded-lg bg-slate-950/80 border border-cyan-500/30 space-y-1 font-mono text-[11px]">
                <span className="text-cyan-300 font-bold block">Transparansi Rumus Scoring (PRD v1.1 §6B):</span>
                {selectedInst.formula_breakdown.opportunity && (
                  <p className="text-emerald-300">Opp: {selectedInst.formula_breakdown.opportunity}</p>
                )}
                {selectedInst.formula_breakdown.momentum && (
                  <p className="text-cyan-200">Mom: {selectedInst.formula_breakdown.momentum}</p>
                )}
                {selectedInst.formula_breakdown.risk && (
                  <p className="text-rose-300">Risk: {selectedInst.formula_breakdown.risk}</p>
                )}
              </div>
            )}

            {/* FX Carry Impact Simulation (PRD §4B) */}
            {selectedInst.fx_carry_simulation && (
              <div className="p-3 rounded-lg bg-amber-950/20 border border-amber-500/30 space-y-2">
                <span className="text-amber-300 font-bold block">
                  Simulasi Risiko Kurs {selectedInst.fx_carry_simulation.pair} (Asumsi Carry/Upside {selectedInst.fx_carry_simulation.assumed_asset_carry_pct}%):
                </span>
                <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
                  {selectedInst.fx_carry_simulation.scenarios.map((sc) => (
                    <div key={sc.label} className="p-2 rounded bg-slate-900/90 border border-slate-800">
                      <span className="text-slate-400 block text-[10px]">{sc.label}</span>
                      <span className={`font-bold ${sc.net_return_in_base_pct >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                        {sc.net_return_in_base_pct >= 0 ? "+" : ""}
                        {sc.net_return_in_base_pct}%
                      </span>
                      {sc.projected_rate && (
                        <span className="block text-[9px] text-slate-500">Rp{sc.projected_rate.toLocaleString()}</span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
              <span className="text-slate-400 font-bold block mb-1">Detail Arus Dana &amp; Positioning:</span>
              <p className="text-slate-200">{selectedInst.flow_and_positioning.detail}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
