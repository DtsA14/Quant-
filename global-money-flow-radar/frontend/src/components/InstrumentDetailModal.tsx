"use client";

import React from "react";
import { X } from "lucide-react";
import {
  cleanBackendNote,
  cleanFormulaText,
  cleanTicker,
  formatBucketLabel,
  formatPctId,
  formatPrice,
  formatVerdictLabel,
  verdictBadgeClass,
} from "@/lib/format";
import { momentumCompleteness } from "@/lib/momentum";
import type { InstrumentItem } from "@/types/radar";

export function InstrumentDetailModal({ inst, onClose }: { inst: InstrumentItem; onClose: () => void }) {
  const momentum = momentumCompleteness(inst);

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Detail ${cleanTicker(inst.ticker)}`}
        onClick={(e) => e.stopPropagation()}
        className="surface-card rounded-t-2xl sm:rounded-2xl max-w-2xl w-full max-h-[88vh] overflow-y-auto slim-scroll p-5 sm:p-6 border border-slate-700/80 space-y-4 sm:space-y-5 text-xs"
      >
        <div className="flex justify-between items-start gap-3 border-b border-slate-800 pb-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-lg font-bold text-white font-mono">{cleanTicker(inst.ticker)}</h3>
              <span
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${verdictBadgeClass(
                  inst.verdict
                )}`}
              >
                {formatVerdictLabel(inst.verdict)}
              </span>
            </div>
            <p className="text-sm text-slate-200 mt-0.5">{inst.name}</p>
            <p className="text-xs text-slate-400 mt-1">
              {formatBucketLabel(inst.bucket)} · {inst.fx_exposure_note}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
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
              {inst.execution_levels.pullback_entry != null
                ? formatPrice(inst.execution_levels.pullback_entry, inst.currency)
                : "N/A"}
            </span>
            <span className="block text-[11px] text-slate-400 mt-0.5">
              R:R {inst.execution_levels.rr_pullback ?? "-"}
            </span>
          </div>
          <div className="p-3 rounded-xl bg-slate-900/75 border border-slate-800">
            <span className="text-slate-400 block text-[11px] font-sans">Area Breakout</span>
            <span className="text-sky-300 font-bold text-sm sm:text-base block mt-0.5">
              {inst.execution_levels.breakout_entry != null
                ? formatPrice(inst.execution_levels.breakout_entry, inst.currency)
                : "N/A"}
            </span>
            <span className="block text-[11px] text-slate-400 mt-0.5">
              R:R {inst.execution_levels.rr_breakout ?? "-"}
            </span>
          </div>
          <div className="p-3 rounded-xl bg-slate-900/75 border border-slate-800">
            <span className="text-slate-400 block text-[11px] font-sans">Batas Stop / Target</span>
            <span className="text-rose-400 font-bold text-sm sm:text-base block mt-0.5">
              {inst.execution_levels.stop_loss != null
                ? formatPrice(inst.execution_levels.stop_loss, inst.currency)
                : "N/A"}
            </span>
            <span className="block text-[11px] text-emerald-300 mt-0.5">
              Target:{" "}
              {inst.execution_levels.target_2 != null
                ? formatPrice(inst.execution_levels.target_2, inst.currency)
                : "-"}
            </span>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800 space-y-1.5">
          <span className="text-slate-400 font-semibold block">Catatan Arus Dana &amp; Posisi</span>
          <p className="text-slate-200 leading-relaxed">
            {cleanBackendNote(inst.flow_and_positioning.detail)}
          </p>
        </div>

        {momentum && (
          <div className="p-4 rounded-xl bg-slate-900/65 border border-slate-800 space-y-1.5">
            <span className="text-slate-400 font-semibold block">
              Skor Momentum{" "}
              <span className="font-mono tabular-nums text-sky-300">{inst.scores.momentum_score}</span>
              <span className={momentum.isComplete ? "text-slate-400" : "text-amber-300"}>
                {" "}
                · {momentum.shortLabel}
              </span>
            </span>
            <p className="text-slate-200 leading-relaxed">{momentum.detail}</p>
          </div>
        )}

        {inst.scores.risk_gate_triggered && (
          <p className="p-4 rounded-xl bg-rose-950/20 border border-rose-500/25 text-rose-200 leading-relaxed">
            Skor risiko {inst.scores.risk_score} mencapai batas 80, jadi rekomendasi Beli tidak diberikan.
          </p>
        )}

        {inst.fx_carry_simulation && (
          <div className="p-4 rounded-xl bg-amber-950/20 border border-amber-500/25 space-y-2.5">
            <span className="text-amber-200 font-semibold block">
              Simulasi Dampak Kurs {inst.fx_carry_simulation.pair} (Asumsi Imbal Hasil{" "}
              {formatPctId(inst.fx_carry_simulation.assumed_asset_carry_pct, false, 1)})
            </span>
            <div className="grid grid-cols-3 gap-2 font-mono tabular-nums">
              {inst.fx_carry_simulation.scenarios.map((sc) => (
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
              EMA 20: {formatPrice(inst.price_action.ema20, inst.currency)} · SMA 50:{" "}
              {formatPrice(inst.price_action.sma50, inst.currency)} · SMA 200:{" "}
              {formatPrice(inst.price_action.sma200, inst.currency)}
            </p>
            <p>
              ATR(14): {formatPrice(inst.price_action.atr14, inst.currency)} · Volatilitas 60H:{" "}
              {formatPctId(inst.price_action.realized_vol_60d_pct, false, 1)}
            </p>
            <p className="text-sky-300">
              Kekuatan Relatif (20H / 60H / 120H):{" "}
              {formatPctId(inst.price_action.relative_strength?.rs_20d, true, 1)} /{" "}
              {formatPctId(inst.price_action.relative_strength?.rs_60d, true, 1)} /{" "}
              {formatPctId(inst.price_action.relative_strength?.rs_120d, true, 1)}
            </p>
            {inst.formula_breakdown && (
              <div className="pt-2 border-t border-slate-800 space-y-1 text-slate-400 font-sans">
                {inst.formula_breakdown.opportunity && (
                  <p>Peluang: {cleanFormulaText(inst.formula_breakdown.opportunity)}</p>
                )}
                {inst.formula_breakdown.momentum && (
                  <p>Momentum: {cleanFormulaText(inst.formula_breakdown.momentum)}</p>
                )}
                {inst.formula_breakdown.risk && (
                  <p>Risiko: {cleanFormulaText(inst.formula_breakdown.risk)}</p>
                )}
              </div>
            )}
          </div>
        </details>
      </div>
    </div>
  );
}
