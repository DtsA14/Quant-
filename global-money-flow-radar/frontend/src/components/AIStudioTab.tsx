"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  FileText,
  Globe,
  KeyRound,
  Newspaper,
  RefreshCw,
  Search,
  Sparkles,
} from "lucide-react";
import { fetchNewsFeed, runAIBrief, runAIExtract } from "@/lib/api";
import type {
  AIBriefResponse,
  AIExtractResponse,
  AIProvider,
  BaseCurrency,
  ExtractedFlowOverride,
  ExtractedFundFlow,
  NewsFeedItem,
} from "@/types/radar";

interface AIStudioTabProps {
  baseCurrency: BaseCurrency;
  isSignedIn: boolean;
  onEnsureAuth: () => Promise<{ uid: string; idToken: string } | null>;
  onApproveFlowOverride: (item: ExtractedFlowOverride) => Promise<void>;
  onApproveFundFlow: (item: ExtractedFundFlow) => Promise<void>;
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
}: AIStudioTabProps) {
  const [provider, setProvider] = useState<AIProvider>("deepseek");
  const [model, setModel] = useState<string>("deepseek-flash");
  const [apiKey, setApiKey] = useState<string>("");

  // RSS News Feed state
  const [newsTopic, setNewsTopic] = useState<"all" | "global" | "indonesia" | "commodities" | "crypto">("all");
  const [newsItems, setNewsItems] = useState<NewsFeedItem[]>([]);
  const [newsLoading, setNewsLoading] = useState(false);

  // Executive Brief state
  const [focusNote, setFocusNote] = useState("");
  const [briefResult, setBriefResult] = useState<AIBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);

  // News & Research Extractor state
  const [query, setQuery] = useState("IHSG foreign flow net buy net sell ADRO BBCA BMRI MSCI");
  const [urlInput, setUrlInput] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [enableWebSearch, setEnableWebSearch] = useState(true);
  const [targetType, setTargetType] = useState<"both" | "flow_override" | "fund_flow">("both");
  const [extractResult, setExtractResult] = useState<AIExtractResponse | null>(null);
  const [extractLoading, setExtractLoading] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [savedKeys, setSavedKeys] = useState<Record<string, boolean>>({});
  const [approveMsg, setApproveMsg] = useState<string | null>(null);

  // Load BYOK key from sessionStorage (never persisted on backend)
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

  return (
    <section className="space-y-6">
      {/* BYOK PROVIDER SWITCHER BAR */}
      <div className="glass-card rounded-xl p-5 space-y-4 border-l-4 border-l-cyan-400">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-cyan-400" />
              AI Studio — Executive Brief &amp; News/Research Extractor (BYOK Stateless)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Zero Black-Box Math: AI membaca data deterministik radar atau berita/URL untuk preview saja — tidak pernah mengubah rumus R:R/Verdict atau menyimpan API key di server.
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
            Catatan: Sign in dengan Google di pojok kanan atas diperlukan untuk memanggil endpoint relay AI.
          </p>
        )}
      </div>

      {/* PANEL 1: AI EXECUTIVE BRIEF (OUTPUT MORNING NOTE) */}
      <div className="glass-card rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <FileText className="w-4 h-4 text-emerald-400" />
              1. AI Executive Brief (Actionable Morning Note — Basis {baseCurrency})
            </h3>
            <p className="text-xs text-slate-400">
              Membaca seluruh snapshot live (US Treasury, NY Fed, OFR FSI, CFTC COT/TFF, 24 instrumen, SBN FR) menjadi memo keputusan siap-baca 30 detik.
            </p>
          </div>
          <button
            type="button"
            onClick={handleGenerateBrief}
            disabled={briefLoading}
            className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs flex items-center gap-1.5 disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${briefLoading ? "animate-spin" : ""}`} />
            {briefLoading ? "Menyusun Brief..." : "Buat Executive Brief Hari Ini"}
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
              <div className="flex items-center gap-2">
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

      {/* PANEL 2: AI NEWS & RESEARCH EXTRACTOR + FREE LIVE RSS FEED */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: Extractor Form + Human-in-the-loop Preview */}
        <div className="lg:col-span-7 glass-card rounded-xl p-5 space-y-4">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Search className="w-4 h-4 text-cyan-400" />
              2. AI News &amp; Research Extractor (Search / Fetch URL / Paste Teks)
            </h3>
            <p className="text-xs text-slate-400">
              AI mencari berita/mengambil URL &amp; mengekstrak angka arus dana ke preview di bawah. Data hanya disimpan ke Firestore setelah bro klik Approve.
            </p>
          </div>

          <form onSubmit={handleRunExtract} className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className="sm:col-span-2 block">
                <span className="text-slate-400">Topik / Query Pencarian Berita Live</span>
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="mis. EPFR BofA weekly equity flows atau BEI foreign net buy ADRO"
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

              {/* Preview Flow Overrides */}
              {extractResult.flow_overrides.length > 0 && (
                <div className="space-y-2">
                  <p className="font-mono font-bold text-emerald-400 text-[10px] uppercase">
                    Preview Flow Override ({extractResult.flow_overrides.length}) — Verifikasi Sebelum Simpan
                  </p>
                  {extractResult.flow_overrides.map((ov, idx) => (
                    <div
                      key={`${ov.ticker}-${idx}`}
                      className="p-3 rounded-xl bg-slate-900/90 border border-slate-700 flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1 flex-1 min-w-[200px]">
                        <div className="flex items-center gap-2 font-mono">
                          <span className="font-bold text-white">{ov.ticker}</span>
                          <span className="px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300 text-[10px]">
                            Score {ov.flow_score} &bull; {ov.flow_20d_status}
                          </span>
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

              {/* Preview Fund Flows */}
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
                        <div className="flex items-center gap-2 font-mono">
                          <span className="font-bold text-cyan-300">{ff.provider}</span>
                          <span className="text-white font-bold">{ff.asset_class}</span>
                          <span className={ff.net_flow_usd_b >= 0 ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                            {ff.net_flow_usd_b >= 0 ? "+" : ""}${ff.net_flow_usd_b}B
                          </span>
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

              {extractResult.flow_overrides.length === 0 && extractResult.fund_flows.length === 0 && (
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
