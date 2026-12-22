"use client";

import React, { useEffect, useMemo, useRef } from "react";
import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  Tooltip,
} from "chart.js";
import { cleanTicker, formatFundAssetClassLabel, formatUsdBillions } from "@/lib/format";
import { momentumCompleteness } from "@/lib/momentum";
import type { ResolvedTheme } from "@/hooks/useThemePreference";
import type { FlowReconciliationItem, InstrumentItem } from "@/types/radar";

Chart.register(BarController, BarElement, CategoryScale, LinearScale, Tooltip, Legend);

export function RadarScoresChart({
  instruments,
  theme = "dark",
}: {
  instruments: InstrumentItem[];
  theme?: ResolvedTheme;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!canvasRef.current || instruments.length === 0) return;
    const isLight = theme === "light";
    const top = instruments.slice(0, 10);
    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top.map((i) => cleanTicker(i.ticker) + (momentumCompleteness(i)?.isComplete === false ? "*" : "")),
        datasets: [
          {
            label: "Peluang",
            data: top.map((i) => i.scores.opportunity_score ?? 0),
            backgroundColor: isLight ? "rgba(5, 150, 105, 0.88)" : "rgba(16, 185, 129, 0.85)",
            borderRadius: 5,
            maxBarThickness: 18,
          },
          {
            label: "Momentum",
            data: top.map((i) => i.scores.momentum_score ?? 0),
            backgroundColor: isLight ? "rgba(2, 132, 199, 0.82)" : "rgba(56, 189, 248, 0.78)",
            borderRadius: 5,
            maxBarThickness: 18,
          },
          {
            label: "Risiko",
            data: top.map((i) => i.scores.risk_score ?? 0),
            backgroundColor: isLight ? "rgba(225, 29, 72, 0.75)" : "rgba(251, 113, 133, 0.68)",
            borderRadius: 5,
            maxBarThickness: 18,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 220 },
        layout: {
          padding: { top: 6 },
        },
        plugins: {
          legend: {
            position: "bottom",
            align: "center",
            labels: {
              color: isLight ? "#334155" : "#cbd5e1",
              boxWidth: 9,
              boxHeight: 9,
              usePointStyle: true,
              pointStyle: "circle",
              padding: 16,
              font: { size: 11, family: "Plus Jakarta Sans, sans-serif" },
            },
          },
          tooltip: {
            backgroundColor: isLight ? "rgba(255, 255, 255, 0.98)" : "rgba(10, 16, 30, 0.96)",
            borderColor: isLight ? "rgba(15, 23, 42, 0.14)" : "rgba(148, 163, 184, 0.25)",
            borderWidth: 1,
            padding: 10,
            titleColor: isLight ? "#0f172a" : "#f8fafc",
            bodyColor: isLight ? "#334155" : "#cbd5e1",
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            max: 100,
            ticks: { color: isLight ? "#475569" : "#94a3b8", stepSize: 25, font: { size: 11 } },
            grid: { color: isLight ? "rgba(15, 23, 42, 0.08)" : "rgba(148, 163, 184, 0.08)" },
            border: { display: false },
          },
          x: {
            ticks: { color: isLight ? "#0f172a" : "#e2e8f0", font: { size: 10, weight: 600 }, maxRotation: 35, minRotation: 0 },
            grid: { display: false },
            border: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [instruments, theme]);

  return (
    <div className="h-60 sm:h-56 w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function FlowReconciliationChart({
  items,
  theme = "dark",
}: {
  items: FlowReconciliationItem[];
  theme?: ResolvedTheme;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const top12 = useMemo(
    () =>
      [...items]
        .sort((a, b) => Math.abs(b.net_flow_usd_b) - Math.abs(a.net_flow_usd_b))
        .slice(0, 12),
    [items]
  );

  const maxAbs = useMemo(() => {
    return Math.max(...top12.map((r) => Math.abs(r.net_flow_usd_b)), 1);
  }, [top12]);

  useEffect(() => {
    if (!canvasRef.current || top12.length === 0) return;
    const isLight = theme === "light";

    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top12.map((r) => {
          const prov = r.provider.split(" ")[0];
          const cleanAsset = formatFundAssetClassLabel(r.asset_class);
          const asset = cleanAsset.length > 26 ? `${cleanAsset.slice(0, 24)}…` : cleanAsset;
          return `${prov} · ${asset}`;
        }),
        datasets: [
          {
            label: "Arus Mingguan (Miliar USD)",
            data: top12.map((r) => r.net_flow_usd_b),
            backgroundColor: top12.map((r) =>
              r.net_flow_usd_b >= 0
                ? isLight
                  ? "rgba(5, 150, 105, 0.88)"
                  : "rgba(16, 185, 129, 0.85)"
                : isLight
                ? "rgba(225, 29, 72, 0.82)"
                : "rgba(251, 113, 133, 0.82)"
            ),
            borderRadius: 4,
            maxBarThickness: 16,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 220 },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: isLight ? "rgba(255, 255, 255, 0.98)" : "rgba(10, 16, 30, 0.96)",
            borderColor: isLight ? "rgba(15, 23, 42, 0.14)" : "rgba(148, 163, 184, 0.25)",
            borderWidth: 1,
            padding: 10,
            titleColor: isLight ? "#0f172a" : "#f8fafc",
            bodyColor: isLight ? "#334155" : "#cbd5e1",
            callbacks: {
              label: (ctx) => {
                const v = Number(ctx.raw ?? 0);
                return v < 0 ? ` -$${Math.abs(v).toFixed(2)}B (Keluar)` : ` +$${v.toFixed(2)}B (Masuk)`;
              },
            },
          },
        },
        scales: {
          x: {
            ticks: {
              color: isLight ? "#475569" : "#94a3b8",
              font: { size: 11 },
              callback: (v) => {
                const n = Number(v);
                return n < 0 ? `-$${Math.abs(n)}B` : `$${n}B`;
              },
            },
            grid: { color: isLight ? "rgba(15, 23, 42, 0.08)" : "rgba(148, 163, 184, 0.08)" },
            border: { display: false },
          },
          y: {
            ticks: { color: isLight ? "#0f172a" : "#e2e8f0", font: { size: 11 } },
            grid: { display: false },
            border: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [top12, theme]);

  return (
    <div className="space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Top 12 Arus Dana Terbesar
        </h3>
        <div className="flex items-center gap-3 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-500" /> Masuk
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-rose-500" /> Keluar
          </span>
        </div>
      </div>

      {/* Mobile Zero-Clip Horizontal Bar List */}
      <div className="md:hidden space-y-3">
        {top12.map((r, idx) => {
          const pct = Math.max(4, Math.round((Math.abs(r.net_flow_usd_b) / maxAbs) * 100));
          const pos = r.net_flow_usd_b >= 0;
          const provShort = r.provider.split(" ")[0];
          const cleanLabel = formatFundAssetClassLabel(r.asset_class);
          return (
            <div key={`${r.provider}-${r.asset_class}-${idx}`} className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2 text-xs">
                <div className="flex items-baseline gap-2 min-w-0">
                  <span className="shrink-0 text-[11px] font-medium text-slate-400 w-9">
                    {provShort}
                  </span>
                  <span className="text-slate-100 font-medium truncate">{cleanLabel}</span>
                </div>
                <span
                  className={`shrink-0 font-mono tabular-nums font-semibold ${
                    pos ? "text-emerald-400" : "text-rose-400"
                  }`}
                >
                  {formatUsdBillions(r.net_flow_usd_b)}
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-900 overflow-hidden">
                <div
                  className={`h-full rounded-full ${pos ? "bg-emerald-500" : "bg-rose-500"}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>

      {/* Desktop Chart.js Horizontal Bar Chart */}
      <div className="hidden md:block h-80 w-full">
        <canvas ref={canvasRef} />
      </div>
    </div>
  );
}
