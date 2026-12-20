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
    { label: "deepseek-flash (V4.1-Flash — Termurah + Native Search/Fetch)", value: "deepseek-flash" },
    { label: "deepseek-v4-pro (Reasoning Mendalam)", value: "deepseek-v4-pro" },
  ],
  openrouter: [
    { label: "meta-llama/llama-3.3-70b-instruct:free ($0 Gratis)", value: "meta-llama/llama-3.3-70b-instruct:free" },
    { label: "qwen/qwen3-32b:free ($0 Gratis)", value: "qwen/qwen3-32b:free" },
    { label: "deepseek/deepseek-chat-v3-0324 (OpenRouter)", value: "deepseek/deepseek-chat-v3-0324" },
    { label: "google/gemma-3-27b-it:free ($0 Gratis)", value: "google/gemma-3-27b-it:free" },
  ],
};

const SESSION_KEY_PREFIX = "gm_radar_byok_";

export function AIStudioTab({
  baseCurrency,
  isSignedIn,
  onEnsureAuth,
  onApproveFlowOverride,
  onApproveFundFlow,
  onRefreshSnapshot,
}: AIStudioTabProps) {
  const [provider, setProvider] = useState<AIProvider>("deepseek");
  const [model, setModel] = useState<string>("deepseek-flash");
  const [apiKey, setApiKey] = useState<string>("");

  // Auto-Pipeline & Multi-Layer Validator State (persisted in Firestore)
  const [autoStatus, setAutoStatus] = useState<AutoPipelineStatus | null>(null);
  const [autoRunning, setAutoRunning] = useState(false);
  const [autoMsg, setAutoMsg] = useState<string | null>(null);
  const [auditTab, setAuditTab] = useState<"quarantine" | "passed" | "rejected">("quarantine");
  const [resolvingId, setResolvingId] = useState<string | null>(null);

  // RSS News Feed state
  const [newsTopic, setNewsTopic] = useState<"all" | "global" | "indonesia" | "commodities" | "crypto">("all");
  const [newsItems, setNewsItems] = useState<NewsFeedItem[]>([]);
  const [newsLoading, setNewsLoading] = useState(false);

  // Executive Brief state (auto-populated from scheduled run if available)
  const [focusNote, setFocusNote] = useState("");
  const [briefResult, setBriefResult] = useState<AIBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);

  // News & Research Extractor state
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
        setBeiMsg("Sign in dengan Google diperlukan untuk menambahkan ticker BEI ke Radar.");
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
      if (onRefreshSnapshot) {
        await onRefreshSnapshot();
      }
      setBeiMsg(`${cleanTk} berhasil ditambahkan ke Radar BEI & langsung dihitung di engine deterministik.`);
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
        setBeiMsg("Sign in dengan Google diperlukan untuk menghapus ticker custom.");
        return;
      }
      await removeCustomBeiTicker(ticker, authCtx.idToken);
      await loadAutoState();
      if (onRefreshSnapshot) {
        await onRefreshSnapshot();
      }
      setBeiMsg(`${ticker} dihapus dari Custom BEI Watchlist.`);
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
        setBeiMsg("Sign in dengan Google diperlukan untuk dismiss saran ticker.");
        return;
      }
      await dismissBeiSuggestion(ticker, authCtx.idToken);
      await loadAutoState();
      setBeiMsg(`Saran ${ticker} di-dismiss.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal dismiss ${ticker}`);
    } finally {
      setBeiBusy(null);
    }
  };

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

  const handleRunFullAutoPipeline = async (mode: "full" | "daily" | "weekly" = "full") => {
    setAutoMsg(null);
    if (!apiKey.trim()) {
      setAutoMsg(`Masukkan API Key ${provider === "deepseek" ? "DeepSeek" : "OpenRouter"} dulu untuk trigger manual.`);
      return;
    }
    setAutoRunning(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Sign in dengan Google diperlukan untuk menjalankan Auto-Pipeline.");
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
        `Auto-Pipeline (${mode}) selesai! PASS Auto-Applied: ${res.auto_applied_count} | Quarantine: ${res.quarantine_count} | Rejected: ${res.rejected_count}.`
      );
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      if (fresh.latest_brief) setBriefResult(fresh.latest_brief);
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Auto-Pipeline gagal dijalankan");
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
        setAutoMsg("Sign in dengan Google diperlukan untuk memproses antrean karantina.");
        return;
      }
      // Jika approve, sinkronkan juga ke koleksi Firestore user agar konsisten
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
          ? `Item karantina (${rec.kind}) disetujui & diterapkan ke radar!`
          : "Item karantina ditolak & dipindahkan ke log rejected."
      );
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal memproses item karantina");
    } finally {
      setResolvingId(null);
    }
  };

  const handleGenerateBrief = async () => {
    setBriefError(null);
    if (!apiKey.trim()) {
      setBriefError(`Masukkan API Key ${provider === "deepseek" ? "DeepSeek" : "OpenRouter"} dulu di panel konfigurasi atas.`);
      return;
    }
    setBriefLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBriefError("Sign in dengan Google diperlukan agar akses relay AI tetap aman.");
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
      setBriefError(err instanceof Error ? err.message : "Gagal membuat Executive Brief");
    } finally {
      setBriefLoading(false);
    }
  };

  const handleRunExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    setExtractError(null);
    setApproveMsg(null);
    if (!apiKey.trim()) {
      setExtractError(`Masukkan API Key ${provider === "deepseek" ? "DeepSeek" : "OpenRouter"} dulu di panel konfigurasi atas.`);
      return;
    }
    setExtractLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setExtractError("Sign in dengan Google diperlukan agar akses relay AI tetap aman.");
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
      setExtractError(err instanceof Error ? err.message : "AI Extractor gagal berjalan");
    } finally {
      setExtractLoading(false);
    }
  };

  const handleApproveOverrideClick = async (ov: ExtractedFlowOverride, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFlowOverride(ov);
      setSavedKeys((prev) => ({ ...prev, [`ov-${idx}`]: true }));
      setApproveMsg(`Override ${ov.ticker} berhasil diverifikasi & disimpan ke Firestore + Radar!`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan override");
    }
  };

  const handleApproveFundClick = async (ff: ExtractedFundFlow, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFundFlow(ff);
      setSavedKeys((prev) => ({ ...prev, [`ff-${idx}`]: true }));
      setApproveMsg(`Fund Flow ${ff.provider} (${ff.asset_class}) berhasil disimpan ke Firestore!`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan fund flow");
    }
  };

  const valBadgeClass = (st?: string) => {
    if (st === "PASS") return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40";
    if (st === "REJECT") return "bg-rose-500/20 text-rose-300 border-rose-500/40";
    return "bg-amber-500/20 text-amber-300 border-amber-500/40";
  };

  const quarantineList = autoStatus?.quarantine_queue || [];
  const passedList = autoStatus?.auto_applied_log || [];
  const rejectedList = autoStatus?.rejected_log || [];

  return (
    <section className="space-y-6">
      {/* AUTO-PIPELINE SCHEDULER & MULTI-LAYER VALIDATOR PANEL */}
      <div className="glass-card rounded-xl p-5 space-y-4 border-l-4 border-l-emerald-400">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              Auto-Pipeline &amp; Multi-Layer Validator (GitHub Actions OIDC — $0 Starter Tier)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Jadwal otomatis Senin–Jumat 17:30 WIB (BEI) &amp; Sabtu 08:00 WIB (EPFR/Lipper/ICI): Extractor → Rule Guard (Tier Sumber + Freshness + Anti-HSC) → AI Critic Auditor → Auto-Apply / Quarantine → Auto Executive Brief.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => loadAutoState()}
              className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-mono flex items-center gap-1"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Sync
            </button>
            <button
              type="button"
              disabled={autoRunning}
              onClick={() => handleRunFullAutoPipeline("full")}
              className="px-3.5 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs flex items-center gap-1.5 disabled:opacity-50"
            >
              <Play className={`w-3.5 h-3.5 ${autoRunning ? "animate-pulse" : ""}`} />
              {autoRunning ? "Menjalankan 3-Layer Pipeline..." : "Jalankan Auto-Pipeline + Validator"}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs font-mono">
          <div className="p-2.5 rounded-lg bg-slate-900/80 border border-slate-800">
            <span className="text-[10px] text-slate-400 flex items-center gap-1">
              <Clock className="w-3 h-3" /> Last Auto Run
            </span>
            <span className="text-white font-bold block mt-0.5">
              {autoStatus?.last_run?.ran_at_utc || "Menunggu cron / run pertama"}
            </span>
            <span className="text-[10px] text-cyan-300">{autoStatus?.storage_backend || "-"}</span>
          </div>
          <div className="p-2.5 rounded-lg bg-emerald-950/20 border border-emerald-500/30">
            <span className="text-[10px] text-emerald-300 block">PASS (Auto-Applied)</span>
            <span className="text-lg font-bold text-emerald-400">{passedList.length}</span>
          </div>
          <div className="p-2.5 rounded-lg bg-amber-950/20 border border-amber-500/30">
            <span className="text-[10px] text-amber-300 block">QUARANTINE (Pending)</span>
            <span className="text-lg font-bold text-amber-300">{quarantineList.length}</span>
          </div>
          <div className="p-2.5 rounded-lg bg-rose-950/20 border border-rose-500/30">
            <span className="text-[10px] text-rose-300 block">REJECTED (Blocked)</span>
            <span className="text-lg font-bold text-rose-400">{rejectedList.length}</span>
          </div>
        </div>

        {autoMsg && (
          <p className="p-2.5 rounded-lg bg-slate-900 border border-cyan-500/40 text-cyan-200 text-xs font-mono">
            {autoMsg}
          </p>
        )}

        {autoStatus?.last_run?.task_summaries && autoStatus.last_run.task_summaries.length > 0 && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
            {autoStatus.last_run.task_summaries.map((ts, i) => (
              <div key={i} className="p-3 rounded-lg bg-slate-900/70 border border-slate-800 space-y-1">
                <div className="flex items-center justify-between font-mono text-[10px]">
                  <span className="font-bold text-cyan-300">{ts.task}</span>
                  <span className="text-slate-400">
                    Sitasi: {ts.citations_count ?? 0} &bull; Ekstrak: {(ts.extracted_overrides ?? 0) + (ts.extracted_fund_flows ?? 0)}
                  </span>
                </div>
                <p className="text-[11px] text-slate-300 leading-relaxed">{ts.summary}</p>
              </div>
            ))}
          </div>
        )}

        {/* Quarantine Queue & Validator Audit Log Tabs */}
        <div className="space-y-3 pt-2 border-t border-slate-800">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
            <div className="flex flex-wrap gap-2">
              {[
                { id: "quarantine", label: `Quarantine Queue (${quarantineList.length})` },
                { id: "passed", label: `Auto-Applied PASS (${passedList.length})` },
                { id: "rejected", label: `Rejected Audit (${rejectedList.length})` },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setAuditTab(t.id as "quarantine" | "passed" | "rejected")}
                  className={`px-3 py-1.5 rounded-lg border ${
                    auditTab === t.id
                      ? "bg-cyan-500/20 text-cyan-300 border-cyan-500/40 font-bold"
                      : "bg-slate-900 text-slate-400 border-slate-800"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {auditTab === "quarantine" && quarantineList.length > 0 && (() => {
              const criticPassCount = quarantineList.filter(
                (r) => String(r.validation.critic_decision || "").toUpperCase() === "PASS"
              ).length;
              return (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={resolvingId !== null}
                    onClick={async () => {
                      if (!apiKey.trim()) {
                        setAutoMsg("Isi API Key (DeepSeek / OpenRouter) di panel Konfigurasi AI Studio di bawah untuk menjalankan Lapisan C Cross-Check.");
                        return;
                      }
                      setResolvingId("__crosscheck__");
                      setAutoMsg(null);
                      try {
                        const authCtx = await onEnsureAuth();
                        if (!authCtx) {
                          setAutoMsg("Sign in dengan Google diperlukan untuk menjalankan Lapisan C Cross-Check.");
                          return;
                        }
                        const res = await runQuarantineCrossCheck(
                          { provider, model },
                          apiKey.trim(),
                          authCtx.idToken
                        );
                        const fresh = await fetchAutoPipelineStatus();
                        setAutoStatus(fresh);
                        if (res.promoted > 0 && onRefreshSnapshot) {
                          await onRefreshSnapshot();
                        }
                        setAutoMsg(
                          `Lapisan C selesai: ${res.promoted} dipromosikan PASS, ${res.auto_rejected} otomatis ditolak, ${res.quarantine_remaining} tersisa di karantina.`
                        );
                      } catch (err) {
                        setAutoMsg(err instanceof Error ? err.message : "Gagal menjalankan Lapisan C Cross-Check");
                      } finally {
                        setResolvingId(null);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-200 border border-indigo-400/40 text-[11px] font-bold flex items-center gap-1 disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" />
                    {resolvingId === "__crosscheck__" ? "Cross-Checking..." : "Auto Cross-Check (Lapisan C)"}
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
                            setAutoMsg("Sign in dengan Google diperlukan untuk menyetujui item rekomendasi.");
                            return;
                          }
                          const res = await approveRecommendedQuarantine(authCtx.idToken);
                          const fresh = await fetchAutoPipelineStatus();
                          setAutoStatus(fresh);
                          if (res.approved_count > 0 && onRefreshSnapshot) {
                            await onRefreshSnapshot();
                          }
                          setAutoMsg(
                            `${res.approved_count} item Critic-PASS disetujui & diterapkan ke radar (${res.quarantine_remaining} tersisa).`
                          );
                        } catch (err) {
                          setAutoMsg(err instanceof Error ? err.message : "Gagal approve rekomendasi");
                        } finally {
                          setResolvingId(null);
                        }
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-200 border border-emerald-500/40 text-[11px] font-bold flex items-center gap-1 disabled:opacity-50"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {resolvingId === "__approve_rec__"
                        ? "Menyetujui..."
                        : `Approve Critic-PASS (${criticPassCount})`}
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
                          setAutoMsg("Sign in dengan Google diperlukan untuk membersihkan karantina.");
                          return;
                        }
                        const res = await clearAllQuarantine(authCtx.idToken);
                        const fresh = await fetchAutoPipelineStatus();
                        setAutoStatus(fresh);
                        setAutoMsg(`${res.cleared_count} item karantina di-dismiss sekaligus.`);
                      } catch (err) {
                        setAutoMsg(err instanceof Error ? err.message : "Gagal dismiss all karantina");
                      } finally {
                        setResolvingId(null);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg bg-rose-950/50 hover:bg-rose-900/60 text-rose-300 border border-rose-500/40 text-[11px] font-bold flex items-center gap-1 disabled:opacity-50"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    {resolvingId === "__all__" ? "Membersihkan..." : `Dismiss All (${quarantineList.length})`}
                  </button>
                </div>
              );
            })()}
          </div>

          {(() => {
            const activeList =
              auditTab === "quarantine" ? quarantineList : auditTab === "passed" ? passedList : rejectedList;
            if (activeList.length === 0) {
              return (
                <p className="text-xs text-slate-400">
                  {auditTab === "quarantine"
                    ? "Antrean karantina bersih — belum ada item yang menunggu persetujuan."
                    : "Belum ada catatan audit pada kategori ini."}
                </p>
              );
            }
            const fmtUsdB = (v: unknown) => {
              const n = Number(v ?? 0);
              return n < 0 ? `-$${Math.abs(n)}B` : `+$${n}B`;
            };
            return (
              <div className="space-y-2.5 text-xs">
                {activeList.map((rec) => {
                  const d = rec.data as Record<string, unknown>;
                  const title =
                    rec.kind === "flow_override"
                      ? `${String(d.ticker || "")} • Score ${String(d.flow_score ?? "-")} (${String(d.flow_20d_status || "-")})`
                      : `${String(d.provider || "")} — ${String(d.asset_class || "")} (${fmtUsdB(d.net_flow_usd_b)})`;
                  const desc = String(d.note || d.interpretation || "");
                  const quote = String(d.evidence_quote || "");
                  return (
                    <div
                      key={rec.id}
                      className="p-3.5 rounded-xl bg-slate-900/90 border border-slate-700 flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1 flex-1 min-w-[240px]">
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
                          <span className={`px-1.5 py-0.5 rounded border font-bold ${valBadgeClass(rec.validation.final_decision)}`}>
                            {rec.validation.final_decision}
                          </span>
                          <span className="px-1.5 py-0.5 rounded bg-slate-800 text-cyan-300">
                            {rec.validation.source_tier}
                          </span>
                          <span className="text-slate-400">
                            Rule: {rec.validation.deterministic_status} | Critic: {rec.validation.critic_decision}
                            {rec.validation.layer_c_decision ? ` | Lapisan C: ${rec.validation.layer_c_decision}` : ""}
                          </span>
                        </div>
                        <p className="font-bold text-white font-mono">{title}</p>
                        {desc && <p className="text-slate-200">{desc}</p>}
                        {quote && <p className="text-[11px] italic text-slate-400">&ldquo;{quote}&rdquo;</p>}
                        <p className="text-[11px] text-amber-300/90">
                          Validator: {rec.validation.critic_reason}
                          {rec.validation.deterministic_reasons?.length > 0
                            ? ` • ${rec.validation.deterministic_reasons.join("; ")}`
                            : ""}
                        </p>
                        {rec.validation.layer_c_reason && (
                          <p className="text-[11px] text-indigo-300 flex flex-wrap items-center gap-1.5">
                            <span>Lapisan C: {rec.validation.layer_c_reason}</span>
                            {rec.validation.layer_c_corroborating_url && (
                              <a
                                href={rec.validation.layer_c_corroborating_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-0.5 underline text-cyan-300 hover:text-cyan-200"
                              >
                                Sumber Pembanding <ArrowUpRight className="w-3 h-3" />
                              </a>
                            )}
                          </p>
                        )}
                      </div>

                      {auditTab === "quarantine" && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={resolvingId !== null}
                            onClick={() => handleResolveQuarantine(rec, "approve")}
                            className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" /> Approve
                          </button>
                          <button
                            type="button"
                            disabled={resolvingId !== null}
                            onClick={() => handleResolveQuarantine(rec, "dismiss")}
                            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-900/60 text-rose-300 border border-rose-500/30 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                          >
                            <XCircle className="w-3.5 h-3.5" /> Dismiss
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            );
          })()}
        </div>

        {/* SARAN TICKER BEI BARU (AI DISCOVERY) & CUSTOM WATCHLIST BEI */}
        <div className="border-t border-slate-800 pt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5" />
                Saran Ticker BEI Baru (AI Discovery) &amp; Custom Watchlist ({(autoStatus?.custom_universe || []).length}/10)
              </h3>
              <p className="text-[11px] text-slate-400">
                Khusus saham BEI (.JK) di luar 24 universe inti. Otomatis lolos filter Anti-HSC Blacklist, riwayat harga ≥60 hari, &amp; likuiditas ≥ Rp 5M/hari — baru masuk Radar jika kamu klik + Tambah.
              </p>
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (manualBeiTicker.trim()) {
                  handleAddBeiTicker({ ticker: manualBeiTicker.trim() });
                }
              }}
              className="flex items-center gap-1.5"
            >
              <input
                type="text"
                value={manualBeiTicker}
                onChange={(e) => setManualBeiTicker(e.target.value.toUpperCase())}
                placeholder="Tambah BEI (mis. TLKM)"
                className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono text-[11px] w-44"
              />
              <button
                type="submit"
                disabled={beiBusy !== null || !manualBeiTicker.trim()}
                className="px-2.5 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" /> Tambah
              </button>
            </form>
          </div>

          {beiMsg && (
            <div className="px-3 py-2 rounded-lg bg-slate-900/90 border border-emerald-500/30 text-[11px] text-emerald-200 font-mono">
              {beiMsg}
            </div>
          )}

          {/* Active Custom BEI Watchlist Chips */}
          {(autoStatus?.custom_universe || []).length > 0 && (
            <div className="flex flex-wrap gap-2">
              {(autoStatus?.custom_universe || []).map((cu) => (
                <div
                  key={cu.ticker}
                  className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-emerald-950/50 border border-emerald-500/35 text-[11px] font-mono text-emerald-200"
                >
                  <span className="font-bold text-white">{cu.ticker}</span>
                  <span className="text-slate-400 hidden sm:inline">{cu.name}</span>
                  <button
                    type="button"
                    disabled={beiBusy !== null}
                    onClick={() => handleRemoveBeiTicker(cu.ticker)}
                    title={`Hapus ${cu.ticker} dari Radar`}
                    className="text-rose-300 hover:text-rose-200 disabled:opacity-50"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Pending AI-Discovered BEI Suggestions */}
          {(autoStatus?.suggested_bei_tickers || []).length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
              {(autoStatus?.suggested_bei_tickers || []).map((sg: SuggestedBeiTicker) => (
                <div
                  key={sg.ticker}
                  className="p-3.5 rounded-xl bg-slate-900/90 border border-emerald-500/30 flex flex-col justify-between gap-2.5"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                      <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-bold">
                        SARAN BEI • {sg.signal_direction}
                      </span>
                      {sg.source_tier && (
                        <span className="px-1.5 py-0.5 rounded bg-slate-800 text-cyan-300">{sg.source_tier}</span>
                      )}
                      {sg.last_price_idr != null && (
                        <span className="text-slate-300">
                          Rp {sg.last_price_idr.toLocaleString("id-ID")}
                          {sg.ret_20d_pct != null ? ` (${sg.ret_20d_pct >= 0 ? "+" : ""}${sg.ret_20d_pct}% 20D)` : ""}
                        </span>
                      )}
                      {sg.median_turnover_idr_b != null && (
                        <span className="text-slate-400">• Likuiditas Rp {sg.median_turnover_idr_b}M/hari</span>
                      )}
                    </div>
                    <p className="font-bold text-white font-mono">
                      {sg.ticker} <span className="text-slate-400 font-normal">• {sg.name}</span>
                    </p>
                    <p className="text-slate-200">{sg.reason}</p>
                    {sg.evidence_quote && (
                      <p className="text-[11px] italic text-slate-400">&ldquo;{sg.evidence_quote}&rdquo;</p>
                    )}
                    {sg.source_url && (
                      <a
                        href={sg.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-0.5 text-[10px] font-mono text-cyan-300 hover:underline"
                      >
                        Sumber Berita <ArrowUpRight className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      disabled={beiBusy !== null}
                      onClick={() => handleAddBeiTicker(sg)}
                      className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      {beiBusy === sg.ticker ? "Menambahkan..." : "Tambah ke Radar"}
                    </button>
                    <button
                      type="button"
                      disabled={beiBusy !== null}
                      onClick={() => handleDismissBeiSuggestion(sg.ticker)}
                      className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-900/60 text-rose-300 border border-rose-500/30 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                    >
                      <XCircle className="w-3.5 h-3.5" /> Dismiss
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-[11px] text-slate-400">
              Belum ada saran ticker BEI baru dari Auto-Pipeline — akan terisi otomatis saat berita mendeteksi arus masuk kuat pada emiten BEI di luar 24 universe utama (atau kamu bisa tambah manual di kanan atas).
            </p>
          )}
        </div>
      </div>

      {/* BYOK PROVIDER SWITCHER BAR */}
      <div className="glass-card rounded-xl p-5 space-y-4 border-l-4 border-l-cyan-400">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-cyan-400" />
              Konfigurasi AI Studio (BYOK Stateless — Untuk Trigger Manual)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Zero Black-Box Math: API key hanya disimpan di sesi browser kamu (atau di GitHub Encrypted Secrets untuk jadwal otomatis).
            </p>
          </div>
          <div className="flex rounded-lg border border-slate-700 bg-slate-900 p-0.5 text-xs font-mono">
            <button
              type="button"
              onClick={() => setProvider("deepseek")}
              className={`px-3 py-1.5 rounded-md font-bold transition ${
                provider === "deepseek" ? "bg-emerald-500/25 text-emerald-300" : "text-slate-400 hover:text-white"
              }`}
            >
              DeepSeek Direct
            </button>
            <button
              type="button"
              onClick={() => setProvider("openrouter")}
              className={`px-3 py-1.5 rounded-md font-bold transition ${
                provider === "openrouter" ? "bg-cyan-500/25 text-cyan-300" : "text-slate-400 hover:text-white"
              }`}
            >
              OpenRouter
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 text-xs">
          <label className="md:col-span-5 block">
            <span className="text-slate-400 flex items-center gap-1">
              <KeyRound className="w-3.5 h-3.5 text-amber-300" />
              {provider === "deepseek" ? "DeepSeek API Key (sk-...)" : "OpenRouter API Key (sk-or-...)"} — Sesi Browser Saja
            </span>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => handleApiKeyChange(e.target.value)}
              placeholder={provider === "deepseek" ? "sk-..." : "sk-or-v1-..."}
              className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
            />
          </label>
          <label className="md:col-span-4 block">
            <span className="text-slate-400">Preset Model</span>
            <select
              value={PROVIDER_MODELS[provider].some((m) => m.value === model) ? model : "custom"}
              onChange={(e) => {
                if (e.target.value !== "custom") setModel(e.target.value);
              }}
              className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
            >
              {PROVIDER_MODELS[provider].map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
              <option value="custom">Custom Model ID...</option>
            </select>
          </label>
          <label className="md:col-span-3 block">
            <span className="text-slate-400">Model ID Aktif</span>
            <input
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-cyan-300 font-mono"
            />
          </label>
        </div>

        {!isSignedIn && (
          <p className="text-[11px] text-amber-300 font-mono">
            Catatan: Sign in dengan Google di pojok kanan atas diperlukan untuk trigger manual atau Approve karantina. (Membaca Auto Brief terbaru tetap bisa langsung!)
          </p>
        )}
      </div>

      {/* PANEL 1: AI EXECUTIVE BRIEF (AUTO-LOADED + MANUAL REFRESH) */}
      <div className="glass-card rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <FileText className="w-4 h-4 text-emerald-400" />
              1. AI Executive Brief (Actionable Morning Note — Basis {baseCurrency})
            </h3>
            <p className="text-xs text-slate-400">
              Otomatis memuat hasil Auto Brief harian dari Firestore, atau klik tombol untuk buat ulang on-demand.
            </p>
          </div>
          <button
            type="button"
            onClick={handleGenerateBrief}
            disabled={briefLoading}
            className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs flex items-center gap-1.5 disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${briefLoading ? "animate-spin" : ""}`} />
            {briefLoading ? "Menyusun Brief..." : "Buat Brief On-Demand"}
          </button>
        </div>

        <input
          value={focusNote}
          onChange={(e) => setFocusNote(e.target.value)}
          placeholder="Opsional: fokus khusus hari ini (mis. 'Fokus peluang komoditas BEI & apakah FR0103 lebih menarik dari SGOV?')"
          className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white text-xs"
        />

        {briefError && (
          <div className="p-3 rounded-lg bg-rose-950/40 border border-rose-500/40 text-rose-200 text-xs font-mono">
            {briefError}
          </div>
        )}

        {briefResult && (
          <div className="space-y-4 pt-2 border-t border-slate-800 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="px-2.5 py-1 rounded font-mono font-bold text-[11px] bg-cyan-500/20 text-cyan-300 border border-cyan-500/40">
                  REGIME: {briefResult.regime_label}
                </span>
                <span className="text-[10px] font-mono text-slate-400">
                  {briefResult.provider} &bull; {briefResult.model} &bull; Snapshot: {briefResult.snapshot_generated_at}
                </span>
              </div>
            </div>
            <p className="text-sm font-bold text-white">{briefResult.headline}</p>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-3.5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-1.5">
                <p className="font-mono font-bold text-cyan-300 uppercase text-[10px]">Macro Plumbing Pulse</p>
                <ul className="list-disc pl-4 space-y-1 text-slate-200">
                  {briefResult.macro_pulse.map((pt, i) => (
                    <li key={i}>{pt}</li>
                  ))}
                </ul>
              </div>

              <div className="p-3.5 rounded-xl bg-rose-950/20 border border-rose-500/30 space-y-1.5">
                <p className="font-mono font-bold text-rose-300 uppercase text-[10px] flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5" /> Risks &amp; Red Flags
                </p>
                <ul className="list-disc pl-4 space-y-1 text-rose-100">
                  {briefResult.risks_and_red_flags.map((rf, i) => (
                    <li key={i}>{rf}</li>
                  ))}
                </ul>
              </div>
            </div>

            {briefResult.top_actionable_setups.length > 0 && (
              <div className="space-y-2">
                <p className="font-mono font-bold text-emerald-400 uppercase text-[10px]">
                  Top Actionable Setups (Mengikuti Gatekeeper Verdict Deterministik)
                </p>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {briefResult.top_actionable_setups.map((s, i) => (
                    <div key={i} className="p-3 rounded-xl bg-emerald-950/20 border border-emerald-500/30">
                      <div className="flex justify-between items-center font-mono">
                        <span className="font-bold text-white">{s.ticker}</span>
                        <span className="text-[10px] text-emerald-300">{s.verdict}</span>
                      </div>
                      <p className="text-slate-300 mt-1">{s.rationale}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {briefResult.daily_action_checklist.length > 0 && (
              <div className="p-3.5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-1.5">
                <p className="font-mono font-bold text-amber-300 uppercase text-[10px]">Action Checklist Hari Ini</p>
                <ul className="list-decimal pl-4 space-y-1 text-slate-200">
                  {briefResult.daily_action_checklist.map((ac, i) => (
                    <li key={i}>{ac}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      {/* PANEL 2: MANUAL AI NEWS & RESEARCH EXTRACTOR + FREE LIVE RSS FEED */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 glass-card rounded-xl p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Search className="w-4 h-4 text-cyan-400" />
                2. AI News &amp; Research Extractor Manual (dengan Rule Validator)
              </h3>
              <p className="text-xs text-slate-400">
                Preset 1-klik atau tempel URL/teks berita untuk ekstraksi angka arus dana ke preview sebelum disimpan.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5 text-[10px] font-mono">
              <button
                type="button"
                onClick={() => {
                  setQuery('("BBCA" OR "BMRI" OR "BBRI" OR "ADRO" OR "INCO") ("net buy" OR "net sell" OR "asing")');
                  setTargetType("flow_override");
                  setEnableWebSearch(true);
                }}
                className="px-2 py-1 rounded bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30"
              >
                Preset: BEI Foreign Flow
              </button>
              <button
                type="button"
                onClick={() => {
                  setQuery('("Lipper" OR "EPFR" OR "BofA" OR "ICI") ("fund flows" OR "equity funds" OR "money market")');
                  setTargetType("fund_flow");
                  setEnableWebSearch(true);
                }}
                className="px-2 py-1 rounded bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30"
              >
                Preset: EPFR/Lipper/ICI
              </button>
            </div>
          </div>

          <form onSubmit={handleRunExtract} className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className="sm:col-span-2 block">
                <span className="text-slate-400">Topik / Query Pencarian Berita Live</span>
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Target Ekstraksi</span>
                <select
                  value={targetType}
                  onChange={(e) => setTargetType(e.target.value as "both" | "flow_override" | "fund_flow")}
                  className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
                >
                  <option value="both">Semua (BEI + Global Flows)</option>
                  <option value="flow_override">Flow Override Ticker</option>
                  <option value="fund_flow">Fund Flow Global (EPFR/ICI)</option>
                </select>
              </label>
            </div>

            <label className="block">
              <span className="text-slate-400">URL Artikel / Riset Publik (opsional, maks 3 URL pisah baris/koma)</span>
              <input
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://..."
                className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
              />
            </label>

            <label className="block">
              <span className="text-slate-400">Atau Paste Teks Berita / Ringkasan Riset / PDF (opsional)</span>
              <textarea
                rows={4}
                value={pasteText}
                onChange={(e) => setPasteText(e.target.value)}
                placeholder="Tempel teks laporan BofA Flow Show, LSEG Lipper, ICI, atau ringkasan foreign flow BEI di sini..."
                className="mt-1 w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={enableWebSearch}
                  onChange={(e) => setEnableWebSearch(e.target.checked)}
                  className="accent-cyan-400"
                />
                <Globe className="w-3.5 h-3.5 text-cyan-400" />
                Aktifkan Web Search &amp; Fetch ({provider === "deepseek" ? "DeepSeek Native / RSS" : "OpenRouter Web Plugin / RSS"})
              </label>

              <button
                type="submit"
                disabled={extractLoading}
                className="px-4 py-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold flex items-center gap-1.5 disabled:opacity-50"
              >
                <Search className={`w-3.5 h-3.5 ${extractLoading ? "animate-spin" : ""}`} />
                {extractLoading ? "Mengekstrak..." : "Ekstrak ke Preview"}
              </button>
            </div>
          </form>

          {extractError && (
            <div className="p-3 rounded-lg bg-rose-950/40 border border-rose-500/40 text-rose-200 text-xs font-mono">
              {extractError}
            </div>
          )}

          {approveMsg && (
            <div className="p-3 rounded-lg bg-emerald-950/40 border border-emerald-500/40 text-emerald-200 text-xs font-mono">
              {approveMsg}
            </div>
          )}

          {extractResult && (
            <div className="space-y-4 pt-3 border-t border-slate-800 text-xs">
              <div className="p-3 rounded-lg bg-slate-900/80 border border-slate-800">
                <p className="text-[10px] font-mono text-cyan-300">
                  {extractResult.provider} &bull; {extractResult.model} &bull; Native Web Search:{" "}
                  {extractResult.used_native_web_search ? "ON" : "RSS/Text Context"}
                </p>
                <p className="text-slate-200 mt-1">{extractResult.summary}</p>
              </div>

              {extractResult.flow_overrides.length > 0 && (
                <div className="space-y-2">
                  <p className="font-mono font-bold text-emerald-400 text-[10px] uppercase">
                    Preview Flow Override ({extractResult.flow_overrides.length})
                  </p>
                  {extractResult.flow_overrides.map((ov, idx) => (
                    <div
                      key={`${ov.ticker}-${idx}`}
                      className="p-3 rounded-xl bg-slate-900/90 border border-slate-700 flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1 flex-1 min-w-[200px]">
                        <div className="flex flex-wrap items-center gap-2 font-mono">
                          <span className="font-bold text-white">{ov.ticker}</span>
                          <span className="px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300 text-[10px]">
                            Score {ov.flow_score} &bull; {ov.flow_20d_status}
                          </span>
                          {ov.validation && (
                            <span className={`px-1.5 py-0.5 rounded border text-[10px] font-bold ${valBadgeClass(ov.validation.status)}`}>
                              {ov.validation.status} ({ov.validation.source_tier})
                            </span>
                          )}
                        </div>
                        <p className="text-slate-200">{ov.note}</p>
                        {ov.evidence_quote && (
                          <p className="text-[11px] italic text-slate-400">&ldquo;{ov.evidence_quote}&rdquo;</p>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={!!savedKeys[`ov-${idx}`]}
                        onClick={() => handleApproveOverrideClick(ov, idx)}
                        className={`px-3 py-1.5 rounded-lg font-bold text-[11px] flex items-center gap-1 ${
                          savedKeys[`ov-${idx}`]
                            ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                            : "bg-emerald-500 hover:bg-emerald-400 text-slate-950"
                        }`}
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {savedKeys[`ov-${idx}`] ? "Tersimpan" : "Approve & Simpan"}
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {extractResult.fund_flows.length > 0 && (
                <div className="space-y-2">
                  <p className="font-mono font-bold text-cyan-300 text-[10px] uppercase">
                    Preview Global Fund Flows ({extractResult.fund_flows.length})
                  </p>
                  {extractResult.fund_flows.map((ff, idx) => (
                    <div
                      key={`${ff.provider}-${ff.asset_class}-${idx}`}
                      className="p-3 rounded-xl bg-slate-900/90 border border-slate-700 flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1 flex-1 min-w-[200px]">
                        <div className="flex flex-wrap items-center gap-2 font-mono">
                          <span className="font-bold text-cyan-300">{ff.provider}</span>
                          <span className="text-white font-bold">{ff.asset_class}</span>
                          <span className={ff.net_flow_usd_b >= 0 ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                            {ff.net_flow_usd_b >= 0 ? "+" : ""}${ff.net_flow_usd_b}B
                          </span>
                          {ff.validation && (
                            <span className={`px-1.5 py-0.5 rounded border text-[10px] font-bold ${valBadgeClass(ff.validation.status)}`}>
                              {ff.validation.status} ({ff.validation.source_tier})
                            </span>
                          )}
                        </div>
                        <p className="text-slate-300">{ff.interpretation}</p>
                        {ff.evidence_quote && (
                          <p className="text-[11px] italic text-slate-400">&ldquo;{ff.evidence_quote}&rdquo;</p>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={!!savedKeys[`ff-${idx}`]}
                        onClick={() => handleApproveFundClick(ff, idx)}
                        className={`px-3 py-1.5 rounded-lg font-bold text-[11px] flex items-center gap-1 ${
                          savedKeys[`ff-${idx}`]
                            ? "bg-cyan-500/20 text-cyan-300 border border-cyan-500/40"
                            : "bg-cyan-500 hover:bg-cyan-400 text-slate-950"
                        }`}
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {savedKeys[`ff-${idx}`] ? "Tersimpan" : "Approve & Simpan"}
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {(extractResult.suggested_bei_tickers || []).length > 0 && (
                <div className="space-y-2">
                  <p className="font-mono text-[11px] uppercase text-emerald-300 font-bold">
                    Saran Ticker BEI Baru (Di Luar 24 Universe Inti • Terverifikasi Anti-HSC &amp; Likuid)
                  </p>
                  {(extractResult.suggested_bei_tickers || []).map((sg, idx) => (
                    <div
                      key={`${sg.ticker}-${idx}`}
                      className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/35 flex flex-wrap items-center justify-between gap-2"
                    >
                      <div className="space-y-0.5 flex-1 min-w-[220px]">
                        <div className="flex flex-wrap items-center gap-2 font-mono">
                          <span className="font-bold text-white">{sg.ticker}</span>
                          <span className="text-emerald-300 text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/30 font-bold">
                            {sg.signal_direction}
                          </span>
                          {sg.last_price_idr != null && (
                            <span className="text-slate-300 text-[11px]">
                              Rp {sg.last_price_idr.toLocaleString("id-ID")}
                              {sg.median_turnover_idr_b != null ? ` • Liq Rp ${sg.median_turnover_idr_b}M/hr` : ""}
                            </span>
                          )}
                        </div>
                        <p className="text-slate-200">{sg.reason}</p>
                        {sg.evidence_quote && (
                          <p className="text-[11px] italic text-slate-400">&ldquo;{sg.evidence_quote}&rdquo;</p>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={beiBusy !== null}
                        onClick={() => handleAddBeiTicker(sg)}
                        className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        {beiBusy === sg.ticker ? "Menambahkan..." : "Tambah ke Radar"}
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {extractResult.flow_overrides.length === 0 &&
                extractResult.fund_flows.length === 0 &&
                (extractResult.suggested_bei_tickers || []).length === 0 && (
                <p className="text-amber-300 font-mono text-[11px]">
                  Tidak ada angka arus dana eksplisit yang terverifikasi untuk disimpan otomatis (guardrail Zero Hallucination aktif).
                </p>
              )}
            </div>
          )}
        </div>

        {/* Right: Free Live RSS News Radar */}
        <div className="lg:col-span-5 glass-card rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Newspaper className="w-4 h-4 text-amber-300" />
              Live Public RSS Feed (Gratis, Tanpa API Key)
            </h3>
            <button
              type="button"
              onClick={() => loadNews(newsTopic)}
              disabled={newsLoading}
              className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${newsLoading ? "animate-spin" : ""}`} />
            </button>
          </div>

          <div className="flex flex-wrap gap-1.5 text-[11px] font-mono">
            {(["all", "global", "indonesia", "commodities", "crypto"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setNewsTopic(t)}
                className={`px-2 py-1 rounded border uppercase ${
                  newsTopic === t
                    ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
                    : "bg-slate-900 text-slate-400 border-slate-700"
                }`}
              >
                {t}
              </button>
            ))}
          </div>

          <div className="space-y-2 max-h-[540px] overflow-y-auto pr-1 text-xs">
            {newsItems.length === 0 && !newsLoading && (
              <p className="text-slate-400">Belum ada berita untuk topik ini.</p>
            )}
            {newsItems.map((it, idx) => (
              <div key={idx} className="p-3 rounded-lg bg-slate-900/80 border border-slate-800 space-y-1.5">
                <div className="flex justify-between items-center font-mono text-[10px] text-slate-400">
                  <span className="text-cyan-300 font-bold">{it.source}</span>
                  <span>{it.published}</span>
                </div>
                <p className="font-semibold text-white leading-snug">{it.title}</p>
                <div className="flex items-center justify-between pt-1">
                  <a
                    href={it.link}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-400 hover:text-cyan-300"
                  >
                    Buka Sumber <ArrowUpRight className="w-3 h-3" />
                  </a>
                  <button
                    type="button"
                    onClick={() => {
                      setQuery(it.title.slice(0, 120));
                      setUrlInput(it.link);
                      setPasteText(`${it.title}\n${it.snippet}`);
                    }}
                    className="px-2 py-1 rounded bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 text-[10px] font-mono font-bold"
                  >
                    Muat ke Extractor
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
