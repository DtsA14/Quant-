"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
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
import { NEWS_TOPICS, PROVIDER_MODELS, type AIWorkspaceState } from "@/hooks/useAIWorkspace";
import {
  cleanAiBriefText,
  cleanTicker,
  formatFlowStatusLabel,
  formatIdNumber,
  formatPctId,
  formatSourceTierLabel,
  formatUsdBillions,
  formatVerdictLabel,
  formatWibTime,
} from "@/lib/format";
import type { BaseCurrency, SuggestedBeiTicker, ValidatedAutoRecord } from "@/types/radar";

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

function renderRecordTitle(rec: ValidatedAutoRecord) {
  const d = rec.data as Record<string, unknown>;
  if (rec.kind === "flow_override") {
    return `${cleanTicker(String(d.ticker || ""))} · Skor ${String(d.flow_score ?? "-")} (${formatFlowStatusLabel(
      String(d.flow_20d_status || "")
    )})`;
  }
  return `${String(d.provider || "")} — ${String(d.asset_class || "")} (${formatUsdBillions(
    Number(d.net_flow_usd_b ?? 0)
  )})`;
}

/* =========================================================================
 * 1. AI BRIEF (Bottom Nav Tab 1 — Clean Daily Executive Brief)
 * ========================================================================= */
