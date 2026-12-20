"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  FileText,
  Globe,
  KeyRound,
  Newspaper,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import {
  addCustomBeiTicker,
  approveRecommendedQuarantine,
  clearAllQuarantine,
  dismissBeiSuggestion,
  fetchAutoPipelineStatus,
  fetchNewsFeed,
  removeCustomBeiTicker,
  resolveQuarantineItem,
  runAIBrief,
  runAIExtract,
  runQuarantineCrossCheck,
  triggerAutoPipeline,
} from "@/lib/api";
import {
  formatFlowStatusLabel,
  formatSourceTierLabel,
  formatUsdBillions,
  formatVerdictLabel,
  formatWibTime,
} from "@/lib/format";
import type {
  AIBriefResponse,
  AIExtractResponse,
  AIProvider,
  AutoPipelineStatus,
  BaseCurrency,
  ExtractedFlowOverride,
  ExtractedFundFlow,
  NewsFeedItem,
  SuggestedBeiTicker,
  ValidatedAutoRecord,
} from "@/types/radar";

interface AIStudioTabProps {
  baseCurrency: BaseCurrency;
  isSignedIn: boolean;
  onEnsureAuth: () => Promise<{ uid: string; idToken: string } | null>;
  onApproveFlowOverride: (item: ExtractedFlowOverride) => Promise<void>;
  onApproveFundFlow: (item: ExtractedFundFlow) => Promise<void>;
  onRefreshSnapshot?: () => Promise<void>;
}

const PROVIDER_MODELS: Record<AIProvider, { label: string; value: string }[]> = {
  deepseek: [
    { label: "DeepSeek Flash · Cepat & Hemat", value: "deepseek-flash" },
    { label: "DeepSeek V4 Pro · Analisis Mendalam", value: "deepseek-v4-pro" },
  ],
  openrouter: [
    { label: "Llama 3.3 70B · Gratis", value: "meta-llama/llama-3.3-70b-instruct:free" },
    { label: "Qwen3 32B · Gratis", value: "qwen/qwen3-32b:free" },
    { label: "DeepSeek Chat V3 · OpenRouter", value: "deepseek/deepseek-chat-v3-0324" },
    { label: "Gemma 3 27B · Gratis", value: "google/gemma-3-27b-it:free" },
  ],
};

const NEWS_TOPICS: { id: "all" | "global" | "indonesia" | "commodities" | "crypto"; label: string }[] = [
  { id: "all", label: "Semua" },
  { id: "global", label: "Global" },
  { id: "indonesia", label: "Indonesia" },
  { id: "commodities", label: "Komoditas" },
  { id: "crypto", label: "Kripto" },
];

const SESSION_KEY_PREFIX = "gm_radar_byok_";

function verdictPillStyle(verdict: string) {
  const v = (verdict || "").toUpperCase();
  if (v.startsWith("BUY")) return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  if (v.startsWith("WATCH")) return "bg-sky-500/15 text-sky-300 border-sky-500/30";
  return "bg-rose-500/15 text-rose-300 border-rose-500/30";
}

function decisionPillStyle(st?: string) {
  if (st === "PASS") return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  if (st === "REJECT") return "bg-rose-500/15 text-rose-300 border-rose-500/30";
  return "bg-amber-500/15 text-amber-300 border-amber-500/30";
}

