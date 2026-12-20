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
import { cleanTicker, formatUsdBillions } from "@/lib/format";
import type { FlowReconciliationItem, InstrumentItem } from "@/types/radar";

Chart.register(BarController, BarElement, CategoryScale, LinearScale, Tooltip, Legend);

export function RadarScoresChart({ instruments }: { instruments: InstrumentItem[] }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!canvasRef.current || instruments.length === 0) return;
    const top = instruments.slice(0, 10);
    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top.map((i) => cleanTicker(i.ticker)),
        datasets: [
          {
            label: "Peluang",
            data: top.map((i) => i.scores.opportunity_score ?? 0),
            backgroundColor: "rgba(16, 185, 129, 0.85)",
            borderRadius: 5,
            maxBarThickness: 18,
          },
          {
            label: "Momentum",
            data: top.map((i) => i.scores.momentum_score ?? 0),
            backgroundColor: "rgba(56, 189, 248, 0.78)",
            borderRadius: 5,
            maxBarThickness: 18,
          },
          {
            label: "Risiko",
            data: top.map((i) => i.scores.risk_score ?? 0),
            backgroundColor: "rgba(251, 113, 133, 0.68)",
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
              color: "#cbd5e1",
              boxWidth: 9,
              boxHeight: 9,
              usePointStyle: true,
              pointStyle: "circle",
              padding: 16,
              font: { size: 11, family: "Plus Jakarta Sans, sans-serif" },
            },
          },
          tooltip: {
            backgroundColor: "rgba(10, 16, 30, 0.96)",
            borderColor: "rgba(148, 163, 184, 0.25)",
            borderWidth: 1,
            padding: 10,
            titleColor: "#f8fafc",
            bodyColor: "#cbd5e1",
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            max: 100,
            ticks: { color: "#94a3b8", stepSize: 25, font: { size: 11 } },
            grid: { color: "rgba(148, 163, 184, 0.08)" },
            border: { display: false },
          },
          x: {
            ticks: { color: "#e2e8f0", font: { size: 10, weight: 600 }, maxRotation: 35, minRotation: 0 },
            grid: { display: false },
            border: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [instruments]);

  return (
    <div className="h-60 sm:h-56 w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function FlowReconciliationChart({ items }: { items: FlowReconciliationItem[] }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const top12 = useMemo(
    () =>
      [...items]
        .sort((a, b) => Math.abs(b.net_flow_usd_b) - Math.abs(a.net_flow_usd_b))
        .slice(0, 12),
    [items]
  );

  const maxAbs = useMemo(() => {
    const m = Math.max(...top12.map((r) => Math.abs(r.net_flow_usd_b)), 1);
    return m;
  }, [top12]);

  useEffect(() => {
    if (!canvasRef.current || top12.length === 0) return;

    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top12.map((r) => {
          const prov = r.provider.split(" ")[0];
          const asset = r.asset_class.length > 26 ? `${r.asset_class.slice(0, 24)}…` : r.asset_class;
          return `${prov} · ${asset}`;
        }),
        datasets: [
          {
            label: "Arus Mingguan (Miliar USD)",
            data: top12.map((r) => r.net_flow_usd_b),
            backgroundColor: top12.map((r) =>
              r.net_flow_usd_b >= 0 ? "rgba(16, 185, 129, 0.85)" : "rgba(251, 113, 133, 0.82)"
            ),
            borderRadius: 5,
            maxBarThickness: 18,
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
            backgroundColor: "rgba(10, 16, 30, 0.96)",
            borderColor: "rgba(148, 163, 184, 0.25)",
            borderWidth: 1,
            padding: 10,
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
              color: "#94a3b8",
              font: { size: 11 },
              callback: (v) => {
                const n = Number(v);
                return n < 0 ? `-$${Math.abs(n)}B` : `$${n}B`;
              },
            },
            grid: { color: "rgba(148, 163, 184, 0.08)" },
            border: { display: false },
          },
          y: {
            ticks: { color: "#e2e8f0", font: { size: 11 } },
            grid: { display: false },
            border: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [top12]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Top 12 Arus Dana Terbesar
        </h3>
        <div className="flex items-center gap-3 text-xs text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-sm bg-emerald-400/90" /> Masuk
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-sm bg-rose-400/90" /> Keluar
          </span>
        </div>
      </div>

      {/* Mobile Zero-Clip Horizontal Bar List */}
      <div className="md:hidden space-y-2.5">
        {top12.map((r, idx) => {
          const pct = Math.max(5, Math.round((Math.abs(r.net_flow_usd_b) / maxAbs) * 100));
          const pos = r.net_flow_usd_b >= 0;
          const provShort = r.provider.split(" ")[0];
          return (
            <div key={`${r.provider}-${r.asset_class}-${idx}`} className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className="shrink-0 px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 font-mono text-[11px] text-slate-300">
                    {provShort}
                  </span>
                  <span className="text-slate-100 font-medium truncate">{r.asset_class}</span>
                </div>
                <span
                  className={`shrink-0 font-mono tabular-nums font-semibold ${
                    pos ? "text-emerald-400" : "text-rose-400"
                  }`}
                >
                  {formatUsdBillions(r.net_flow_usd_b)}
                </span>
              </div>
              <div className="h-2 rounded-full bg-slate-900 overflow-hidden">
                <div
                  className={`h-full rounded-full ${pos ? "bg-emerald-400/85" : "bg-rose-400/85"}`}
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