export function AIBriefSection({
  ai,
  baseCurrency,
  onNavigate,
}: {
  ai: AIWorkspaceState;
  baseCurrency: BaseCurrency;
  onNavigate: (view: "news" | "watchlist" | "settings" | "radar" | "rss") => void;
}) {
  const { briefResult, briefLoading, briefError, focusNote, setFocusNote, handleGenerateBrief, autoStatus } = ai;
  const passedCount = autoStatus?.auto_applied_log?.length || 0;
  const quarantineCount = autoStatus?.quarantine_queue?.length || 0;
  const suggestedCount = autoStatus?.suggested_bei_tickers?.length || 0;

  return (
    <div className="space-y-4">
      <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4 sm:space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base sm:text-lg font-bold text-white tracking-tight flex items-center gap-2">
                <FileText className="w-5 h-5 text-emerald-400 shrink-0" />
                Ringkasan Eksekutif Harian
              </h2>
              {briefResult && (
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/15 text-amber-300 border border-amber-500/30">
                  {briefResult.regime_label}
                </span>
              )}
            </div>
            <p className="text-xs sm:text-sm text-slate-400">
              Intisari rezim makro, sentimen berita RSS, risiko utama, dan peluang alokasi berbasis {baseCurrency}.
              {briefResult?.snapshot_generated_at && (
                <span className="text-slate-300"> · {formatWibTime(briefResult.snapshot_generated_at)}</span>
              )}
            </p>
          </div>

          <button
            type="button"
            onClick={handleGenerateBrief}
            disabled={briefLoading}
            className="px-3.5 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${briefLoading ? "animate-spin" : ""}`} />
            {briefLoading ? "Menyusun..." : "Perbarui Brief"}
          </button>
        </div>

        {briefError && (
          <div className="p-3.5 rounded-xl bg-rose-950/40 border border-rose-500/30 text-rose-200 text-xs flex flex-wrap items-center justify-between gap-2">
            <span>{briefError}</span>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="text-emerald-300 font-semibold hover:underline"
            >
              Buka Pengaturan →
            </button>
          </div>
        )}

        {briefResult ? (
          <div className="space-y-4 sm:space-y-5">
            <p className="text-sm sm:text-base font-semibold text-slate-100 leading-relaxed border-t border-slate-800/80 pt-4">
              {cleanAiBriefText(briefResult.headline)}
            </p>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800/80 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-sky-300">
                  Denyut Makro &amp; Likuiditas
                </h3>
                <ul className="space-y-2 text-xs sm:text-sm text-slate-200 leading-relaxed list-disc pl-4 marker:text-sky-400">
                  {briefResult.macro_pulse.map((pt, i) => (
                    <li key={i}>{cleanAiBriefText(pt)}</li>
                  ))}
                </ul>
              </div>

              <div className="p-4 rounded-xl bg-rose-950/20 border border-rose-500/20 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5" /> Risiko &amp; Peringatan Utama
                </h3>
                <ul className="space-y-2 text-xs sm:text-sm text-rose-100/90 leading-relaxed list-disc pl-4 marker:text-rose-400">
                  {briefResult.risks_and_red_flags.map((rf, i) => (
                    <li key={i}>{cleanAiBriefText(rf)}</li>
                  ))}
                </ul>
              </div>
            </div>

            {briefResult.news_sentiment_catalysts && briefResult.news_sentiment_catalysts.length > 0 && (
              <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800/80 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                    <Newspaper className="w-3.5 h-3.5" />
                    Sentimen &amp; Katalis Berita Terbaru (RSS)
                  </h3>
                  <button
                    type="button"
                    onClick={() => onNavigate("rss")}
                    className="text-xs text-sky-300 hover:underline font-medium"
                  >
                    Buka Berita RSS →
                  </button>
                </div>
                <ul className="space-y-1.5 text-xs sm:text-sm text-slate-200 leading-relaxed list-disc pl-4 marker:text-amber-400">
                  {briefResult.news_sentiment_catalysts.map((item, i) => (
                    <li key={i}>{cleanAiBriefText(item)}</li>
                  ))}
                </ul>
                <p className="text-[11px] text-slate-400 pt-1">
                  Konteks sentimen dari {briefResult.rss_headlines_used || briefResult.news_sentiment_catalysts.length} headline RSS terbaru · tidak mengubah Verdict deterministik Radar.
                </p>
              </div>
            )}

            {briefResult.top_actionable_setups.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                    Peluang Alokasi Teratas
                  </h3>
                  <button
                    type="button"
                    onClick={() => onNavigate("radar")}
                    className="text-xs text-emerald-400 hover:underline font-medium"
                  >
                    Lihat Semua di Radar →
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {briefResult.top_actionable_setups.map((s, i) => (
                    <div key={i} className="p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-bold text-sm text-white">{cleanTicker(s.ticker)}</span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${verdictPillStyle(
                            s.verdict
                          )}`}
                        >
                          {formatVerdictLabel(s.verdict)}
                        </span>
                      </div>
                      <p className="text-xs text-slate-300 leading-relaxed">{cleanAiBriefText(s.rationale)}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {briefResult.daily_action_checklist.length > 0 && (
              <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800/80 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                  Langkah Praktis Hari Ini
                </h3>
                <ol className="space-y-1.5 text-xs sm:text-sm text-slate-200 leading-relaxed list-decimal pl-4 marker:text-amber-400">
                  {briefResult.daily_action_checklist.map((ac, i) => (
                    <li key={i}>{cleanAiBriefText(ac)}</li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        ) : (
          <p className="text-sm text-slate-400 pt-2">
            Belum ada ringkasan harian tersimpan. Klik <strong>Perbarui Brief</strong> untuk menyusun catatan pasar terbaru.
          </p>
        )}

        <div className="pt-2 border-t border-slate-800/70">
          <input
            value={focusNote}
            onChange={(e) => setFocusNote(e.target.value)}
            placeholder="Opsional: tulis pertanyaan khusus sebelum klik Perbarui Brief (mis. FR0103 vs SGOV)..."
            className="w-full px-3.5 py-2.5 rounded-xl bg-slate-900/80 border border-slate-800 text-xs sm:text-sm text-slate-100 placeholder:text-slate-500"
          />
        </div>
      </div>

      {/* Contextual Deep Links (not duplicating bottom nav — quick bridges to Drawer tools) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <button
          type="button"
          onClick={() => onNavigate("news")}
          className="surface-card rounded-xl p-4 text-left hover:border-emerald-500/40 transition flex items-center justify-between gap-3"
        >
          <div className="min-w-0">
            <p className="font-semibold text-white flex items-center gap-1.5">
              <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
              Pusat Berita &amp; Validasi AI
            </p>
            <p className="text-slate-400 mt-1">
              {passedCount} terverifikasi otomatis ·{" "}
              <span className={quarantineCount > 0 ? "text-amber-300 font-medium" : ""}>
                {quarantineCount} antrean tinjauan
              </span>
            </p>
          </div>
          <ArrowRight className="w-4 h-4 text-emerald-400 shrink-0" />
        </button>

        <button
          type="button"
          onClick={() => onNavigate("watchlist")}
          className="surface-card rounded-xl p-4 text-left hover:border-emerald-500/40 transition flex items-center justify-between gap-3"
        >
          <div className="min-w-0">
            <p className="font-semibold text-white flex items-center gap-1.5">
              <Sparkles className="w-4 h-4 text-sky-400 shrink-0" />
              Watchlist &amp; Saran Aset AI
            </p>
            <p className="text-slate-400 mt-1">
              {(autoStatus?.custom_universe || []).length}/12 watchlist ·{" "}
              <span className={suggestedCount > 0 ? "text-emerald-300 font-medium" : ""}>
                {suggestedCount} saran aset baru
              </span>
            </p>
          </div>
          <ArrowRight className="w-4 h-4 text-sky-400 shrink-0" />
        </button>
      </div>
    </div>
  );
}

/* =========================================================================
 * 2. PUSAT BERITA & VALIDASI AI (Drawer Module — Pipeline + Riset Manual)
 * ========================================================================= */
export function AINewsSection({
  ai,
  initialSubTab = "pipeline",
  onOpenSettings,
  onOpenRss,
}: {
  ai: AIWorkspaceState;
  initialSubTab?: "pipeline" | "manual";
  onOpenSettings: () => void;
  onOpenRss?: () => void;
}) {
  const [subTab, setSubTab] = useState<"pipeline" | "manual">(initialSubTab);
  const [auditTab, setAuditTab] = useState<"passed" | "rejected">("passed");

  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab]);

  const quarantineList = ai.autoStatus?.quarantine_queue || [];
  const passedList = ai.autoStatus?.auto_applied_log || [];
  const rejectedList = ai.autoStatus?.rejected_log || [];
  const criticPassCount = quarantineList.filter(
    (r) => String(r.validation.critic_decision || "").toUpperCase() === "PASS"
  ).length;

  return (
    <div className="space-y-4">
      {/* Sub-mode Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900/80 p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => setSubTab("pipeline")}
            className={`px-3.5 py-1.5 rounded-lg transition ${
              subTab === "pipeline" ? "bg-emerald-500/20 text-emerald-300 font-semibold" : "text-slate-400 hover:text-white"
            }`}
          >
            Validasi Otomatis {quarantineList.length > 0 ? `(${quarantineList.length})` : ""}
          </button>
          <button
            type="button"
            onClick={() => setSubTab("manual")}
            className={`px-3.5 py-1.5 rounded-lg transition ${
              subTab === "manual" ? "bg-sky-500/20 text-sky-300 font-semibold" : "text-slate-400 hover:text-white"
            }`}
          >
            Riset Manual AI
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          {onOpenRss && (
            <button
              type="button"
              onClick={onOpenRss}
              className="text-sky-300 hover:underline flex items-center gap-1 font-medium"
            >
              <Newspaper className="w-3.5 h-3.5" /> Buka Berita Pasar (RSS) →
            </button>
          )}
          {!ai.apiKey.trim() && (
            <button
              type="button"
              onClick={onOpenSettings}
              className="text-amber-300 hover:underline flex items-center gap-1"
            >
              <KeyRound className="w-3.5 h-3.5" /> Atur API Key AI
            </button>
          )}
        </div>
      </div>

      {subTab === "pipeline" ? (
        <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-white flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-400" />
                Verifikasi Berita Pasar 3 Lapis
              </h2>
              <p className="text-xs text-slate-400 mt-0.5 flex flex-wrap items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-slate-400" />
                Terakhir: <strong className="text-slate-200">{formatWibTime(ai.autoStatus?.last_run?.ran_at_utc)}</strong>
                <span>·</span>
                <span>Otomatis Senin–Sabtu 08:00 WIB</span>
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => ai.loadAutoState()}
                className="px-3 py-1.5 rounded-lg bg-slate-800/90 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center gap-1.5 transition"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Muat Ulang
              </button>
              <button
                type="button"
                disabled={ai.autoRunning}
                onClick={() => ai.handleTriggerAutoPipeline("full")}
                className="px-3.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                {ai.autoRunning ? "Memperbarui..." : "Perbarui Sekarang"}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5 sm:gap-3">
            <div className="p-3 sm:p-3.5 rounded-xl bg-slate-900/65 border border-slate-800/80">
              <span className="text-xs text-slate-400 block">Terverifikasi</span>
              <span className="text-lg sm:text-xl font-bold font-mono tabular-nums text-emerald-400 mt-0.5 block">
                {passedList.length}
              </span>
            </div>
            <div className="p-3 sm:p-3.5 rounded-xl bg-slate-900/65 border border-slate-800/80">
              <span className="text-xs text-slate-400 block">Antrean</span>
              <span
                className={`text-lg sm:text-xl font-bold font-mono tabular-nums mt-0.5 block ${
                  quarantineList.length > 0 ? "text-amber-300" : "text-slate-300"
                }`}
              >
                {quarantineList.length}
              </span>
            </div>
            <div className="p-3 sm:p-3.5 rounded-xl bg-slate-900/65 border border-slate-800/80">
              <span className="text-xs text-slate-400 block">Disaring</span>
              <span className="text-lg sm:text-xl font-bold font-mono tabular-nums text-slate-300 mt-0.5 block">
                {rejectedList.length}
              </span>
            </div>
          </div>

          {ai.autoMsg && (
            <div className="p-3 rounded-xl bg-sky-950/35 border border-sky-500/30 text-xs text-sky-200">
              {ai.autoMsg}
            </div>
          )}

          {quarantineList.length > 0 ? (
            <div className="space-y-3 pt-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                  Perlu Tinjauan Anda ({quarantineList.length})
                </h3>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={ai.resolvingId !== null}
                    onClick={ai.handleCrossCheckQuarantine}
                    className="px-3 py-1.5 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-200 border border-sky-500/35 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" />
                    {ai.resolvingId === "__crosscheck__" ? "Memverifikasi..." : "Verifikasi Ulang AI"}
                  </button>

                  {criticPassCount > 0 && (
                    <button
                      type="button"
                      disabled={ai.resolvingId !== null}
                      onClick={ai.handleApproveRecommended}
                      className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {ai.resolvingId === "__approve_rec__"
                        ? "Menyetujui..."
                        : `Setujui Rekomendasi (${criticPassCount})`}
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={ai.resolvingId !== null}
                    onClick={ai.handleClearQuarantine}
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
                      className="p-4 rounded-xl bg-slate-900/75 border border-amber-500/25 flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1.5 flex-1 min-w-[220px]">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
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
                          disabled={ai.resolvingId !== null}
                          onClick={() => ai.handleResolveQuarantine(rec, "approve")}
                          className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" /> Setujui
                        </button>
                        <button
                          type="button"
                          disabled={ai.resolvingId !== null}
                          onClick={() => ai.handleResolveQuarantine(rec, "dismiss")}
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
              Semua berita pasar sudah terverifikasi otomatis — tidak ada antrean review manual.
            </div>
          )}

          {/* Verification Audit History */}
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
                  Terverifikasi ({passedList.length})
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
                  Disaring ({rejectedList.length})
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
                          <span
                            className={`px-2 py-0.5 rounded-full border font-medium ${decisionPillStyle(
                              rec.validation.final_decision
                            )}`}
                          >
                            {rec.validation.final_decision === "PASS" ? "Lolos" : "Ditolak"}
                          </span>
                        </div>
                      </div>
                      {desc && <p className="text-slate-300">{desc}</p>}
                      <p className="text-xs text-slate-400">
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
      ) : (
        <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm sm:text-base font-bold text-white flex items-center gap-2">
              <Search className="w-4 h-4 text-sky-400" /> Ekstrak Data dari Berita / Riset
            </h3>
            <div className="flex flex-wrap gap-1.5 text-xs">
              <button
                type="button"
                onClick={() => {
                  ai.setQuery("Arus dana asing BBCA BMRI BBRI ADRO INCO");
                  ai.setTargetType("flow_override");
                  ai.setEnableWebSearch(true);
                }}
                className="px-2.5 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 font-medium"
              >
                Preset BEI
              </button>
              <button
                type="button"
                onClick={() => {
                  ai.setQuery("Aliran dana mingguan LSEG Lipper BofA EPFR global");
                  ai.setTargetType("fund_flow");
                  ai.setEnableWebSearch(true);
                }}
                className="px-2.5 py-1 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30 font-medium"
              >
                Preset Global
              </button>
            </div>
          </div>

          <form onSubmit={ai.handleRunExtract} className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className="sm:col-span-2 block">
                <span className="text-slate-300 block mb-1">Topik Pencarian Berita</span>
                <input
                  value={ai.query}
                  onChange={(e) => ai.setQuery(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-300 block mb-1">Fokus Data</span>
                <select
                  value={ai.targetType}
                  onChange={(e) => ai.setTargetType(e.target.value as "both" | "flow_override" | "fund_flow")}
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
                value={ai.urlInput}
                onChange={(e) => ai.setUrlInput(e.target.value)}
                placeholder="https://..."
                className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
              />
            </label>

            <label className="block">
              <span className="text-slate-300 block mb-1">Atau Tempel Kutipan Berita / Riset</span>
              <textarea
                rows={4}
                value={ai.pasteText}
                onChange={(e) => ai.setPasteText(e.target.value)}
                placeholder="Tempel kutipan berita atau laporan riset di sini..."
                className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={ai.enableWebSearch}
                  onChange={(e) => ai.setEnableWebSearch(e.target.checked)}
                  className="accent-emerald-500"
                />
                <Globe className="w-3.5 h-3.5 text-sky-400" />
                Cari berita terbaru di web secara otomatis
              </label>

              <button
                type="submit"
                disabled={ai.extractLoading}
                className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold transition disabled:opacity-50"
              >
                {ai.extractLoading ? "Menganalisis..." : "Ekstrak Data"}
              </button>
            </div>
          </form>

          {ai.extractError && (
            <div className="p-3 rounded-lg bg-rose-950/40 border border-rose-500/30 text-rose-200 text-xs">
              {ai.extractError}
            </div>
          )}
          {ai.approveMsg && (
            <div className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/30 text-emerald-200 text-xs">
              {ai.approveMsg}
            </div>
          )}

          {ai.extractResult && (
            <div className="space-y-3 pt-3 border-t border-slate-800 text-xs">
              <p className="text-slate-200 leading-relaxed">{ai.extractResult.summary}</p>
              {ai.extractResult.flow_overrides.map((ov, idx) => (
                <div
                  key={`${ov.ticker}-${idx}`}
                  className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-wrap items-center justify-between gap-2"
                >
                  <div className="space-y-0.5 flex-1 min-w-[180px]">
                    <p className="font-mono font-bold text-white">
                      {cleanTicker(ov.ticker)} · Skor {ov.flow_score} ({formatFlowStatusLabel(ov.flow_20d_status)})
                    </p>
                    <p className="text-slate-300">{ov.note}</p>
                  </div>
                  <button
                    type="button"
                    disabled={!!ai.savedKeys[`ov-${idx}`]}
                    onClick={() => ai.handleApproveOverrideClick(ov, idx)}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
                  >
                    {ai.savedKeys[`ov-${idx}`] ? "Tersimpan" : "Simpan"}
                  </button>
                </div>
              ))}
              {ai.extractResult.fund_flows.map((ff, idx) => (
                <div
                  key={`${ff.provider}-${idx}`}
                  className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-wrap items-center justify-between gap-2"
                >
                  <div className="space-y-0.5 flex-1 min-w-[180px]">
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
                    disabled={!!ai.savedKeys[`ff-${idx}`]}
                    onClick={() => ai.handleApproveFundClick(ff, idx)}
                    className="px-3 py-1.5 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
                  >
                    {ai.savedKeys[`ff-${idx}`] ? "Tersimpan" : "Simpan"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/* =========================================================================
 * 2B. BERITA PASAR TERBARU (RSS) — Dedicated Side Drawer Module
 * ========================================================================= */
export function AIRssFeedSection({
  ai,
  onLoadToExtractor,
}: {
  ai: AIWorkspaceState;
  onLoadToExtractor: () => void;
}) {
  const { loadNews, newsTopic } = ai;

  // Auto-refresh saat menu RSS dibuka & polling tiap 5 menit selama halaman aktif
  useEffect(() => {
    loadNews(newsTopic);
    const id = window.setInterval(() => {
      loadNews(newsTopic);
    }, 5 * 60 * 1000);
    return () => window.clearInterval(id);
  }, [loadNews, newsTopic]);

  return (
    <div className="space-y-4">
      <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Newspaper className="w-4 h-4 text-amber-300" />
              Berita Pasar Terbaru (RSS)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Urut terbaru dulu · otomatis ikut dianalisis AI Brief (sentimen) &amp; disaring ke Extractor 08:00 WIB (data berangka) · segarkan tiap 5 menit.
              {ai.newsUpdatedAt && (
                <span className="text-slate-300"> · Diperbarui {formatWibTime(ai.newsUpdatedAt)}</span>
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={() => ai.loadNews(ai.newsTopic)}
            disabled={ai.newsLoading}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium inline-flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${ai.newsLoading ? "animate-spin" : ""}`} />
            {ai.newsLoading ? "Memuat..." : "Segarkan"}
          </button>
        </div>

        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5 text-xs">
          {NEWS_TOPICS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => ai.setNewsTopic(t.id)}
              className={`shrink-0 px-3 py-1.5 rounded-lg border font-medium transition ${
                ai.newsTopic === t.id
                  ? "bg-amber-500/15 text-amber-300 border-amber-500/35 font-semibold"
                  : "bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {ai.newsItems.length === 0 && !ai.newsLoading ? (
          <p className="text-xs text-slate-400 py-6 text-center">Belum ada berita untuk kategori ini.</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            {ai.newsItems.map((it, idx) => (
              <div
                key={idx}
                className="p-4 rounded-xl bg-slate-900/75 border border-slate-800/80 flex flex-col justify-between gap-3"
              >
                <div className="space-y-1.5">
                  <div className="flex justify-between items-center gap-2 text-xs text-slate-400">
                    <span className="text-sky-300 font-semibold truncate">{it.source}</span>
                    <span className="shrink-0">{formatWibTime(it.published)}</span>
                  </div>
                  <p className="font-semibold text-sm text-slate-100 leading-snug">{it.title}</p>
                  {it.snippet && (
                    <p className="text-xs text-slate-400 line-clamp-2 leading-relaxed">{it.snippet}</p>
                  )}
                </div>

                <div className="flex items-center justify-between pt-2.5 border-t border-slate-800/70">
                  <a
                    href={it.link}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-sky-300 font-medium"
                  >
                    Buka Artikel <ArrowUpRight className="w-3.5 h-3.5" />
                  </a>
                  <button
                    type="button"
                    onClick={() => {
                      ai.setQuery(it.title.slice(0, 120));
                      ai.setUrlInput(it.link);
                      ai.setPasteText(`${it.title}\n${it.snippet}`);
                      onLoadToExtractor();
                    }}
                    className="px-2.5 py-1 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 text-xs font-semibold transition"
                  >
                    Muat ke Ekstraktor
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/* =========================================================================
 * 3. WATCHLIST & SARAN ASET LINTAS KATEGORI (Drawer Module)
 * ========================================================================= */
function categoryBadgeLabel(cat?: string, ticker?: string) {
  const c = (cat || "").toUpperCase();
  if (c === "INDONESIA" || (ticker || "").endsWith(".JK")) return { label: "BEI", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30" };
  if (c === "CRYPTO" || (ticker || "").endsWith("-USD")) return { label: "Kripto", cls: "bg-violet-500/15 text-violet-300 border-violet-500/30" };
  if (c === "COMMODITIES") return { label: "Komoditas", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" };
  return { label: "Global", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" };
}

export function AIWatchlistSection({ ai }: { ai: AIWorkspaceState }) {
  const customList = ai.autoStatus?.custom_universe || [];
  const suggestions = ai.autoStatus?.suggested_bei_tickers || [];

  return (
    <div className="space-y-4">
      <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-emerald-400" />
              Watchlist Kustom Lintas Aset ({customList.length}/12)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Dukung saham BEI (<span className="font-mono">TLKM.JK</span>, ≥Rp5M/hari), ETF/saham global (<span className="font-mono">NVDA</span>, <span className="font-mono">GDX</span>, ≥$10M/hari), &amp; kripto (<span className="font-mono">AVAX-USD</span>, ≥$20M/hari).
            </p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (ai.manualBeiTicker.trim()) {
                ai.handleAddBeiTicker({
                  ticker: ai.manualBeiTicker.trim(),
                  category: ai.manualCategory,
                });
              }
            }}
            className="flex flex-wrap items-center gap-2 w-full sm:w-auto"
          >
            <select
              value={ai.manualCategory}
              onChange={(e) =>
                ai.setManualCategory(e.target.value as "AUTO" | "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO")
              }
              aria-label="Kategori aset"
              className="px-2.5 py-2 rounded-lg bg-slate-900 border border-slate-700 text-slate-200 text-xs"
            >
              <option value="AUTO">Otomatis</option>
              <option value="INDONESIA">BEI (.JK)</option>
              <option value="GLOBAL">Global</option>
              <option value="COMMODITIES">Komoditas</option>
              <option value="CRYPTO">Kripto (-USD)</option>
            </select>
            <input
              type="text"
              value={ai.manualBeiTicker}
              onChange={(e) => ai.setManualBeiTicker(e.target.value.toUpperCase())}
              placeholder="TLKM, NVDA, AVAX-USD"
              className="flex-1 sm:w-44 px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono text-xs"
            />
            <button
              type="submit"
              disabled={ai.beiBusy !== null || !ai.manualBeiTicker.trim()}
              className="px-3.5 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50 shrink-0"
            >
              <Plus className="w-3.5 h-3.5" /> Tambah
            </button>
          </form>
        </div>

        {ai.beiMsg && (
          <div className="px-3.5 py-2.5 rounded-xl bg-emerald-950/30 border border-emerald-500/25 text-xs text-emerald-200">
            {ai.beiMsg}
          </div>
        )}

        {customList.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {customList.map((cu) => {
              const badge = categoryBadgeLabel(cu.category, cu.ticker);
              return (
                <div
                  key={cu.ticker}
                  className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-emerald-500/30 text-xs"
                >
                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold border ${badge.cls}`}>{badge.label}</span>
                  <span className="font-mono font-bold text-white">{cleanTicker(cu.ticker)}</span>
                  <span className="text-slate-400 hidden sm:inline">{cu.name}</span>
                  <button
                    type="button"
                    disabled={ai.beiBusy !== null}
                    onClick={() => ai.handleRemoveBeiTicker(cu.ticker)}
                    title={`Hapus ${cleanTicker(cu.ticker)}`}
                    className="text-slate-400 hover:text-rose-300 transition disabled:opacity-50"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-xs text-slate-400">Belum ada aset kustom tambahan. Ketik kode aset di atas atau pilih dari saran AI di bawah.</p>
        )}
      </div>

      <div className="surface-card rounded-2xl p-4 sm:p-6 space-y-4">
        <div>
          <h3 className="text-sm font-bold text-white">Saran Aset Baru dari Berita AI (Maks. 3/Sesi)</h3>
          <p className="text-xs text-slate-400 mt-0.5">
            Aset BEI, Global, Komoditas, atau Kripto likuid yang terdeteksi memiliki arus masuk/katalis kuat. Hanya masuk ke Radar jika Anda klik Tambah.
          </p>
        </div>

        {suggestions.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {suggestions.map((sg: SuggestedBeiTicker) => {
              const badge = categoryBadgeLabel(sg.category, sg.ticker);
              const isIdr = sg.currency === "IDR" || sg.ticker.endsWith(".JK");
              const priceVal = sg.last_price ?? sg.last_price_idr;
              return (
                <div
                  key={sg.ticker}
                  className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-col justify-between gap-3"
                >
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-bold text-white text-sm flex items-center gap-1.5 flex-wrap">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold border ${badge.cls}`}>
                          {badge.label}
                        </span>
                        <span className="font-mono">{cleanTicker(sg.ticker)}</span>
                        <span className="text-slate-400 font-normal">· {sg.name}</span>
                      </p>
                      {priceVal != null && (
                        <span className="font-mono text-xs text-slate-200 tabular-nums">
                          {isIdr ? `Rp ${Math.round(priceVal).toLocaleString("id-ID")}` : `$${formatIdNumber(priceVal, priceVal < 10 ? 3 : 2)}`}
                          {sg.ret_20d_pct != null && (
                            <span className={sg.ret_20d_pct >= 0 ? " text-emerald-400" : " text-rose-400"}>
                              {" "}
                              ({formatPctId(sg.ret_20d_pct, true, 1)})
                            </span>
                          )}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-300 leading-relaxed">{sg.reason}</p>
                    <p className="text-xs text-slate-400">
                      {sg.median_turnover_idr_b != null
                        ? `Likuiditas harian: Rp ${formatIdNumber(sg.median_turnover_idr_b, 1)} Miliar`
                        : sg.median_turnover_usd_m != null
                          ? `Likuiditas harian: $${formatIdNumber(sg.median_turnover_usd_m, 1)} Juta`
                          : "Tervalidasi likuid di Yahoo Finance"}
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
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={ai.beiBusy !== null}
                      onClick={() => ai.handleAddBeiTicker(sg)}
                      className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1 disabled:opacity-50"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      {ai.beiBusy === sg.ticker ? "Menambahkan..." : "Tambah ke Radar"}
                    </button>
                    <button
                      type="button"
                      disabled={ai.beiBusy !== null}
                      onClick={() => ai.handleDismissBeiSuggestion(sg.ticker)}
                      className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium text-xs disabled:opacity-50"
                    >
                      Abaikan
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-xs text-slate-400">
            Belum ada saran aset baru — otomatis muncul bila berita pasar mendeteksi arus masuk kuat pada aset likuid BEI, Global, Komoditas, atau Kripto.
          </p>
        )}
      </div>
    </div>
  );
}

/* =========================================================================
 * 4. KONEKSI & MODEL AI CARD (Embedded inside Dedicated Settings Page)
 * ========================================================================= */
export function AIConnectionSettingsCard({
  ai,
  isSignedIn,
}: {
  ai: AIWorkspaceState;
  isSignedIn: boolean;
}) {
  return (
    <div className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-amber-300" />
            Koneksi &amp; Model AI
          </h3>
          <p className="text-xs text-slate-400 mt-0.5">
            API Key disimpan lokal di perangkat ini saja (tidak pernah disimpan di server) — cukup masukkan sekali per perangkat.
          </p>
        </div>

        <div className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => ai.setProvider("deepseek")}
            className={`px-3 py-1.5 rounded-md font-semibold transition ${
              ai.provider === "deepseek" ? "bg-emerald-500/20 text-emerald-300" : "text-slate-400 hover:text-white"
            }`}
          >
            DeepSeek
          </button>
          <button
            type="button"
            onClick={() => ai.setProvider("openrouter")}
            className={`px-3 py-1.5 rounded-md font-semibold transition ${
              ai.provider === "openrouter" ? "bg-sky-500/20 text-sky-300" : "text-slate-400 hover:text-white"
            }`}
          >
            OpenRouter
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-12 gap-3 text-xs">
        <div className="md:col-span-5 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-300">
              {ai.provider === "deepseek" ? "DeepSeek API Key" : "OpenRouter API Key"}
            </span>
            {ai.apiKey.trim() && (
              <span className="text-[11px] font-medium text-emerald-400">Tersimpan di perangkat</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <input
              type="password"
              value={ai.apiKey}
              onChange={(e) => ai.handleApiKeyChange(e.target.value)}
              placeholder={ai.provider === "deepseek" ? "sk-..." : "sk-or-v1-..."}
              className="flex-1 min-w-0 px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white font-mono"
            />
            {ai.apiKey.trim() && (
              <button
                type="button"
                onClick={ai.handleClearApiKey}
                title="Hapus API Key dari perangkat ini"
                className="px-2.5 py-2 rounded-lg bg-slate-800 hover:bg-rose-500/20 text-slate-300 hover:text-rose-300 border border-slate-700 text-xs font-medium shrink-0 transition"
              >
                Hapus
              </button>
            )}
          </div>
        </div>
        <label className="md:col-span-4 block">
          <span className="text-slate-300 block mb-1">Pilihan Model</span>
          <select
            value={PROVIDER_MODELS[ai.provider].some((m) => m.value === ai.model) ? ai.model : "custom"}
            onChange={(e) => {
              if (e.target.value !== "custom") ai.setModel(e.target.value);
            }}
            className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-white"
          >
            {PROVIDER_MODELS[ai.provider].map((m) => (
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
            value={ai.model}
            onChange={(e) => ai.setModel(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-sky-300 font-mono"
          />
        </label>
      </div>

      {!isSignedIn && (
        <p className="text-xs text-amber-300">
          Masuk dengan akun Google di bagian Akun di atas untuk menjalankan pembaruan manual atau menyimpan data.
        </p>
      )}
    </div>
  );
}