export function AIStudioTab({
  baseCurrency,
  isSignedIn,
  onEnsureAuth,
  onApproveFlowOverride,
  onApproveFundFlow,
  onRefreshSnapshot,
}: AIStudioTabProps) {
  const [provider, setProvider] = useState<AIProvider>("deepseek");
  const [apiKey, setApiKey] = useState<string>("");
  const [model, setModel] = useState<string>(PROVIDER_MODELS.deepseek[0].value);

  // Auto-Pipeline & Quarantine state
  const [autoStatus, setAutoStatus] = useState<AutoPipelineStatus | null>(null);
  const [autoRunning, setAutoRunning] = useState(false);
  const [autoMsg, setAutoMsg] = useState<string | null>(null);
  const [auditTab, setAuditTab] = useState<"passed" | "rejected">("passed");
  const [resolvingId, setResolvingId] = useState<string | null>(null);

  // RSS News Feed state
  const [newsTopic, setNewsTopic] = useState<"all" | "global" | "indonesia" | "commodities" | "crypto">("all");
  const [newsItems, setNewsItems] = useState<NewsFeedItem[]>([]);
  const [newsLoading, setNewsLoading] = useState(false);

  // Executive Brief state
  const [focusNote, setFocusNote] = useState("");
  const [briefResult, setBriefResult] = useState<AIBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);

  // Manual News Extractor state
  const [query, setQuery] = useState('("BBCA" OR "BMRI" OR "BBRI" OR "ADRO" OR "INCO") ("net buy" OR "net sell" OR "asing")');
  const [urlInput, setUrlInput] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [enableWebSearch, setEnableWebSearch] = useState(true);
  const [targetType, setTargetType] = useState<"both" | "flow_override" | "fund_flow">("both");
  const [extractResult, setExtractResult] = useState<AIExtractResponse | null>(null);
  const [extractLoading, setExtractLoading] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [savedKeys, setSavedKeys] = useState<Record<string, boolean>>({});
  const [approveMsg, setApproveMsg] = useState<string | null>(null);

  // BEI Custom Watchlist & AI Discovery state
  const [manualBeiTicker, setManualBeiTicker] = useState("");
  const [beiBusy, setBeiBusy] = useState<string | null>(null);
  const [beiMsg, setBeiMsg] = useState<string | null>(null);

  const loadAutoState = async () => {
    try {
      const st = await fetchAutoPipelineStatus();
      setAutoStatus(st);
      if (st.latest_brief) {
        setBriefResult((prev) => prev || st.latest_brief);
      }
    } catch {
      // ignore initial offline error
    }
  };

  useEffect(() => {
    loadAutoState();
  }, []);

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(`${SESSION_KEY_PREFIX}${provider}`) || "";
      setApiKey(saved);
    } catch {
      // ignore
    }
    setModel(PROVIDER_MODELS[provider][0].value);
  }, [provider]);

  const handleApiKeyChange = (val: string) => {
    setApiKey(val);
    try {
      sessionStorage.setItem(`${SESSION_KEY_PREFIX}${provider}`, val);
    } catch {
      // ignore
    }
  };

  const loadNews = async (topic = newsTopic) => {
    setNewsLoading(true);
    try {
      const res = await fetchNewsFeed(topic);
      setNewsItems(res.items || []);
    } catch {
      setNewsItems([]);
    } finally {
      setNewsLoading(false);
    }
  };

  useEffect(() => {
    loadNews(newsTopic);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newsTopic]);

  const handleAddBeiTicker = async (cand: {
    ticker: string;
    name?: string;
    reason?: string;
    source_url?: string | null;
  }) => {
    const cleanTk = cand.ticker.trim().toUpperCase();
    if (!cleanTk) return;
    setBeiBusy(cleanTk);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk menambahkan saham BEI ke Radar.");
        return;
      }
      await addCustomBeiTicker(
        {
          ticker: cleanTk,
          name: cand.name,
          reason: cand.reason,
          source_url: cand.source_url,
        },
        authCtx.idToken
      );
      setManualBeiTicker("");
      await loadAutoState();
      if (onRefreshSnapshot) await onRefreshSnapshot();
      setBeiMsg(`${cleanTk} berhasil ditambahkan ke Radar & langsung dihitung di analisis.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal menambahkan ${cleanTk}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleRemoveBeiTicker = async (ticker: string) => {
    setBeiBusy(`del:${ticker}`);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk menghapus saham watchlist.");
        return;
      }
      await removeCustomBeiTicker(ticker, authCtx.idToken);
      await loadAutoState();
      if (onRefreshSnapshot) await onRefreshSnapshot();
      setBeiMsg(`${ticker} telah dihapus dari Watchlist BEI.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal menghapus ${ticker}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleDismissBeiSuggestion = async (ticker: string) => {
    setBeiBusy(`dis:${ticker}`);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk mengabaikan saran saham.");
        return;
      }
      await dismissBeiSuggestion(ticker, authCtx.idToken);
      await loadAutoState();
      setBeiMsg(`Saran ${ticker} diabaikan.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal mengabaikan ${ticker}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleTriggerAutoPipeline = async (mode: "daily" | "weekly" | "full") => {
    setAutoMsg(null);
    if (!apiKey.trim()) {
      setAutoMsg("Buka Pengaturan Koneksi AI di bawah dan isi API Key untuk menjalankan pembaruan manual.");
      return;
    }
    setAutoRunning(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk menjalankan pembaruan otomatis.");
        return;
      }
      const res = await triggerAutoPipeline(
        {
          provider,
          model,
          base_currency: baseCurrency,
          mode,
          enable_web_search: enableWebSearch,
        },
        apiKey,
        authCtx.idToken
      );
      setAutoMsg(
        `Pembaruan selesai: ${res.auto_applied_count} data terverifikasi otomatis, ${res.quarantine_count} perlu tinjauan, ${res.rejected_count} ditolak.`
      );
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      if (fresh.latest_brief) setBriefResult(fresh.latest_brief);
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Pembaruan gagal dijalankan");
    } finally {
      setAutoRunning(false);
    }
  };

  const handleResolveQuarantine = async (rec: ValidatedAutoRecord, action: "approve" | "dismiss") => {
    setResolvingId(rec.id);
    setAutoMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk memproses antrean tinjauan.");
        return;
      }
      if (action === "approve") {
        if (rec.kind === "flow_override") {
          await onApproveFlowOverride(rec.data as unknown as ExtractedFlowOverride).catch(() => null);
        } else if (rec.kind === "fund_flow") {
          await onApproveFundFlow(rec.data as unknown as ExtractedFundFlow).catch(() => null);
        }
      }
      await resolveQuarantineItem(rec.id, action, authCtx.idToken);
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      setAutoMsg(
        action === "approve"
          ? "Data disetujui dan langsung diterapkan ke Radar."
          : "Item diabaikan dan dipindahkan ke riwayat."
      );
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal memproses item");
    } finally {
      setResolvingId(null);
    }
  };

  const handleGenerateBrief = async () => {
    setBriefError(null);
    if (!apiKey.trim()) {
      setBriefError("Buka Pengaturan Koneksi AI di bawah dan isi API Key untuk menyusun ulang ringkasan.");
      return;
    }
    setBriefLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBriefError("Masuk dengan akun Google untuk memperbarui ringkasan.");
        return;
      }
      const res = await runAIBrief(
        {
          provider,
          model,
          base_currency: baseCurrency,
          focus_note: focusNote.trim() || undefined,
        },
        apiKey,
        authCtx.idToken
      );
      setBriefResult(res);
    } catch (err) {
      setBriefError(err instanceof Error ? err.message : "Gagal menyusun ringkasan");
    } finally {
      setBriefLoading(false);
    }
  };

  const handleRunExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    setExtractError(null);
    setApproveMsg(null);
    if (!apiKey.trim()) {
      setExtractError("Isi API Key di Pengaturan Koneksi AI terlebih dahulu.");
      return;
    }
    setExtractLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setExtractError("Masuk dengan akun Google untuk menjalankan ekstraksi berita.");
        return;
      }
      const urls = urlInput
        .split(/\r?\n|,/)
        .map((u) => u.trim())
        .filter((u) => u.startsWith("http://") || u.startsWith("https://"))
        .slice(0, 3);

      const res = await runAIExtract(
        {
          provider,
          model,
          target_type: targetType,
          text: pasteText.trim() || undefined,
          query: query.trim() || undefined,
          urls: urls.length > 0 ? urls : undefined,
          enable_web_search: enableWebSearch,
        },
        apiKey,
        authCtx.idToken
      );
      setExtractResult(res);
      setSavedKeys({});
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Ekstraksi berita gagal berjalan");
    } finally {
      setExtractLoading(false);
    }
  };

  const handleApproveOverrideClick = async (ov: ExtractedFlowOverride, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFlowOverride(ov);
      setSavedKeys((prev) => ({ ...prev, [`ov-${idx}`]: true }));
      setApproveMsg(`Arus dana ${ov.ticker} berhasil disimpan ke Radar.`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan data");
    }
  };

  const handleApproveFundClick = async (ff: ExtractedFundFlow, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFundFlow(ff);
      setSavedKeys((prev) => ({ ...prev, [`ff-${idx}`]: true }));
      setApproveMsg(`Arus dana ${ff.provider} (${ff.asset_class}) berhasil disimpan.`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan data");
    }
  };

  const quarantineList = autoStatus?.quarantine_queue || [];
  const passedList = autoStatus?.auto_applied_log || [];
  const rejectedList = autoStatus?.rejected_log || [];
  const criticPassCount = quarantineList.filter(
    (r) => String(r.validation.critic_decision || "").toUpperCase() === "PASS"
  ).length;

  const renderRecordTitle = (rec: ValidatedAutoRecord) => {
    const d = rec.data as Record<string, unknown>;
    if (rec.kind === "flow_override") {
      return `${String(d.ticker || "").replace(".JK", "")} · Skor ${String(d.flow_score ?? "-")} (${formatFlowStatusLabel(String(d.flow_20d_status || ""))})`;
    }
    return `${String(d.provider || "")} — ${String(d.asset_class || "")} (${formatUsdBillions(Number(d.net_flow_usd_b ?? 0))})`;
  };

  return (
    <section className="space-y-6">
      {/* 1. HERO: RINGKASAN EKSEKUTIF HARIAN (INVESTOR-FIRST) */}
      <div className="surface-card rounded-2xl p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-lg font-bold text-white tracking-tight flex items-center gap-2">
                <FileText className="w-5 h-5 text-emerald-400" />
                Ringkasan Eksekutif Harian
              </h2>
              {briefResult && (
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-sky-500/15 text-sky-300 border border-sky-500/30">
                  {briefResult.regime_label}
                </span>
              )}
            </div>
            <p className="text-sm text-slate-400">
              Intisari kondisi makro, risiko utama, dan peluang alokasi berbasis mata uang {baseCurrency}.
              {briefResult?.snapshot_generated_at && (
                <span className="text-slate-300"> · Diperbarui {formatWibTime(briefResult.snapshot_generated_at)}</span>
              )}
            </p>
          </div>

          <button
            type="button"
            onClick={handleGenerateBrief}
            disabled={briefLoading}
            className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${briefLoading ? "animate-spin" : ""}`} />
            {briefLoading ? "Menyusun..." : "Perbarui Ringkasan"}
          </button>
        </div>

        {briefError && (
          <div className="p-3.5 rounded-xl bg-rose-950/40 border border-rose-500/30 text-rose-200 text-xs">
            {briefError}
          </div>
        )}

        {briefResult ? (
          <div className="space-y-5">
            <p className="text-base sm:text-lg font-semibold text-slate-100 leading-relaxed border-t border-slate-800/80 pt-4">
              {briefResult.headline}
            </p>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800/80 space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-sky-300">
                  Denyut Makro &amp; Likuiditas
                </h3>
                <ul className="space-y-2 text-sm text-slate-200 leading-relaxed list-disc pl-4 marker:text-sky-400">
                  {briefResult.macro_pulse.map((pt, i) => (
                    <li key={i}>{pt}</li>
                  ))}
                </ul>
              </div>

              <div className="p-4 rounded-xl bg-rose-950/20 border border-rose-500/20 space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5" /> Risiko &amp; Peringatan Utama
                </h3>
                <ul className="space-y-2 text-sm text-rose-100/90 leading-relaxed list-disc pl-4 marker:text-rose-400">
                  {briefResult.risks_and_red_flags.map((rf, i) => (
                    <li key={i}>{rf}</li>
                  ))}
                </ul>
              </div>
            </div>

            {briefResult.top_actionable_setups.length > 0 && (
              <div className="space-y-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                  Peluang Alokasi Teratas
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {briefResult.top_actionable_setups.map((s, i) => (
                    <div key={i} className="p-4 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-bold text-sm text-white">{s.ticker.replace(".JK", "")}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${verdictPillStyle(s.verdict)}`}>
                          {formatVerdictLabel(s.verdict)}
                        </span>
                      </div>
                      <p className="text-xs text-slate-300 leading-relaxed">{s.rationale}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {briefResult.daily_action_checklist.length > 0 && (
              <div className="p-4 rounded-xl bg-slate-900/60 border border-slate-800/80 space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                  Langkah Praktis Hari Ini
                </h3>
                <ol className="space-y-1.5 text-sm text-slate-200 leading-relaxed list-decimal pl-4 marker:text-amber-400">
                  {briefResult.daily_action_checklist.map((ac, i) => (
                    <li key={i}>{ac}</li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        ) : (
          <p className="text-sm text-slate-400 pt-2">
            Belum ada ringkasan harian tersimpan. Klik <strong>Perbarui Ringkasan</strong> untuk menyusun catatan pasar terbaru.
          </p>
        )}

        <div className="pt-2 border-t border-slate-800/70">
          <input
            value={focusNote}
            onChange={(e) => setFocusNote(e.target.value)}
            placeholder="Opsional: tulis pertanyaan khusus sebelum klik Perbarui Ringkasan (mis. perbandingan FR0103 vs SGOV)..."
            className="w-full px-3.5 py-2.5 rounded-xl bg-slate-900/80 border border-slate-800 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500/50"
          />
        </div>
      </div>

      {/* 2. ANTREAN TINJAUAN & PEMBARUAN DATA OTOMATIS */}
      <div className="surface-card rounded-2xl p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              Pembaruan &amp; Verifikasi Berita Pasar
            </h2>
            <p className="text-xs text-slate-400 mt-0.5 flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-slate-400" />
                Terakhir diperbarui: <strong className="text-slate-200">{formatWibTime(autoStatus?.last_run?.ran_at_utc)}</strong>
              </span>
              <span>·</span>
              <span>Jadwal rutin Senin–Jumat 17:30 WIB &amp; Sabtu 08:00 WIB</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => loadAutoState()}
              className="px-3 py-1.5 rounded-lg bg-slate-800/90 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center gap-1.5 transition"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Muat Ulang
            </button>
            <button
              type="button"
              disabled={autoRunning}
              onClick={() => handleTriggerAutoPipeline("full")}
              className="px-3.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              {autoRunning ? "Memperbarui..." : "Perbarui Sekarang"}
            </button>
          </div>
        </div>

        {/* Clean 3-metric summary strip */}
        <div className="grid grid-cols-3 gap-3">
          <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800/80">
            <span className="text-xs text-slate-400 block">Terverifikasi Otomatis</span>
            <span className="text-xl font-bold font-mono tabular-nums text-emerald-400 mt-0.5 block">
              {passedList.length}
            </span>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800/80">
            <span className="text-xs text-slate-400 block">Menunggu Tinjauan</span>
            <span className={`text-xl font-bold font-mono tabular-nums mt-0.5 block ${quarantineList.length > 0 ? "text-amber-300" : "text-slate-300"}`}>
              {quarantineList.length}
            </span>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800/80">
            <span className="text-xs text-slate-400 block">Disaring / Ditolak</span>
            <span className="text-xl font-bold font-mono tabular-nums text-slate-300 mt-0.5 block">
              {rejectedList.length}
            </span>
          </div>
        </div>

        {autoMsg && (
          <div className="p-3 rounded-xl bg-sky-950/35 border border-sky-500/30 text-xs text-sky-200">
            {autoMsg}
          </div>
        )}

        {/* Active Quarantine Review Queue (only prominent when items need user attention) */}
        {quarantineList.length > 0 ? (
          <div className="space-y-3 pt-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                Perlu Tinjauan Anda ({quarantineList.length})
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={resolvingId !== null}
                  onClick={async () => {
                    if (!apiKey.trim()) {
                      setAutoMsg("Isi API Key di Pengaturan Koneksi AI di bawah untuk menjalankan Verifikasi Ulang AI.");
                      return;
                    }
                    setResolvingId("__crosscheck__");
                    setAutoMsg(null);
                    try {
                      const authCtx = await onEnsureAuth();
                      if (!authCtx) {
                        setAutoMsg("Masuk dengan akun Google untuk menjalankan verifikasi ulang.");
                        return;
                      }
                      const res = await runQuarantineCrossCheck({ provider, model }, apiKey.trim(), authCtx.idToken);
                      const fresh = await fetchAutoPipelineStatus();
                      setAutoStatus(fresh);
                      if (res.promoted > 0 && onRefreshSnapshot) await onRefreshSnapshot();
                      setAutoMsg(
                        `Verifikasi ulang selesai: ${res.promoted} disetujui otomatis, ${res.auto_rejected} ditolak, ${res.quarantine_remaining} tersisa.`
                      );
                    } catch (err) {
                      setAutoMsg(err instanceof Error ? err.message : "Gagal menjalankan verifikasi ulang");
                    } finally {
                      setResolvingId(null);
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-200 border border-sky-500/35 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
                >
                  <ShieldCheck className="w-3.5 h-3.5" />
                  {resolvingId === "__crosscheck__" ? "Memverifikasi..." : "Verifikasi Ulang AI"}
                </button>

                {criticPassCount > 0 && (
                  <button
                    type="button"
                    disabled={resolvingId !== null}
                    onClick={async () => {
                      setResolvingId("__approve_rec__");
                      setAutoMsg(null);
                      try {
                        const authCtx = await onEnsureAuth();
                        if (!authCtx) {
                          setAutoMsg("Masuk dengan akun Google untuk menyetujui data.");
                          return;
                        }
                        const res = await approveRecommendedQuarantine(authCtx.idToken);
                        const fresh = await fetchAutoPipelineStatus();
                        setAutoStatus(fresh);
                        if (res.approved_count > 0 && onRefreshSnapshot) await onRefreshSnapshot();
                        setAutoMsg(`${res.approved_count} data direkomendasikan disetujui & masuk ke Radar.`);
                      } catch (err) {
                        setAutoMsg(err instanceof Error ? err.message : "Gagal menyetujui data");
                      } finally {
                        setResolvingId(null);
                      }
                    }}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {resolvingId === "__approve_rec__" ? "Menyetujui..." : `Setujui Rekomendasi (${criticPassCount})`}
                  </button>
                )}

                <button
                  type="button"
                  disabled={resolvingId !== null}
                  onClick={async () => {
                    setResolvingId("__all__");
                    setAutoMsg(null);
                    try {
                      const authCtx = await onEnsureAuth();
                      if (!authCtx) {
                        setAutoMsg("Masuk dengan akun Google untuk membersihkan antrean.");
                        return;
                      }
                      const res = await clearAllQuarantine(authCtx.idToken);
                      const fresh = await fetchAutoPipelineStatus();
                      setAutoStatus(fresh);
                      setAutoMsg(`${res.cleared_count} item diabaikan sekaligus.`);
                    } catch (err) {
                      setAutoMsg(err instanceof Error ? err.message : "Gagal membersihkan antrean");
                    } finally {
                      setResolvingId(null);
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-950/60 text-rose-300 border border-rose-500/25 text-xs font-medium flex items-center gap-1.5 transition disabled:opacity-50"
                >
                  <XCircle className="w-3.5 h-3.5" />
                  Abaikan Semua
                </button>
              </div>
            </div>

            <div className="space-y-2.5">
              {quarantineList.map((rec) => {
                const d = rec.data as Record<string, unknown>;
                const desc = String(d.note || d.interpretation || "");
                const quote = String(d.evidence_quote || "");
                return (
                  <div
                    key={rec.id}
                    className="p-4 rounded-xl bg-slate-900/75 border border-amber-500/25 flex flex-wrap items-start justify-between gap-4"
                  >
                    <div className="space-y-1.5 flex-1 min-w-[240px]">
                      <div className="flex flex-wrap items-center gap-2 text-[11px]">
                        <span className="px-2 py-0.5 rounded-full bg-slate-800 text-slate-200 font-medium">
                          {formatSourceTierLabel(rec.validation.source_tier)}
                        </span>
                        {rec.validation.critic_decision === "PASS" && (
                          <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-medium">
                            Direkomendasikan AI
                          </span>
                        )}
                      </div>
                      <p className="text-sm font-bold text-white font-mono tabular-nums">{renderRecordTitle(rec)}</p>
                      {desc && <p className="text-xs text-slate-200 leading-relaxed">{desc}</p>}
                      {quote && <p className="text-xs italic text-slate-400">&ldquo;{quote}&rdquo;</p>}
                      {rec.validation.layer_c_reason && (
                        <p className="text-xs text-sky-300">{rec.validation.layer_c_reason}</p>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={resolvingId !== null}
                        onClick={() => handleResolveQuarantine(rec, "approve")}
                        className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" /> Setujui
                      </button>
                      <button
                        type="button"
                        disabled={resolvingId !== null}
                        onClick={() => handleResolveQuarantine(rec, "dismiss")}
                        className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-950/60 text-rose-300 border border-rose-500/25 font-medium text-xs flex items-center gap-1 disabled:opacity-50"
                      >
                        <XCircle className="w-3.5 h-3.5" /> Abaikan
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <div className="p-3.5 rounded-xl bg-emerald-950/20 border border-emerald-500/20 text-xs text-emerald-200 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            Semua berita pasar sudah terverifikasi otomatis — tidak ada antrean yang perlu ditinjau manual.
          </div>
        )}

        {/* Collapsible Verification History (keeps main view clean!) */}
        <details className="disclosure">
          <summary className="text-xs font-semibold text-slate-300 hover:text-white">
            Lihat Riwayat Verifikasi Data ({passedList.length} terverifikasi · {rejectedList.length} ditolak)
          </summary>
          <div className="px-4 pb-4 space-y-3 border-t border-slate-800/70 pt-3">
            <div className="flex gap-2 text-xs">
              <button
                type="button"
                onClick={() => setAuditTab("passed")}
                className={`px-3 py-1.5 rounded-lg font-medium transition ${
                  auditTab === "passed"
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/35"
                    : "bg-slate-900 text-slate-400 border border-slate-800"
                }`}
              >
                Terverifikasi Otomatis ({passedList.length})
              </button>
              <button
                type="button"
                onClick={() => setAuditTab("rejected")}
                className={`px-3 py-1.5 rounded-lg font-medium transition ${
                  auditTab === "rejected"
                    ? "bg-rose-500/15 text-rose-300 border border-rose-500/35"
                    : "bg-slate-900 text-slate-400 border border-slate-800"
                }`}
              >
                Disaring / Ditolak ({rejectedList.length})
              </button>
            </div>

            <div className="space-y-2 max-h-96 overflow-y-auto slim-scroll pr-1">
              {(auditTab === "passed" ? passedList : rejectedList).map((rec) => {
                const d = rec.data as Record<string, unknown>;
                const desc = String(d.note || d.interpretation || "");
                return (
                  <div key={rec.id} className="p-3 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-1 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-white tabular-nums">{renderRecordTitle(rec)}</span>
                      <div className="flex items-center gap-1.5 text-[11px]">
                        <span className="text-slate-400">{formatSourceTierLabel(rec.validation.source_tier)}</span>
                        <span className={`px-2 py-0.5 rounded-full border font-medium ${decisionPillStyle(rec.validation.final_decision)}`}>
                          {rec.validation.final_decision === "PASS" ? "Lolos" : "Ditolak"}
                        </span>
                      </div>
                    </div>
                    {desc && <p className="text-slate-300">{desc}</p>}
                    <p className="text-[11px] text-slate-400">
                      {rec.validation.layer_c_reason || rec.validation.critic_reason}
                      {rec.validation.layer_c_corroborating_url && (
                        <>
                          {" · "}
                          <a
                            href={rec.validation.layer_c_corroborating_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sky-300 hover:underline inline-flex items-center gap-0.5"
                          >
                            Sumber Pembanding <ArrowUpRight className="w-3 h-3" />
                          </a>
                        </>
                      )}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        </details>
      </div>

      {/* 3. SARAN SAHAM BEI BARU & WATCHLIST KUSTOM */}
      <div className="surface-card rounded-2xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-emerald-400" />
              Saran Saham BEI Baru &amp; Watchlist Kustom ({(autoStatus?.custom_universe || []).length}/10)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Saham BEI likuid (≥ Rp 5 Miliar/hari &amp; bebas daftar konsentrasi tinggi) yang terdeteksi dari berita. Hanya masuk Radar jika Anda klik Tambah.
            </p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (manualBeiTicker.trim()) handleAddBeiTicker({ ticker: manualBeiTicker.trim() });
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              value={manualBeiTicker}
              onChange={(e) => setManualBeiTicker(e.target.value.toUpperCase())}
              placeholder="Kode BEI (mis. TLKM)"
              className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono text-xs w-44 focus:outline-none focus:border-emerald-500/50"
            />
            <button
              type="submit"
              disabled={beiBusy !== null || !manualBeiTicker.trim()}
              className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" /> Tambah
            </button>
          </form>
        </div>

        {beiMsg && (
          <div className="px-3.5 py-2.5 rounded-xl bg-emerald-950/30 border border-emerald-500/25 text-xs text-emerald-200">
            {beiMsg}
          </div>
        )}

        {(autoStatus?.custom_universe || []).length > 0 && (
          <div className="flex flex-wrap gap-2">
            {(autoStatus?.custom_universe || []).map((cu) => (
              <div
                key={cu.ticker}
                className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-emerald-500/30 text-xs"
              >
                <span className="font-mono font-bold text-white">{cu.ticker.replace(".JK", "")}</span>
                <span className="text-slate-400 hidden sm:inline">{cu.name}</span>
                <button
                  type="button"
                  disabled={beiBusy !== null}
                  onClick={() => handleRemoveBeiTicker(cu.ticker)}
                  title={`Hapus ${cu.ticker}`}
                  className="text-slate-400 hover:text-rose-300 transition disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}

        {(autoStatus?.suggested_bei_tickers || []).length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {(autoStatus?.suggested_bei_tickers || []).map((sg: SuggestedBeiTicker) => (
              <div
                key={sg.ticker}
                className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-col justify-between gap-3"
              >
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-bold text-white text-sm">
                      <span className="font-mono">{sg.ticker.replace(".JK", "")}</span>{" "}
                      <span className="text-slate-400 font-normal">· {sg.name}</span>
                    </p>
                    {sg.last_price_idr != null && (
                      <span className="font-mono text-xs text-slate-200 tabular-nums">
                        Rp {Math.round(sg.last_price_idr).toLocaleString("id-ID")}
                        {sg.ret_20d_pct != null && (
                          <span className={sg.ret_20d_pct >= 0 ? " text-emerald-400" : " text-rose-400"}>
                            {" "}
                            ({sg.ret_20d_pct >= 0 ? "+" : ""}
                            {sg.ret_20d_pct}%)
                          </span>
                        )}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">{sg.reason}</p>
                  {sg.median_turnover_idr_b != null && (
                    <p className="text-[11px] text-slate-400">
                      Likuiditas harian: Rp {sg.median_turnover_idr_b} Miliar
                      {sg.source_url && (
                        <>
                          {" · "}
                          <a
                            href={sg.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sky-300 hover:underline inline-flex items-center gap-0.5"
                          >
                            Baca Berita <ArrowUpRight className="w-3 h-3" />
                          </a>
                        </>
                      )}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={beiBusy !== null}
                    onClick={() => handleAddBeiTicker(sg)}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    {beiBusy === sg.ticker ? "Menambahkan..." : "Tambah ke Radar"}
                  </button>
                  <button
                    type="button"
                    disabled={beiBusy !== null}
                    onClick={() => handleDismissBeiSuggestion(sg.ticker)}
                    className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium text-xs disabled:opacity-50"
                  >
                    Abaikan
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-xs text-slate-400">
            Belum ada saran saham BEI baru — otomatis muncul jika berita pasar mendeteksi akumulasi kuat pada emiten BEI likuid di luar daftar utama.
          </p>
        )}
      </div>

      {/* 4. ALAT RISET MANUAL & PENGATURAN KONEKSI AI (DISCLOSURE ACCORDIONS — ZERO CLUTTER) */}
      <div className="space-y-3">
        <details className="disclosure" open={!apiKey.trim() && (!!briefError || !!autoMsg)}>
          <summary className="text-sm font-semibold text-slate-200 hover:text-white">
            Pengaturan Koneksi AI (Untuk Pembaruan Manual)
            <span className="ml-auto text-xs font-normal text-slate-400">
              {apiKey.trim() ? `Aktif · ${provider === "deepseek" ? "DeepSeek" : "OpenRouter"}` : "Opsional (Sesi Browser)"}
            </span>
          </summary>
          <div className="px-5 pb-5 pt-3 border-t border-slate-800/70 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-slate-400">
                API Key hanya disimpan sementara di browser Anda untuk menjalankan ringkasan atau pencarian berita secara manual.
              </p>
              <div className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setProvider("deepseek")}
                  className={`px-3 py-1.5 rounded-md font-semibold transition ${
                    provider === "deepseek" ? "bg-emerald-500/20 text-emerald-300" : "text-slate-400 hover:text-white"
                  }`}
                >
                  DeepSeek
                </button>
                <button
                  type="button"
                  onClick={() => setProvider("openrouter")}
                  className={`px-3 py-1.5 rounded-md font-semibold transition ${
                    provider === "openrouter" ? "bg-sky-500/20 text-sky-300" : "text-slate-400 hover:text-white"
                  }`}
                >
                  OpenRouter
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-12 gap-3 text-xs">
              <label className="md:col-span-5 block">
                <span className="text-slate-300 flex items-center gap-1.5 mb-1">
                  <KeyRound className="w-3.5 h-3.5 text-amber-300" />
                  {provider === "deepseek" ? "DeepSeek API Key" : "OpenRouter API Key"}
                </span>
                <input
                  type="password"
                  value={apiKey}
                  onChange={(e) => handleApiKeyChange(e.target.value)}
                  placeholder={provider === "deepseek" ? "sk-..." : "sk-or-v1-..."}
                  className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                />
              </label>
              <label className="md:col-span-4 block">
                <span className="text-slate-300 block mb-1">Pilihan Model</span>
                <select
                  value={PROVIDER_MODELS[provider].some((m) => m.value === model) ? model : "custom"}
                  onChange={(e) => {
                    if (e.target.value !== "custom") setModel(e.target.value);
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                >
                  {PROVIDER_MODELS[provider].map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                  <option value="custom">Model Kustom...</option>
                </select>
              </label>
              <label className="md:col-span-3 block">
                <span className="text-slate-300 block mb-1">Kode Model</span>
                <input
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-sky-300 font-mono"
                />
              </label>
            </div>
            {!isSignedIn && (
              <p className="text-xs text-amber-300">
                Masuk dengan akun Google di pojok kanan atas untuk menjalankan pembaruan manual atau menyimpan perubahan.
              </p>
            )}
          </div>
        </details>

        <details className="disclosure">
          <summary className="text-sm font-semibold text-slate-200 hover:text-white">
            Riset Berita Manual &amp; Feed Pasar Langsung
            <span className="ml-auto text-xs font-normal text-slate-400">
              Ekstrak artikel / pantau berita terbaru
            </span>
          </summary>
          <div className="px-5 pb-5 pt-4 border-t border-slate-800/70 grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Left: Manual Extractor */}
            <div className="lg:col-span-7 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Search className="w-4 h-4 text-sky-400" /> Ekstrak Data dari Berita / Riset
                </h3>
                <div className="flex flex-wrap gap-1.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => {
                      setQuery('("BBCA" OR "BMRI" OR "BBRI" OR "ADRO" OR "INCO") ("net buy" OR "net sell" OR "asing")');
                      setTargetType("flow_override");
                      setEnableWebSearch(true);
                    }}
                    className="px-2.5 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 font-medium"
                  >
                    Preset BEI
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setQuery('("Lipper" OR "EPFR" OR "BofA" OR "ICI") ("fund flows" OR "equity funds" OR "money market")');
                      setTargetType("fund_flow");
                      setEnableWebSearch(true);
                    }}
                    className="px-2.5 py-1 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30 font-medium"
                  >
                    Preset Arus Dana Global
                  </button>
                </div>
              </div>

              <form onSubmit={handleRunExtract} className="space-y-3 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <label className="sm:col-span-2 block">
                    <span className="text-slate-300 block mb-1">Topik Pencarian Berita</span>
                    <input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-300 block mb-1">Fokus Data</span>
                    <select
                      value={targetType}
                      onChange={(e) => setTargetType(e.target.value as "both" | "flow_override" | "fund_flow")}
                      className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                    >
                      <option value="both">Semua (BEI + Global)</option>
                      <option value="flow_override">Arus Saham BEI</option>
                      <option value="fund_flow">Arus Dana Global</option>
                    </select>
                  </label>
                </div>

                <label className="block">
                  <span className="text-slate-300 block mb-1">Tautan Artikel (opsional, maks. 3 URL)</span>
                  <input
                    value={urlInput}
                    onChange={(e) => setUrlInput(e.target.value)}
                    placeholder="https://..."
                    className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                  />
                </label>

                <label className="block">
                  <span className="text-slate-300 block mb-1">Atau Tempel Teks Berita / Riset (opsional)</span>
                  <textarea
                    rows={3}
                    value={pasteText}
                    onChange={(e) => setPasteText(e.target.value)}
                    placeholder="Tempel kutipan berita atau laporan riset di sini..."
                    className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                  />
                </label>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={enableWebSearch}
                      onChange={(e) => setEnableWebSearch(e.target.checked)}
                      className="accent-emerald-500"
                    />
                    <Globe className="w-3.5 h-3.5 text-sky-400" />
                    Cari berita terbaru di web secara otomatis
                  </label>

                  <button
                    type="submit"
                    disabled={extractLoading}
                    className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold transition disabled:opacity-50"
                  >
                    {extractLoading ? "Menganalisis..." : "Ekstrak Data"}
                  </button>
                </div>
              </form>

              {extractError && (
                <div className="p-3 rounded-lg bg-rose-950/40 border border-rose-500/30 text-rose-200 text-xs">
                  {extractError}
                </div>
              )}
              {approveMsg && (
                <div className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/30 text-emerald-200 text-xs">
                  {approveMsg}
                </div>
              )}

              {extractResult && (
                <div className="space-y-3 pt-3 border-t border-slate-800 text-xs">
                  <p className="text-slate-200 leading-relaxed">{extractResult.summary}</p>

                  {extractResult.flow_overrides.map((ov, idx) => (
                    <div key={`${ov.ticker}-${idx}`} className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
                      <div className="space-y-0.5 flex-1 min-w-[200px]">
                        <p className="font-mono font-bold text-white">
                          {ov.ticker.replace(".JK", "")} · Skor {ov.flow_score} ({formatFlowStatusLabel(ov.flow_20d_status)})
                        </p>
                        <p className="text-slate-300">{ov.note}</p>
                      </div>
                      <button
                        type="button"
                        disabled={!!savedKeys[`ov-${idx}`]}
                        onClick={() => handleApproveOverrideClick(ov, idx)}
                        className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
                      >
                        {savedKeys[`ov-${idx}`] ? "Tersimpan" : "Simpan"}
                      </button>
                    </div>
                  ))}

                  {extractResult.fund_flows.map((ff, idx) => (
                    <div key={`${ff.provider}-${idx}`} className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
                      <div className="space-y-0.5 flex-1 min-w-[200px]">
                        <p className="font-semibold text-white">
                          {ff.provider} · {ff.asset_class}{" "}
                          <span className={`font-mono ${ff.net_flow_usd_b >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                            {formatUsdBillions(ff.net_flow_usd_b)}
                          </span>
                        </p>
                        <p className="text-slate-300">{ff.interpretation}</p>
                      </div>
                      <button
                        type="button"
                        disabled={!!savedKeys[`ff-${idx}`]}
                        onClick={() => handleApproveFundClick(ff, idx)}
                        className="px-3 py-1.5 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
                      >
                        {savedKeys[`ff-${idx}`] ? "Tersimpan" : "Simpan"}
                      </button>
                    </div>
                  ))}

                  {(extractResult.suggested_bei_tickers || []).map((sg, idx) => (
                    <div key={`${sg.ticker}-${idx}`} className="p-3 rounded-xl bg-emerald-950/25 border border-emerald-500/30 flex flex-wrap items-center justify-between gap-2">
                      <div className="space-y-0.5 flex-1 min-w-[200px]">
                        <p className="font-semibold text-white">
                          <span className="font-mono">{sg.ticker.replace(".JK", "")}</span> · {sg.name}
                        </p>
                        <p className="text-slate-300">{sg.reason}</p>
                      </div>
                      <button
                        type="button"
                        disabled={beiBusy !== null}
                        onClick={() => handleAddBeiTicker(sg)}
                        className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
                      >
                        <Plus className="w-3.5 h-3.5" /> Tambah ke Radar
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Right: Live News Feed */}
            <div className="lg:col-span-5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Newspaper className="w-4 h-4 text-amber-300" /> Berita Pasar Terbaru
                </h3>
                <button
                  type="button"
                  onClick={() => loadNews(newsTopic)}
                  disabled={newsLoading}
                  className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
                  aria-label="Muat ulang berita"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${newsLoading ? "animate-spin" : ""}`} />
                </button>
              </div>

              <div className="flex flex-wrap gap-1.5 text-xs">
                {NEWS_TOPICS.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setNewsTopic(t.id)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition ${
                      newsTopic === t.id
                        ? "bg-amber-500/15 text-amber-300 border-amber-500/35"
                        : "bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              <div className="space-y-2 max-h-[420px] overflow-y-auto slim-scroll pr-1 text-xs">
                {newsItems.length === 0 && !newsLoading && (
                  <p className="text-slate-400">Belum ada berita untuk kategori ini.</p>
                )}
                {newsItems.map((it, idx) => (
                  <div key={idx} className="p-3 rounded-xl bg-slate-900/75 border border-slate-800/80 space-y-1.5">
                    <div className="flex justify-between items-center text-[11px] text-slate-400">
                      <span className="text-sky-300 font-medium">{it.source}</span>
                      <span>{formatWibTime(it.published)}</span>
                    </div>
                    <p className="font-medium text-slate-100 leading-snug">{it.title}</p>
                    <div className="flex items-center justify-between pt-1">
                      <a
                        href={it.link}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-sky-300"
                      >
                        Buka Artikel <ArrowUpRight className="w-3 h-3" />
                      </a>
                      <button
                        type="button"
                        onClick={() => {
                          setQuery(it.title.slice(0, 120));
                          setUrlInput(it.link);
                          setPasteText(`${it.title}\n${it.snippet}`);
                        }}
                        className="px-2.5 py-1 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 text-[11px] font-medium"
                      >
                        Muat ke Ekstraktor
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </details>
      </div>
    </section>
  );
}
