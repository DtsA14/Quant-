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
    const top = instruments.slice(0, 12);
    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: top.map((i) => i.ticker),
        datasets: [
          {
            label: "Opportunity",
            data: top.map((i) => i.scores.opportunity_score ?? 0),
            backgroundColor: "rgba(16, 185, 129, 0.85)",
            borderRadius: 4,
          },
          {
            label: "Momentum",
            data: top.map((i) => i.scores.momentum_score ?? 0),
            backgroundColor: "rgba(6, 182, 212, 0.78)",
            borderRadius: 4,
          },
          {
            label: "Risk (Tinggi = Berisiko)",
            data: top.map((i) => i.scores.risk_score ?? 0),
            backgroundColor: "rgba(244, 63, 94, 0.72)",
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#cbd5e1", font: { size: 11 } } },
        },
        scales: {
          y: {
            beginAtZero: true,
            max: 100,
            ticks: { color: "#94a3b8", font: { size: 10 } },
            grid: { color: "#1e2c45" },
          },
          x: {
            ticks: { color: "#cbd5e1", font: { size: 10 } },
            grid: { display: false },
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
    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: items.map((r) => `${r.provider.split(" ")[0]}: ${r.asset_class}`),
        datasets: [
          {
            label: "Weekly Net Flow ($B)",
            data: items.map((r) => r.net_flow_usd_b),
            backgroundColor: items.map((r) =>
              r.net_flow_usd_b >= 0 ? "rgba(16, 185, 129, 0.85)" : "rgba(244, 63, 94, 0.82)"
            ),
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
        },
        scales: {
          y: {
            ticks: {
              color: "#94a3b8",
              font: { size: 10 },
              callback: (v) => `$${v}B`,
            },
            grid: { color: "#1e2c45" },
          },
          x: {
            ticks: { color: "#cbd5e1", font: { size: 10 } },
            grid: { display: false },
          },
        },
      },
    });
    return () => chart.destroy();
  }, [items]);

  return (
    <div className="h-60 w-full">
      <canvas ref={canvasRef} />
    </div>
  );
}
