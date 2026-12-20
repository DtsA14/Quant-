"use client";

import React, { useEffect, useRef } from "react";
import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  Tooltip,
} from "chart.js";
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
        labels: top.map((i) => i.ticker.replace(".JK", "")),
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
        plugins: {
          legend: {
            position: "top",
            align: "end",
            labels: {
              color: "#cbd5e1",
              boxWidth: 10,
              boxHeight: 10,
              usePointStyle: true,
              pointStyle: "circle",
              padding: 14,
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
            ticks: { color: "#e2e8f0", font: { size: 11, weight: 600 } },
            grid: { display: false },
            border: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [instruments]);

  return (
    <div className="h-56 w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}

export function FlowReconciliationChart({ items }: { items: FlowReconciliationItem[] }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!canvasRef.current || items.length === 0) return;
    // Sort by absolute weekly flow and show top 12 in a horizontal bar chart so labels never clip
    const top = [...items]
      .sort((a, b) => Math.abs(b.net_flow_usd_b) - Math.abs(a.net_flow_usd_b))
      .slice(0, 12);

    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top.map((r) => {
          const prov = r.provider.split(" ")[0];
          const asset = r.asset_class.length > 26 ? `${r.asset_class.slice(0, 24)}…` : r.asset_class;
          return `${prov} · ${asset}`;
        }),
        datasets: [
          {
            label: "Arus Mingguan (Miliar USD)",
            data: top.map((r) => r.net_flow_usd_b),
            backgroundColor: top.map((r) =>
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
  }, [items]);

  return (
    <div className="h-80 w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}
