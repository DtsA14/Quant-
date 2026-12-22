#!/usr/bin/env python3
"""
Global Money Flow & Capital Rotation Radar — Fase 1 Quant Core MVP
==================================================================
Engine deterministik 100% reproducible untuk:
1. Ingestion data makro & flow (FRED, CFTC Socrata API, DefiLlama, yfinance)
2. Kalkulasi teknikal & 3 skenario R:R berbasis ATR (Current, Pullback, Breakout)
3. Modul Bond Math presisi untuk SBN Indonesia seri FR (YTM, Modified Duration, Convexity, R:R)
4. Sistem Scoring 4 Dimensi (Opportunity, Momentum, Risk, Evidence Confidence)
5. Gatekeeper Verdict otomatis + Staleness Guard

Penggunaan:
  Live Mode (butuh koneksi internet & optional FRED_API_KEY di .env):
    python radar_engine.py --base-currency IDR --output radar_snapshot.json

  Demo / Offline Verification Mode (uji seluruh rumus matematika & skema JSON):
    python radar_engine.py --demo --base-currency IDR --output radar_snapshot_demo.json
"""

from __future__ import annotations

import argparse
import calendar
import copy
import csv
import io
import json
import math
import os
import re
import time
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    import requests
except ImportError:
    requests = None

try:
    import yfinance as yf
except Exception:
    yf = None


# ==============================================================================
# 1. KONFIGURASI UNIVERSE (100% AKSESIBEL DARI INDONESIA)
# ==============================================================================

INSTRUMENT_UNIVERSE: List[Dict[str, Any]] = [
    # A. CAPITAL PRESERVATION (Likuiditas Murni, Durasi Sangat Pendek)
    {
        "ticker": "SGOV",
        "name": "iShares 0-3 Month Treasury Bond ETF",
        "bucket": "CAPITAL_PRESERVATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "US_TBILLS",
        "effective_duration": 0.12,
        "sec_yield_pct": 3.99,
        "policy_risk_base": 5,
    },
    {
        "ticker": "IB01.L",
        "name": "iShares $ Treasury Bond 0-1yr UCITS ETF",
        "bucket": "CAPITAL_PRESERVATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "US_TBILLS_UCITS",
        "effective_duration": 0.35,
        "sec_yield_pct": 4.10,
        "policy_risk_base": 5,
    },
    {
        "ticker": "RDPU_IDR",
        "name": "Reksa Dana Pasar Uang IDR (Benchmark Likuiditas Lokal)",
        "bucket": "CAPITAL_PRESERVATION",
        "currency": "IDR",
        "benchmark": None,
        "asset_class": "IDR_MMF",
        "effective_duration": 0.08,
        "sec_yield_pct": 4.85,
        "policy_risk_base": 8,
        "is_parameter_benchmark": True,
    },
    # B. EARLY CAPITAL ROTATION — GLOBAL & KOMODITAS (Via Broker Global / ETF)
    {
        "ticker": "GLD",
        "name": "SPDR Gold Shares ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "DBC",
        "asset_class": "PRECIOUS_METALS",
        "cot_market": "GOLD",
        "policy_risk_base": 15,
    },
    {
        "ticker": "SLV",
        "name": "iShares Silver Trust ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "DBC",
        "asset_class": "PRECIOUS_METALS",
        "cot_market": "SILVER",
        "policy_risk_base": 20,
    },
    {
        "ticker": "COPX",
        "name": "Global X Copper Miners ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "DBC",
        "asset_class": "INDUSTRIAL_METALS",
        "cot_market": "COPPER",
        "policy_risk_base": 25,
    },
    {
        "ticker": "XLE",
        "name": "Energy Select Sector SPDR Fund",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "ENERGY",
        "cot_market": "WTI",
        "policy_risk_base": 30,
    },
    {
        "ticker": "QQQ",
        "name": "Invesco QQQ Trust (Nasdaq-100 ETF)",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "US_TECH_EQUITY",
        "policy_risk_base": 22,
    },
    {
        "ticker": "TLT",
        "name": "iShares 20+ Year Treasury Bond ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "US_LONG_BOND",
        "policy_risk_base": 18,
    },
    {
        "ticker": "VGK",
        "name": "Vanguard FTSE Europe ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "REGIONAL_EQUITY",
        "policy_risk_base": 20,
    },
    {
        "ticker": "MCHI",
        "name": "iShares MSCI China ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "REGIONAL_EQUITY",
        "policy_risk_base": 38,
    },
    {
        "ticker": "EWY",
        "name": "iShares MSCI South Korea ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "REGIONAL_EQUITY",
        "policy_risk_base": 25,
    },
    {
        "ticker": "EWT",
        "name": "iShares MSCI Taiwan ETF",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "REGIONAL_EQUITY",
        "policy_risk_base": 30,
    },
    # B2. EARLY CAPITAL ROTATION — EKUITAS INDONESIA (BEI, IDR)
    {
        "ticker": "ADRO.JK",
        "name": "Alamtri Resources Indonesia Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "AADI.JK",
        "name": "Adaro Andalan Indonesia Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "INCO.JK",
        "name": "Vale Indonesia Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "ANTM.JK",
        "name": "Aneka Tambang Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "PTBA.JK",
        "name": "Bukit Asam Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "TINS.JK",
        "name": "Timah Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 40,
    },
    {
        "ticker": "MDKA.JK",
        "name": "Merdeka Copper Gold Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "MEDC.JK",
        "name": "Medco Energi Internasional Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_COMMODITY",
        "policy_risk_base": 35,
    },
    {
        "ticker": "BMRI.JK",
        "name": "Bank Mandiri (Persero) Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_BANK",
        "policy_risk_base": 55,  # Overhang MSCI Standalone & BI-Rate
    },
    {
        "ticker": "BBCA.JK",
        "name": "Bank Central Asia Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_BANK",
        "policy_risk_base": 55,  # Overhang MSCI Standalone
    },
    {
        "ticker": "BBRI.JK",
        "name": "Bank Rakyat Indonesia (Persero) Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_BANK",
        "policy_risk_base": 55,  # Overhang MSCI Standalone & Kredit Mikro
    },
    {
        "ticker": "BBNI.JK",
        "name": "Bank Negara Indonesia (Persero) Tbk",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "currency": "IDR",
        "benchmark": "^JKSE",
        "asset_class": "IDX_BANK",
        "policy_risk_base": 55,  # Overhang MSCI Standalone & BI-Rate
    },
    # C. SPECULATIVE / ASYMMETRIC OPPORTUNITIES
    {
        "ticker": "MU",
        "name": "Micron Technology Inc.",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "US_SEMICONDUCTOR",
        "policy_risk_base": 35,
    },
    {
        "ticker": "BTC-USD",
        "name": "Bitcoin Spot",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "SPY",
        "asset_class": "CRYPTO",
        "policy_risk_base": 50,
    },
    {
        "ticker": "ETH-USD",
        "name": "Ethereum Spot",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "BTC-USD",
        "asset_class": "CRYPTO",
        "policy_risk_base": 50,
    },
    {
        "ticker": "SOL-USD",
        "name": "Solana Spot",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "BTC-USD",
        "asset_class": "CRYPTO",
        "policy_risk_base": 55,
    },
    {
        "ticker": "ALGO-USD",
        "name": "Algorand Spot",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "BTC-USD",
        "asset_class": "CRYPTO",
        "policy_risk_base": 60,
    },
    {
        "ticker": "NEAR-USD",
        "name": "NEAR Protocol Spot",
        "bucket": "SPECULATIVE_ASYMMETRIC",
        "currency": "USD",
        "benchmark": "BTC-USD",
        "asset_class": "CRYPTO",
        "policy_risk_base": 60,
    },
]

# 14 Emiten BEI dalam Daftar High Shareholding Concentration (HSC) — FTSE Russell / S&P DJI Blacklist
IDX_HSC_BLACKLIST: List[Dict[str, str]] = [
    {"ticker": "BRIS.JK", "sector": "Bank Syariah", "risk": "High Shareholding Concentration — risiko pembekuan/eksklusi bobot indeks global"},
    {"ticker": "MTEL.JK", "sector": "Menara Telekomunikasi", "risk": "Konsentrasi kepemilikan tinggi (free-float terbatas)"},
    {"ticker": "TBIG.JK", "sector": "Menara Telekomunikasi", "risk": "Konsentrasi kepemilikan tinggi — awasi review FTSE/S&P DJI"},
    {"ticker": "MAPI.JK", "sector": "Ritel", "risk": "Flag konsentrasi kepemilikan — volatilitas passive outflow"},
    {"ticker": "TKIM.JK", "sector": "Pulp & Paper", "risk": "Konsentrasi kepemilikan grup tinggi"},
    {"ticker": "MAYA.JK", "sector": "Perbankan", "risk": "Likuiditas free-float sangat terbatas (HSC)"},
    {"ticker": "IMAS.JK", "sector": "Otomotif / Multi-sektor", "risk": "Konsentrasi pemegang saham pengendali tinggi"},
    {"ticker": "MLBI.JK", "sector": "Konsumer", "risk": "Free-float publik sangat kecil (HSC)"},
    {"ticker": "SAME.JK", "sector": "Kesehatan", "risk": "Konsentrasi kepemilikan tinggi"},
    {"ticker": "CLEO.JK", "sector": "Konsumer", "risk": "Konsentrasi pemegang saham tinggi (HSC)"},
    {"ticker": "SSMS.JK", "sector": "Perkebunan", "risk": "Flag HSC — hindari kejar harga tanpa likuiditas jelas"},
    {"ticker": "STAA.JK", "sector": "Perkebunan", "risk": "Konsentrasi kepemilikan tinggi"},
    {"ticker": "TMAS.JK", "sector": "Pelayaran", "risk": "Free-float publik kecil — risiko likuiditas & HSC"},
    {"ticker": "TSPC.JK", "sector": "Farmasi", "risk": "Konsentrasi kepemilikan pengendali tinggi (HSC)"},
]

FRED_SERIES = {
    "ust_2y": ("DGS2", "PERCENT", "PRICE_ACTION"),
    "ust_10y": ("DGS10", "PERCENT", "PRICE_ACTION"),
    "ust_30y": ("DGS30", "PERCENT", "PRICE_ACTION"),
    "curve_10y_2y": ("T10Y2Y", "PERCENT", "PRICE_ACTION"),
    "on_rrp": ("RRPONTSYD", "USD_BILLION", "STOCK"),
    "fed_balance_sheet": ("WALCL", "USD_MILLION", "STOCK"),
    "sofr": ("SOFR", "PERCENT", "PRICE_ACTION"),
    "iorb": ("IORB", "PERCENT", "PRICE_ACTION"),
    "us_hy_oas": ("BAMLH0A0HYM2", "PERCENT", "PRICE_ACTION"),
    "us_ig_oas": ("BAMLC0A0CM", "PERCENT", "PRICE_ACTION"),
}


# ==============================================================================
# 2. DATA PROVENANCE & HELPER UTILS
# ==============================================================================

# Source-specific freshness SLA thresholds (calendar days from observed_at in UTC)
MACRO_SLA_DAYS: Dict[str, int] = {
    "dxy": 4,
    "usdidr": 4,
    "stablecoin_mcap": 4,
    "ust_3m": 5,
    "ust_2y": 5,
    "ust_10y": 5,
    "ust_30y": 5,
    "curve_10y_2y": 5,
    "curve_10y_3m": 5,
    "on_rrp": 5,
    "sofr": 6,
    "effr": 6,
    "sofr_effr_spread_bps": 6,
    "sofr_iorb_spread_bps": 6,
    "ofr_fsi": 7,
    "ofr_credit": 7,
    "ofr_funding": 7,
    "ofr_volatility": 7,
    "ofr_em": 7,
    "us_mmf_ici": 14,
}
CFTC_MAX_AGE_DAYS: int = 21
FLOW_OVERRIDE_DECAY_DAYS: int = 14
# P1.1-02: toleransi AI manual vs hitungan Act/Act (poin % dari par); ~3 hari akrual pada kupon 6-7%
ACCRUED_INTEREST_TOLERANCE_PCT: float = 0.05
FLOW_OVERRIDE_MAX_AGE_DAYS: int = 21
# AQ-08: risk_score >= ambang ini menahan verdict BUY menjadi WATCH
RISK_GATE_THRESHOLD: float = 80.0


def utc_today() -> date:
    """Mengembalikan tanggal hari ini dalam UTC agar evaluasi freshness konsisten lintas timezone."""
    return datetime.now(timezone.utc).date()


def make_provenance_metric(
    metric_id: str,
    dimension: str,
    provider: str,
    value: Optional[float],
    unit: str,
    observation_date: str,
    source_url: str,
    published_at: Optional[str] = None,
    weekly_flow: Optional[float] = None,
    max_stale_days: int = 5,
) -> Dict[str, Any]:
    """Membuat kontrak data provenance seragam dengan 3-timestamp UTC (observed_at, published_at, fetched_at)."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    eff_max_stale = MACRO_SLA_DAYS.get(metric_id, max_stale_days)
    is_stale = True
    if observation_date and value is not None:
        try:
            obs_dt = datetime.strptime(observation_date[:10], "%Y-%m-%d").date()
            age_days = (utc_today() - obs_dt).days
            is_stale = age_days > eff_max_stale
        except ValueError:
            is_stale = True

    return {
        "metric_id": metric_id,
        "dimension": dimension,  # STOCK | FLOW | POSITIONING | PRICE_ACTION
        "provider": provider,
        "value": round(float(value), 4) if value is not None else None,
        "unit": unit,
        "weekly_flow": round(float(weekly_flow), 4) if weekly_flow is not None else None,
        "observation_date": observation_date,
        "observed_at": observation_date or None,
        "published_at": published_at,
        "fetched_at": now_iso,
        "source_url": source_url,
        "is_stale": is_stale,
        "data_freshness": "STALE" if is_stale else "LIVE",
    }


def clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def trading_days_stale(obs_date_str: str, ref_date: Optional[date] = None) -> Tuple[int, bool]:
    """Menghitung selisih hari kerja (Senin-Jumat) dalam UTC untuk Staleness Guard (>2 hari bursa = stale)."""
    ref = ref_date or utc_today()
    obs = datetime.strptime(obs_date_str[:10], "%Y-%m-%d").date()
    if obs >= ref:
        return 0, False
    # Hitung hari kerja antara obs dan ref (tidak termasuk hari libur lokal)
    bdays = int(np.busday_count(obs, ref))
    # Jika hari ini Sabtu/Minggu dan obs adalah Jumat, busday_count = 1 (tidak stale)
    return bdays, bdays > 2


def flow_override_age(raw_ts: Any, ref_date: date) -> Optional[int]:
    """
    P1.1-01: Umur flow_override dalam hari (UTC), atau None bila timestamp kosong, tidak bisa diparse,
    atau bertanggal setelah ref_date. None berarti umur tidak diketahui dan tidak boleh dianggap FRESH.
    """
    raw = str(raw_ts or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", raw))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    age = (ref_date - dt.date()).days
    return age if age >= 0 else None


def combine_evidence_dimensions(dimensions: Dict[str, str]) -> str:
    """
    AQ-08: Gabungkan empat dimensi bukti (price, technical, flow, liquidity) menjadi evidence_confidence.
    HIGH bila semua dimensi HIGH; LOW bila ada dimensi LOW atau tiga dimensi lebih yang lemah; selain itu MEDIUM.
    """
    levels = list(dimensions.values())
    weak = sum(1 for lv in levels if lv != "HIGH")
    if "LOW" in levels or weak >= 3:
        return "LOW"
    return "MEDIUM" if weak else "HIGH"


def apply_buy_guards(verdict: str, risk_score: Optional[float], confidence: str) -> str:
    """AQ-08: BUY tidak boleh bertahan saat risiko ekstrem (atau tidak diketahui) maupun bukti LOW."""
    if not verdict.startswith("BUY"):
        return verdict
    if risk_score is None or risk_score >= RISK_GATE_THRESHOLD or confidence == "LOW":
        return "WATCH"
    return verdict


def reevaluate_carried_forward_metric(
    metric: Dict[str, Any],
    metric_key: str,
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Menghitung ulang freshness metrik makro carry-forward dari observed_at terhadap tanggal UTC aktual."""
    cloned = copy.deepcopy(metric)
    ref = ref_date or utc_today()
    max_age = MACRO_SLA_DAYS.get(metric_key, 5)
    obs_str = str(cloned.get("observed_at") or cloned.get("observation_date") or "")[:10]
    is_stale = True
    if obs_str and cloned.get("value") is not None:
        try:
            obs_dt = datetime.strptime(obs_str, "%Y-%m-%d").date()
            is_stale = (ref - obs_dt).days > max_age
        except ValueError:
            is_stale = True
    cloned["observed_at"] = obs_str or None
    cloned["is_stale"] = is_stale
    cloned["data_freshness"] = "STALE" if is_stale else "CARRIED_FORWARD"
    return cloned


def reevaluate_carried_forward_cftc(
    entry: Dict[str, Any],
    max_stale_days: int = CFTC_MAX_AGE_DAYS,
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Menghitung ulang freshness CFTC COT/TFF carry-forward (hard max 21 hari kalender dari observed_at)."""
    cloned = copy.deepcopy(entry)
    ref = ref_date or utc_today()
    obs_str = str(cloned.get("observed_at") or cloned.get("observation_date") or "")[:10]
    is_stale = True
    if obs_str:
        try:
            obs_dt = datetime.strptime(obs_str, "%Y-%m-%d").date()
            is_stale = (ref - obs_dt).days > max_stale_days
        except ValueError:
            is_stale = True
    cloned["observed_at"] = obs_str or None
    cloned["is_stale"] = is_stale
    cloned["data_freshness"] = "STALE" if is_stale else "CARRIED_FORWARD"
    return cloned


def reevaluate_carried_forward_instrument(
    inst: Dict[str, Any],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Menghitung ulang freshness instrumen carry-forward dari observation_date terhadap tanggal UTC aktual.
    - Jika sudah melewati batas hari bursa -> paksa is_stale=True, confidence='LOW', verdict='WAIT — STALE DATA'.
    - Jika masih dalam batas SLA tapi berasal dari carry-forward -> tandai CARRIED_FORWARD & batasi confidence <= MEDIUM.
    """
    cloned = copy.deepcopy(inst)
    ref = ref_date or utc_today()
    pa = cloned.get("price_action")
    if not isinstance(pa, dict):
        pa = {}
        cloned["price_action"] = pa
    scores = cloned.get("scores")
    if not isinstance(scores, dict):
        scores = {}
        cloned["scores"] = scores

    obs_str = str(pa.get("observed_at") or pa.get("observation_date") or "")[:10]
    if obs_str:
        try:
            bdays, is_stale = trading_days_stale(obs_str, ref_date=ref)
        except ValueError:
            bdays, is_stale = 999, True
    else:
        bdays, is_stale = 999, True

    freshness = "STALE" if is_stale else "CARRIED_FORWARD"
    pa["observed_at"] = obs_str or None
    pa["trading_days_old"] = bdays
    pa["is_stale"] = is_stale
    pa["data_freshness"] = freshness
    cloned["data_freshness"] = freshness

    dims = scores.get("evidence_dimensions")
    if isinstance(dims, dict) and dims:
        dims["price"] = "LOW" if is_stale else "MEDIUM"

    if is_stale:
        scores["evidence_confidence"] = "LOW"
        cloned["verdict"] = "WAIT — STALE DATA"
        cloned["alert_status"] = "STALE_DATA"
    else:
        if isinstance(dims, dict) and dims:
            scores["evidence_confidence"] = combine_evidence_dimensions(dims)
        elif scores.get("evidence_confidence") == "HIGH":
            scores["evidence_confidence"] = "MEDIUM"
        cloned["verdict"] = apply_buy_guards(
            str(cloned.get("verdict") or ""), scores.get("risk_score"), str(scores.get("evidence_confidence"))
        )

    return cloned


# ==============================================================================
# 3. LIVE DATA FETCHERS (FRED, DEFILLAMA, CFTC SOCRATA, YFINANCE)
# ==============================================================================

def _fetch_single_fred(
    key: str,
    series_id: str,
    unit: str,
    dim: str,
    api_key: Optional[str],
) -> Tuple[str, Dict[str, Any]]:
    try:
        if api_key:
            resp = requests.get(
                "https://api.stlouisfed.org/fred/series/observations",
                params={
                    "series_id": series_id,
                    "api_key": api_key,
                    "file_type": "json",
                    "sort_order": "desc",
                    "limit": 10,
                },
                timeout=12,
            )
            resp.raise_for_status()
            obs = [
                (o["date"], float(o["value"]))
                for o in resp.json().get("observations", [])
                if o.get("value") not in (".", None, "")
            ]
            if not obs:
                return key, {"error": "empty observations", "is_stale": True}
            latest_date, val = obs[0]
            prev_val = obs[5][1] if len(obs) > 5 else None
        else:
            # Endpoint CSV publik resmi FRED (gratis tanpa API key; timeout cepat agar tidak menghambat live refresh)
            start_dt = (date.today() - timedelta(days=45)).strftime("%Y-%m-%d")
            resp = requests.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": series_id, "cosd": start_dt},
                headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.1)"},
                timeout=5,
            )
            resp.raise_for_status()
            lines = [ln.strip() for ln in resp.text.splitlines()[1:] if ln.strip()]
            parsed: List[Tuple[str, float]] = []
            for ln in lines:
                parts = ln.split(",")
                if len(parts) >= 2 and parts[1] not in ("", "."):
                    try:
                        parsed.append((parts[0][:10], float(parts[1])))
                    except ValueError:
                        continue
            if not parsed:
                return key, {"error": "empty fredgraph csv", "is_stale": True}
            latest_date, val = parsed[-1]
            prev_val = parsed[-6][1] if len(parsed) > 5 else None

        weekly_chg = (val - prev_val) if prev_val is not None else None
        return key, make_provenance_metric(
            metric_id=key,
            dimension=dim,
            provider="FRED" if api_key else "FRED_PUBLIC_CSV",
            value=val,
            unit=unit,
            observation_date=latest_date,
            source_url=f"https://fred.stlouisfed.org/series/{series_id}",
            weekly_flow=weekly_chg,
            max_stale_days=10,
        )
    except Exception as exc:
        return key, {"error": str(exc), "is_stale": True}


def fetch_fred_macro(api_key: Optional[str]) -> Dict[str, Any]:
    """Menarik 10 seri makro & pipa likuiditas AS dari FRED (API resmi jika ada key, otomatis fallback ke FRED Public CSV)."""
    if requests is None:
        return {"_status": "SKIPPED_NO_REQUESTS"}

    from concurrent.futures import ThreadPoolExecutor

    results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(_fetch_single_fred, key, series_id, unit, dim, api_key)
            for key, (series_id, unit, dim) in FRED_SERIES.items()
        ]
        for fut in futures:
            k, v = fut.result()
            results[k] = v
    return results


def fetch_defillama_stablecoins() -> Dict[str, Any]:
    """Menarik total kapitalisasi stablecoin global (Stock) & perubahan 7D/30D/90D (Flow)."""
    url = "https://stablecoins.llama.fi/stablecoincharts/all"
    if requests is None:
        return {"error": "requests library tidak tersedia"}
    try:
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        rows = resp.json()
        if not rows:
            return {"error": "Data DefiLlama kosong"}

        def get_mcap(row: Dict[str, Any]) -> float:
            return float(row.get("totalCirculatingUSD", {}).get("peggedUSD", 0.0)) / 1e9

        latest = rows[-1]
        latest_mcap = get_mcap(latest)
        obs_date = datetime.fromtimestamp(int(latest["date"]), tz=timezone.utc).strftime("%Y-%m-%d")
        mcap_7d = get_mcap(rows[-8]) if len(rows) >= 8 else latest_mcap
        mcap_30d = get_mcap(rows[-31]) if len(rows) >= 31 else latest_mcap
        mcap_90d = get_mcap(rows[-91]) if len(rows) >= 91 else latest_mcap
        ath_mcap = max(get_mcap(r) for r in rows[-365:])

        metric = make_provenance_metric(
            metric_id="global_stablecoin_mcap",
            dimension="STOCK",
            provider="DefiLlama",
            value=latest_mcap,
            unit="USD_BILLION",
            observation_date=obs_date,
            source_url="https://defillama.com/stablecoins",
            weekly_flow=latest_mcap - mcap_7d,
            max_stale_days=3,
        )
        metric["change_30d_usd_b"] = round(latest_mcap - mcap_30d, 2)
        metric["change_90d_usd_b"] = round(latest_mcap - mcap_90d, 2)
        metric["drawdown_from_1y_ath_pct"] = round(((latest_mcap - ath_mcap) / ath_mcap) * 100.0, 2)
        return metric
    except Exception as exc:
        return {"error": str(exc), "is_stale": True}


def _cot_minmax_index(series: List[float], window: int) -> Optional[float]:
    """
    QA-10: Larry Williams Min-Max Range COT Index (0-100).
    Hanya dihitung jika jumlah observasi >= window (52 untuk 52W, 156 untuk 3Y); jika kurang -> None.
    """
    if len(series) < window:
        return None
    sub = series[:window]
    lo, hi = min(sub), max(sub)
    return 50.0 if hi == lo else round(((series[0] - lo) / (hi - lo)) * 100.0, 1)


def _cot_empirical_percentile(series: List[float], window: int) -> Optional[float]:
    """
    QA-10: Empirical Percentile Rank (0-100%) — persentase observasi dalam window yang <= nilai terbaru.
    Hanya dihitung jika jumlah observasi >= window; tahan terhadap outlier tunggal.
    """
    if len(series) < window:
        return None
    sub = series[:window]
    cur = series[0]
    return round((sum(1 for v in sub if v <= cur) / len(sub)) * 100.0, 1)


def _sort_cftc_rows_desc(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    P1.1-03: Urutkan laporan CFTC terbaru dulu di sisi Python agar series[0] tidak bergantung pada urutan respons Socrata.
    Baris tanpa tanggal valid dibuang karena posisinya dalam deret waktu tidak bisa dipastikan.
    """
    dated: List[Tuple[date, Dict[str, Any]]] = []
    for r in rows:
        try:
            dated.append((datetime.strptime(str(r.get("report_date_as_yyyy_mm_dd") or "")[:10], "%Y-%m-%d").date(), r))
        except ValueError:
            continue
    dated.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in dated]


def fetch_cftc_cot_disaggregated() -> Dict[str, Any]:
    """
    Menarik data CFTC Disaggregated Futures via Socrata API publik (gratis, tanpa API key)
    untuk menghitung Min-Max COT Index (Williams Range) & Empirical Percentile Rank 52-Minggu & 3-Tahun (156W)
    Managed Money vs Producers/Hedgers.
    Dataset ID resmi CFTC Disaggregated Futures Only: 72hh-3qpy
    """
    if requests is None:
        return {"error": "requests library tidak tersedia"}

    # Gunakan kode kontrak resmi CFTC (cftc_contract_market_code) agar kebal jika CFTC mengganti nama teks kontrak (seperti WTI pada 2022)
    markets = {
        "GOLD": "088691",
        "SILVER": "084691",
        "COPPER": "085692",
        "WTI": "067651",
        "NATGAS": "023651",
    }
    endpoint = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
    out: Dict[str, Any] = {}
    fetched_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for code, contract_code in markets.items():
        try:
            resp = requests.get(
                endpoint,
                params={
                    "$where": f"cftc_contract_market_code='{contract_code}'",
                    "$order": "report_date_as_yyyy_mm_dd DESC",
                    "$limit": 160,
                },
                timeout=20,
            )
            resp.raise_for_status()
            rows = _sort_cftc_rows_desc(resp.json())
            if len(rows) < 10:
                continue

            mm_nets = [float(r["m_money_positions_long_all"]) - float(r["m_money_positions_short_all"]) for r in rows]
            prod_nets = [float(r["prod_merc_positions_long"]) - float(r["prod_merc_positions_short"]) for r in rows]
            n_obs = len(rows)

            mm_52w = _cot_minmax_index(mm_nets, 52)
            pr_52w = _cot_minmax_index(prod_nets, 52)
            mm_3y = _cot_minmax_index(mm_nets, 156)
            pr_3y = _cot_minmax_index(prod_nets, 156)
            mm_pct_52w = _cot_empirical_percentile(mm_nets, 52)
            pr_pct_52w = _cot_empirical_percentile(prod_nets, 52)
            mm_pct_3y = _cot_empirical_percentile(mm_nets, 156)
            pr_pct_3y = _cot_empirical_percentile(prod_nets, 156)

            obs_date = rows[0]["report_date_as_yyyy_mm_dd"][:10]
            try:
                obs_dt = datetime.strptime(obs_date, "%Y-%m-%d").date()
                is_stale = (utc_today() - obs_dt).days > CFTC_MAX_AGE_DAYS
            except Exception:
                is_stale = True

            out[code] = {
                "dimension": "POSITIONING",
                "provider": "CFTC_SOCRATA",
                "contract_code": contract_code,
                "index_methodology": "MIN_MAX_RANGE_INDEX",
                "history_weeks": n_obs,
                "history_status_52w": "FULL" if n_obs >= 52 else "INSUFFICIENT_HISTORY",
                "history_status_3y": "FULL" if n_obs >= 156 else "INSUFFICIENT_HISTORY",
                "observation_date": obs_date,
                "observed_at": obs_date,
                "fetched_at": fetched_at_utc,
                "is_stale": is_stale,
                "data_freshness": "STALE" if is_stale else "LIVE",
                "managed_money_net": round(mm_nets[0], 0),
                "managed_money_52w_index": mm_52w,
                "managed_money_3y_index": mm_3y,
                "managed_money_52w_percentile": mm_pct_52w,
                "managed_money_3y_percentile": mm_pct_3y,
                "producers_net": round(prod_nets[0], 0),
                "producers_52w_index": pr_52w,
                "producers_3y_index": pr_3y,
                "producers_52w_percentile": pr_pct_52w,
                "producers_3y_percentile": pr_pct_3y,
                "divergence_score": round(pr_52w - mm_52w, 1) if (pr_52w is not None and mm_52w is not None) else None,
                "divergence_3y_score": round(pr_3y - mm_3y, 1) if (pr_3y is not None and mm_3y is not None) else None,
                "source_url": "https://publicreporting.cftc.gov/",
            }
        except Exception as exc:
            out[code] = {"error": str(exc), "is_stale": True}
    return out


def fetch_us_treasury_yield_curve() -> Dict[str, Any]:
    """
    Menarik Daily Treasury Par Yield Curve resmi dari US Dept. of the Treasury (CSV publik gratis tanpa API key).
    Menghasilkan ust_3m, ust_2y, ust_10y, ust_30y, dan curve_10y_2y lengkap dengan weekly_flow 5 hari kerja.
    """
    if requests is None:
        return {}
    out: Dict[str, Any] = {}
    years = [date.today().year, date.today().year - 1]
    rows: List[Tuple[str, Dict[str, str]]] = []
    source_url = ""

    for yr in years:
        url = (
            f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"daily-treasury-rates.csv/{yr}/all?type=daily_treasury_yield_curve"
            f"&field_tdr_date_value={yr}&page&_format=csv"
        )
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"},
                timeout=12,
            )
            if not resp.ok or "Date" not in resp.text[:100]:
                continue
            reader = csv.DictReader(io.StringIO(resp.text))
            parsed_yr: List[Tuple[str, Dict[str, str]]] = []
            for row in reader:
                dt_raw = (row.get("Date") or "").strip()
                if not dt_raw:
                    continue
                try:
                    iso_dt = datetime.strptime(dt_raw, "%m/%d/%Y").strftime("%Y-%m-%d")
                    parsed_yr.append((iso_dt, row))
                except ValueError:
                    continue
            if parsed_yr:
                rows = sorted(parsed_yr, key=lambda x: x[0])
                source_url = url
                break
        except Exception:
            continue

    if not rows:
        return out

    latest_date, latest_row = rows[-1]
    prev_row = rows[-6][1] if len(rows) > 5 else None

    def _f(r: Optional[Dict[str, str]], col: str) -> Optional[float]:
        if not r:
            return None
        raw = (r.get(col) or "").strip()
        try:
            return float(raw) if raw else None
        except ValueError:
            return None

    col_map = [
        ("ust_3m", "3 Mo"),
        ("ust_2y", "2 Yr"),
        ("ust_10y", "10 Yr"),
        ("ust_30y", "30 Yr"),
    ]
    for metric_id, col in col_map:
        val = _f(latest_row, col)
        prev_val = _f(prev_row, col)
        if val is not None:
            out[metric_id] = make_provenance_metric(
                metric_id=metric_id,
                dimension="PRICE_ACTION",
                provider="US_TREASURY",
                value=val,
                unit="PERCENT",
                observation_date=latest_date,
                source_url=source_url,
                weekly_flow=(val - prev_val) if prev_val is not None else None,
                max_stale_days=6,
            )

    if "ust_10y" in out and "ust_2y" in out:
        c_now = out["ust_10y"]["value"] - out["ust_2y"]["value"]
        p10, p2 = _f(prev_row, "10 Yr"), _f(prev_row, "2 Yr")
        c_prev = (p10 - p2) if (p10 is not None and p2 is not None) else None
        out["curve_10y_2y"] = make_provenance_metric(
            metric_id="curve_10y_2y",
            dimension="PRICE_ACTION",
            provider="US_TREASURY_DERIVED",
            value=c_now,
            unit="PERCENT",
            observation_date=latest_date,
            source_url=source_url,
            weekly_flow=(c_now - c_prev) if c_prev is not None else None,
            max_stale_days=6,
        )
    return out


def fetch_nyfed_rates_and_rrp() -> Dict[str, Any]:
    """
    Menarik SOFR, EFFR, SOFR-EFFR spread, dan ON RRP langsung dari NY Fed Markets API (resmi, gratis, tanpa API key).
    """
    if requests is None:
        return {}
    out: Dict[str, Any] = {}
    headers = {"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"}

    # 1. SOFR & EFFR
    for metric_id, path, page_url in [
        ("sofr", "secured/sofr/last/7.json", "https://www.newyorkfed.org/markets/reference-rates/sofr"),
        ("effr", "unsecured/effr/last/7.json", "https://www.newyorkfed.org/markets/reference-rates/effr"),
    ]:
        try:
            resp = requests.get(f"https://markets.newyorkfed.org/api/rates/{path}", headers=headers, timeout=10)
            if not resp.ok:
                continue
            rates = resp.json().get("refRates") or []
            valid = [r for r in rates if r.get("percentRate") is not None and r.get("effectiveDate")]
            if not valid:
                continue
            valid.sort(key=lambda r: r["effectiveDate"])
            latest = valid[-1]
            prev = valid[-6] if len(valid) > 5 else valid[0]
            val = float(latest["percentRate"])
            prev_val = float(prev["percentRate"])
            out[metric_id] = make_provenance_metric(
                metric_id=metric_id,
                dimension="PRICE_ACTION",
                provider="NY_FED",
                value=val,
                unit="PERCENT",
                observation_date=str(latest["effectiveDate"])[:10],
                source_url=page_url,
                weekly_flow=(val - prev_val) if len(valid) > 1 else None,
                max_stale_days=6,
            )
        except Exception:
            continue

    if "sofr" in out and "effr" in out:
        spread_bps = round((out["sofr"]["value"] - out["effr"]["value"]) * 100.0, 1)
        out["sofr_effr_spread_bps"] = make_provenance_metric(
            metric_id="sofr_effr_spread_bps",
            dimension="PRICE_ACTION",
            provider="NY_FED_DERIVED",
            value=spread_bps,
            unit="BPS",
            observation_date=out["sofr"]["observation_date"],
            source_url="https://www.newyorkfed.org/markets/reference-rates/sofr",
            max_stale_days=6,
        )

    # 2. ON RRP (Overnight Reverse Repo)
    try:
        start_dt = (date.today() - timedelta(days=21)).strftime("%Y-%m-%d")
        resp = requests.get(
            "https://markets.newyorkfed.org/api/rp/reverserepo/propositions/search.json",
            params={"startDate": start_dt},
            headers=headers,
            timeout=10,
        )
        if resp.ok:
            ops = resp.json().get("repo", {}).get("operations") or []
            rrp_ops = [
                op for op in ops
                if "reverse repo" in str(op.get("operationType", "")).lower()
                and op.get("totalAmtAccepted") is not None
                and op.get("operationDate")
            ]
            if rrp_ops:
                rrp_ops.sort(key=lambda x: x["operationDate"])
                latest = rrp_ops[-1]
                prev = rrp_ops[-6] if len(rrp_ops) > 5 else rrp_ops[0]
                val_b = float(latest["totalAmtAccepted"]) / 1e9
                prev_b = float(prev["totalAmtAccepted"]) / 1e9
                out["on_rrp"] = make_provenance_metric(
                    metric_id="on_rrp",
                    dimension="STOCK",
                    provider="NY_FED",
                    value=val_b,
                    unit="USD_BILLION",
                    observation_date=str(latest["operationDate"])[:10],
                    source_url="https://www.newyorkfed.org/markets/desk-operations/reverse-repo",
                    weekly_flow=(val_b - prev_b) if len(rrp_ops) > 1 else None,
                    max_stale_days=6,
                )
    except Exception:
        pass
    return out


def fetch_ofr_fsi() -> Dict[str, Any]:
    """
    Menarik Office of Financial Research (OFR) Financial Stress Index resmi (CSV publik gratis tanpa API key).
    Menyediakan indeks stres sistemik global + sub-indeks Credit, Funding, Volatility, dan Emerging Markets.
    """
    if requests is None:
        return {}
    url = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"
    out: Dict[str, Any] = {}
    resp = None
    for attempt in range(2):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"}, timeout=16)
            if r.ok and "OFR FSI" in r.text[:200]:
                resp = r
                break
        except Exception:
            pass
        if attempt == 0:
            time.sleep(0.8)
    if resp is None:
        return out
    try:
        reader = csv.DictReader(io.StringIO(resp.text))
        rows = [r for r in reader if (r.get("Date") or "").strip() and (r.get("OFR FSI") or "").strip()]
        if not rows:
            return out
        latest = rows[-1]
        prev = rows[-6] if len(rows) > 5 else None
        obs_date = latest["Date"].strip()[:10]

        def _f(r: Optional[Dict[str, str]], col: str) -> Optional[float]:
            if not r:
                return None
            raw = (r.get(col) or "").strip()
            try:
                return float(raw) if raw else None
            except ValueError:
                return None

        for metric_id, col in [
            ("ofr_fsi", "OFR FSI"),
            ("ofr_credit", "Credit"),
            ("ofr_funding", "Funding"),
            ("ofr_volatility", "Volatility"),
            ("ofr_em", "Emerging markets"),
        ]:
            val = _f(latest, col)
            prev_val = _f(prev, col)
            if val is not None:
                out[metric_id] = make_provenance_metric(
                    metric_id=metric_id,
                    dimension="PRICE_ACTION",
                    provider="OFR_TREASURY",
                    value=val,
                    unit="INDEX",
                    observation_date=obs_date,
                    source_url="https://www.financialresearch.gov/financial-stress-index/",
                    weekly_flow=(val - prev_val) if prev_val is not None else None,
                    max_stale_days=8,
                )
    except Exception:
        pass
    return out


def fetch_cftc_tff_financial() -> Dict[str, Any]:
    """
    Menarik data CFTC Traders in Financial Futures (TFF) via Socrata API publik (dataset gpe5-46if, tanpa API key)
    untuk S&P 500 E-mini, UST 10Y Note, dan UST 2Y Note (Min-Max COT Index & Empirical Percentile Rank).
    """
    if requests is None:
        return {}
    markets = {
        "SP500_EMINI": "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
        "UST_10Y": "UST 10Y NOTE - CHICAGO BOARD OF TRADE",
        "UST_2Y": "UST 2Y NOTE - CHICAGO BOARD OF TRADE",
    }
    endpoint = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
    out: Dict[str, Any] = {}
    fetched_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for code, market_name in markets.items():
        try:
            resp = requests.get(
                endpoint,
                params={
                    "$where": f"market_and_exchange_names='{market_name}'",
                    "$order": "report_date_as_yyyy_mm_dd DESC",
                    "$limit": 160,
                },
                timeout=15,
            )
            resp.raise_for_status()
            rows = _sort_cftc_rows_desc(resp.json())
            if len(rows) < 10:
                continue
            am_nets = [float(r["asset_mgr_positions_long"]) - float(r["asset_mgr_positions_short"]) for r in rows]
            lev_nets = [float(r["lev_money_positions_long"]) - float(r["lev_money_positions_short"]) for r in rows]
            n_obs = len(rows)
            am_52w = _cot_minmax_index(am_nets, 52)
            lev_52w = _cot_minmax_index(lev_nets, 52)
            am_3y = _cot_minmax_index(am_nets, 156)
            lev_3y = _cot_minmax_index(lev_nets, 156)
            am_pct_52w = _cot_empirical_percentile(am_nets, 52)
            lev_pct_52w = _cot_empirical_percentile(lev_nets, 52)
            am_pct_3y = _cot_empirical_percentile(am_nets, 156)
            lev_pct_3y = _cot_empirical_percentile(lev_nets, 156)
            obs_date = rows[0]["report_date_as_yyyy_mm_dd"][:10]
            try:
                obs_dt = datetime.strptime(obs_date, "%Y-%m-%d").date()
                is_stale = (utc_today() - obs_dt).days > CFTC_MAX_AGE_DAYS
            except Exception:
                is_stale = True
            out[code] = {
                "dimension": "POSITIONING",
                "provider": "CFTC_TFF_SOCRATA",
                "index_methodology": "MIN_MAX_RANGE_INDEX",
                "history_weeks": n_obs,
                "history_status_52w": "FULL" if n_obs >= 52 else "INSUFFICIENT_HISTORY",
                "history_status_3y": "FULL" if n_obs >= 156 else "INSUFFICIENT_HISTORY",
                "observation_date": obs_date,
                "observed_at": obs_date,
                "fetched_at": fetched_at_utc,
                "is_stale": is_stale,
                "data_freshness": "STALE" if is_stale else "LIVE",
                "asset_mgr_net": round(am_nets[0], 0),
                "asset_mgr_52w_index": am_52w,
                "asset_mgr_3y_index": am_3y,
                "asset_mgr_52w_percentile": am_pct_52w,
                "asset_mgr_3y_percentile": am_pct_3y,
                "lev_funds_net": round(lev_nets[0], 0),
                "lev_funds_52w_index": lev_52w,
                "lev_funds_3y_index": lev_3y,
                "lev_funds_52w_percentile": lev_pct_52w,
                "lev_funds_3y_percentile": lev_pct_3y,
                "divergence_score": round(am_52w - lev_52w, 1) if (am_52w is not None and lev_52w is not None) else None,
                "source_url": "https://publicreporting.cftc.gov/",
            }
        except Exception as exc:
            out[code] = {"error": str(exc), "is_stale": True}
    return out


def fetch_ohlcv_http_single(ticker: str, period: str = "1y") -> Optional[pd.DataFrame]:
    """Penarik OHLCV ringan langsung via Yahoo Chart JSON API (tanpa dependensi sqlite3/yfinance)."""
    if requests is None:
        return None
    resp = None
    for attempt, host in enumerate(("query1.finance.yahoo.com", "query2.finance.yahoo.com")):
        try:
            r = requests.get(
                f"https://{host}/v8/finance/chart/{ticker}",
                params={"range": period, "interval": "1d", "includePrePost": "false"},
                headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"},
                timeout=14,
            )
            if r.ok:
                resp = r
                break
        except Exception:
            pass
        if attempt == 0:
            time.sleep(0.5)
    if resp is None:
        return None
    try:
        chart = resp.json().get("chart", {})
        results = chart.get("result") or []
        if not results:
            return None
        res = results[0]
        meta = res.get("meta") or {}
        gmtoff = int(meta.get("gmtoffset") or 0)
        timestamps = res.get("timestamp") or []
        quote = (res.get("indicators", {}).get("quote") or [{}])[0]
        if not timestamps or not quote:
            return None
        idx = pd.to_datetime([int(t) + gmtoff for t in timestamps], unit="s", utc=True).tz_convert(None).normalize()
        df = pd.DataFrame(
            {
                "Open": quote.get("open"),
                "High": quote.get("high"),
                "Low": quote.get("low"),
                "Close": quote.get("close"),
                "Volume": quote.get("volume"),
            },
            index=idx,
        )
        df = df[~df.index.duplicated(keep="last")].dropna(subset=["Open", "High", "Low", "Close"]).sort_index()
        df["Volume"] = df["Volume"].fillna(0.0)

        # Yahoo Chart API sering meninggalkan bar harian terbaru sebagai null di array quote[]
        # selama berjam-jam setelah tutup bursa, padahal meta.regularMarketPrice & regularMarketTime sudah terisi!
        reg_price = meta.get("regularMarketPrice")
        reg_time = meta.get("regularMarketTime")
        if reg_price is not None and reg_time is not None and len(df) >= 2:
            try:
                rp = float(reg_price)
                rt = int(reg_time)
                if rp > 0 and rt > 0:
                    reg_date = pd.to_datetime(rt + gmtoff, unit="s", utc=True).tz_convert(None).normalize()
                    last_date = df.index[-1]
                    raw_high = meta.get("regularMarketDayHigh")
                    raw_low = meta.get("regularMarketDayLow")
                    day_high = float(raw_high) if (raw_high is not None and float(raw_high) > 0) else rp
                    day_low = float(raw_low) if (raw_low is not None and float(raw_low) > 0) else rp
                    day_high = max(day_high, rp)
                    day_low = min(day_low, rp)
                    day_vol = float(meta.get("regularMarketVolume") or 0.0)
                    if reg_date > last_date:
                        prev_close = float(df["Close"].iloc[-1])
                        day_open = min(max(prev_close, day_low), day_high)
                        df.loc[reg_date] = [day_open, day_high, day_low, rp, day_vol]
                    elif reg_date == last_date:
                        cur_high = float(df.loc[reg_date, "High"])
                        cur_low = float(df.loc[reg_date, "Low"])
                        cur_vol = float(df.loc[reg_date, "Volume"])
                        df.loc[reg_date, "High"] = max(cur_high, day_high)
                        df.loc[reg_date, "Low"] = min(cur_low, day_low)
                        df.loc[reg_date, "Close"] = rp
                        if day_vol > cur_vol:
                            df.loc[reg_date, "Volume"] = day_vol
            except Exception:
                pass

        return df if len(df) >= 30 else None
    except Exception:
        return None


def fetch_ohlcv_yfinance(tickers: List[str], period: str = "1y") -> Dict[str, pd.DataFrame]:
    """Menarik data OHLCV harian 1 tahun secara paralel (HTTP ringan utama agar aman di Cloud Run, fallback yfinance)."""
    from concurrent.futures import ThreadPoolExecutor

    def _one(tk: str) -> Tuple[str, Optional[pd.DataFrame]]:
        df = fetch_ohlcv_http_single(tk, period=period)
        if df is not None:
            return tk, df
        if yf is None:
            return tk, None
        try:
            df_yf = yf.download(tk, period=period, interval="1d", progress=False, auto_adjust=True)
            if df_yf is None or df_yf.empty:
                return tk, None
            if isinstance(df_yf.columns, pd.MultiIndex):
                df_yf.columns = df_yf.columns.get_level_values(0)
            df_yf = df_yf[["Open", "High", "Low", "Close", "Volume"]].dropna()
            return tk, (df_yf if len(df_yf) >= 30 else None)
        except Exception:
            return tk, None

    data_map: Dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for tk, df in pool.map(_one, tickers):
            if df is not None:
                data_map[tk] = df
    return data_map


# ==============================================================================
# 4. MODUL BOND MATH PRESISI UNTUK SBN INDONESIA SERI FR
# ==============================================================================

def _shift_months(d: date, delta_months: int) -> date:
    """Menggeser tanggal secara akurat sebanyak delta_months bulan dengan clamp akhir bulan."""
    total_m = (d.year * 12 + (d.month - 1)) + delta_months
    y, m0 = divmod(total_m, 12)
    m = m0 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, last_day))


def calculate_sbn_bond_math(
    series_code: str,
    clean_price_pct: float,
    coupon_rate_pct: float,
    maturity_date_str: str,
    settlement_date_str: str,
    tax_rate: float = 0.10,
    target_yield_bps: float = -75.0,
    stop_yield_bps: float = 50.0,
    freq: int = 2,
    horizon_months: int = 12,
    accrued_interest_pct: Optional[float] = None,
    foreign_holding_idr_t: Optional[float] = None,
    foreign_mom_change_idr_t: Optional[float] = None,
    source_url: str = "https://www.djppr.kemenkeu.go.id/",
) -> Dict[str, Any]:
    """
    Kalkulator Bond Math presisi (Act/Act ICMA) untuk obligasi kupon tetap (SBN seri FR).
    - AQ-04/AQ-05: Jadwal kupon aktual mundur dari tanggal jatuh tempo, fractional period (w),
      solver YTM pada Dirty Price (bisection terjamin konvergen), serta Macaulay/Modified Duration & Convexity berbasis Dirty Price.
    - AQ-06: Memisahkan tegas same-horizon instant price R:R (`risk_reward_ratio`) dari
      carry-to-shock ratio (`carry_to_mtm_shock_ratio`) & total return horizon penuh (`stop_horizon_total_return_net_pct`).
    - Adversarial guards B01–B08: clean_price > 0, coupon >= 0, settle < maturity, AI wajar, horizon <= maturity, extreme yield stability.
    """
    if clean_price_pct is None or not math.isfinite(clean_price_pct) or clean_price_pct <= 0:
        raise ValueError("Clean price harus bernilai positif (> 0).")
    if coupon_rate_pct is None or not math.isfinite(coupon_rate_pct) or coupon_rate_pct < 0:
        raise ValueError("Tingkat kupon tidak boleh negatif.")
    if freq not in (1, 2, 4, 12):
        raise ValueError("Frekuensi kupon harus 1, 2, 4, atau 12 kali per tahun.")
    if tax_rate < 0.0 or tax_rate >= 1.0:
        raise ValueError("Tarif pajak harus berada di rentang [0, 1).")
    if stop_yield_bps <= 0:
        raise ValueError("Stop yield shift (bps) harus bernilai positif (kenaikan yield = penurunan harga).")
    if horizon_months <= 0:
        raise ValueError("Horizon investasi (bulan) harus lebih besar dari 0.")

    settle = datetime.strptime(settlement_date_str, "%Y-%m-%d").date()
    mat = datetime.strptime(maturity_date_str, "%Y-%m-%d").date()
    days_to_mat = (mat - settle).days
    if days_to_mat <= 0:
        raise ValueError("Tanggal jatuh tempo harus lebih besar dari tanggal settlement.")
    years_to_mat = days_to_mat / 365.25

    face = 100.0
    c_per_period = (coupon_rate_pct / 100.0) * face / freq
    step_months = 12 // freq

    # Generate jadwal kupon aktual mundur dari tanggal jatuh tempo sampai <= settlement (Act/Act ICMA)
    future_cpns: List[date] = []
    k_step = 0
    while True:
        cpn_dt = _shift_months(mat, -k_step * step_months)
        if cpn_dt > settle:
            future_cpns.append(cpn_dt)
            k_step += 1
        else:
            prev_cpn = cpn_dt
            break
        if k_step > 600:
            raise ValueError("Jadwal kupon melebihi batas maksimum 600 periode.")

    future_cpns.reverse()
    n_coupons = len(future_cpns)
    next_cpn = future_cpns[0]
    days_in_period = max(1, (next_cpn - prev_cpn).days)
    days_accrued = max(0, (settle - prev_cpn).days)
    days_to_next = max(0, (next_cpn - settle).days)
    w = 1.0 if settle == prev_cpn else (days_to_next / days_in_period)

    computed_ai = c_per_period * (days_accrued / days_in_period)
    ai_source = "COMPUTED_ACT_ACT_ICMA"
    ai_deviation: Optional[float] = None
    ai_warning: Optional[str] = None
    if accrued_interest_pct is None:
        eff_ai = computed_ai
    else:
        if not math.isfinite(accrued_interest_pct) or accrued_interest_pct < 0:
            raise ValueError("Accrued interest tidak boleh negatif.")
        max_ai = (c_per_period * 1.10) if c_per_period > 0 else 0.0
        if accrued_interest_pct > max_ai + 1e-6:
            raise ValueError(f"Accrued interest ({accrued_interest_pct:.3f}%) melebihi satu periode kupon ({c_per_period:.3f}%).")
        eff_ai = float(accrued_interest_pct)
        # P1.1-02: AI manual tetap dipakai, tetapi asal & penyimpangannya wajib terlihat
        ai_source = "MANUAL_INPUT"
        ai_deviation = eff_ai - computed_ai
        if abs(ai_deviation) > ACCRUED_INTEREST_TOLERANCE_PCT:
            ai_warning = (
                f"Accrued interest manual ({eff_ai:.3f}%) menyimpang {ai_deviation:+.3f} poin dari perhitungan "
                f"Act/Act ICMA ({computed_ai:.3f}%) — YTM, durasi & R:R memakai angka manual."
            )

    dirty_price_pct = clean_price_pct + eff_ai

    def pv_dirty(ytm_annual: float) -> float:
        r_p = ytm_annual / freq
        if r_p <= -0.999:
            return float("inf")
        pv_c = sum(c_per_period / ((1.0 + r_p) ** (w + idx)) for idx in range(n_coupons))
        pv_f = face / ((1.0 + r_p) ** (w + n_coupons - 1))
        return pv_c + pv_f

    # Solve YTM pada Dirty Price via bracketed bisection (monoton & terjamin konvergen)
    y_lo, y_hi = -0.50, 5.00
    f_lo = pv_dirty(y_lo) - dirty_price_pct
    f_hi = pv_dirty(y_hi) - dirty_price_pct
    if f_lo < 0 or f_hi > 0:
        raise ValueError("YTM solver gagal konvergen: harga/kupon berada di luar rentang yield wajar [-50%, 500%].")

    for _ in range(120):
        y_mid = 0.5 * (y_lo + y_hi)
        f_mid = pv_dirty(y_mid) - dirty_price_pct
        if abs(f_mid) < 1e-10 or (y_hi - y_lo) < 1e-12:
            ytm = y_mid
            break
        if f_mid > 0:
            y_lo = y_mid
        else:
            y_hi = y_mid
    else:
        ytm = 0.5 * (y_lo + y_hi)

    if abs(pv_dirty(ytm) - dirty_price_pct) > 1e-4:
        raise ValueError("YTM solver tidak mencapai toleransi konvergensi.")

    # Macaulay Duration, Modified Duration & Convexity berbasis Dirty Price & fractional schedule
    r = ytm / freq
    mac_num = sum(((w + idx) / freq) * (c_per_period / ((1.0 + r) ** (w + idx))) for idx in range(n_coupons))
    mac_num += ((w + n_coupons - 1) / freq) * (face / ((1.0 + r) ** (w + n_coupons - 1)))
    mac_dur = mac_num / dirty_price_pct
    mod_dur = mac_dur / (1.0 + r)

    conv_num = sum(
        ((w + idx) * (w + idx + 1.0)) * (c_per_period / ((1.0 + r) ** (w + idx + 2.0)))
        for idx in range(n_coupons)
    )
    conv_num += ((w + n_coupons - 1.0) * (w + n_coupons)) * (face / ((1.0 + r) ** (w + n_coupons + 1.0)))
    convexity = conv_num / (dirty_price_pct * (freq ** 2))

    # B07: Cap horizon agar tidak melebihi sisa tenor jatuh tempo
    max_horizon_m = years_to_mat * 12.0
    horizon_adjusted = horizon_months > max_horizon_m
    eff_horizon_months = round(min(float(horizon_months), max_horizon_m), 2)

    # Carry kupon bersih berbasis dirty price pada effective horizon
    net_coupon_yield_pct = (coupon_rate_pct * (1.0 - tax_rate)) * (100.0 / dirty_price_pct)
    horizon_frac = eff_horizon_months / 12.0
    carry_pct = net_coupon_yield_pct * horizon_frac

    # B08: Full repricing untuk stabilitas numerik bahkan pada yield shock ekstrem
    def exact_price_chg_pct(dy_bps: float) -> float:
        shifted_y = ytm + (dy_bps / 10000.0)
        if shifted_y / freq <= -0.95:
            shifted_y = -0.95 * freq
        new_dirty = pv_dirty(shifted_y)
        return ((new_dirty / dirty_price_pct) - 1.0) * 100.0

    # Target skenario (yield turun -> harga naik; kena pajak capital gain jika positif)
    target_cap_gain = exact_price_chg_pct(target_yield_bps)
    target_cap_gain_net = target_cap_gain * (1.0 - tax_rate) if target_cap_gain > 0 else target_cap_gain
    target_total_return_pct = carry_pct + target_cap_gain_net

    # Stop skenario (yield naik -> harga turun)
    stop_cap_loss = exact_price_chg_pct(stop_yield_bps)
    mtm_stop_shock_pct = abs(stop_cap_loss)
    stop_horizon_total_return_pct = carry_pct + stop_cap_loss

    # AQ-06: Same-horizon instant price-to-price R:R (0M target price gain net / 0M stop MTM shock)
    rr_instant = round(target_cap_gain_net / mtm_stop_shock_pct, 2) if (mtm_stop_shock_pct > 0 and target_cap_gain_net > 0) else 0.0
    # Pisahkan secara eksplisit rasio 12M total return terhadap instant MTM shock agar tidak menyamarkan horizon
    carry_to_shock_ratio = round(target_total_return_pct / mtm_stop_shock_pct, 2) if mtm_stop_shock_pct > 0 else None

    bond_risk_score = round(clamp(mod_dur * 7.5 + 15.0, 15, 85), 1)
    bond_risk_gate = bond_risk_score >= RISK_GATE_THRESHOLD
    is_staged_buy = bool(
        rr_instant >= 1.25
        and target_total_return_pct >= 8.0
        and stop_horizon_total_return_pct > 0
    )

    return {
        "ticker": series_code,
        "name": f"SBN Indonesia {series_code} (Kupon {coupon_rate_pct:.2f}%, Jatuh Tempo {maturity_date_str})",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "sub_category": "FIXED_INCOME_CARRY_NON_CASH",
        "currency": "IDR",
        "observation_date": settlement_date_str,
        "source_url": source_url,
        "bond_specs": {
            "clean_price_pct": round(clean_price_pct, 3),
            "accrued_interest_pct": round(eff_ai, 3),
            "computed_accrued_interest_pct": round(computed_ai, 3),
            "accrued_interest_source": ai_source,
            "accrued_interest_deviation_pct": round(ai_deviation, 3) if ai_deviation is not None else None,
            "accrued_interest_tolerance_pct": ACCRUED_INTEREST_TOLERANCE_PCT,
            "accrued_interest_warning": ai_warning,
            "dirty_price_pct": round(dirty_price_pct, 3),
            "coupon_rate_pct": coupon_rate_pct,
            "coupon_frequency": freq,
            "coupon_count": n_coupons,
            "next_coupon_date": next_cpn.isoformat(),
            "fractional_period_w": round(w, 4),
            "day_count_convention": "ACT/ACT_ICMA",
            "maturity_date": maturity_date_str,
            "years_to_maturity": round(years_to_mat, 2),
            "tax_rate_pct": round(tax_rate * 100, 1),
            "ytm_gross_pct": round(ytm * 100, 3),
            "net_current_yield_pct": round(net_coupon_yield_pct, 3),
            "macaulay_duration_yrs": round(mac_dur, 2),
            "modified_duration_yrs": round(mod_dur, 2),
            "convexity": round(convexity, 2),
        },
        "ownership_stock": {
            "foreign_holding_idr_t": foreign_holding_idr_t,
            "foreign_mom_change_idr_t": foreign_mom_change_idr_t,
            "note": "STOCK/HOLDING bulanan DJPPR, bukan weekly net flow.",
        },
        "scenario_math": {
            "horizon_months": eff_horizon_months,
            "horizon_adjusted_to_maturity": horizon_adjusted,
            "rr_methodology": "SAME_HORIZON_INSTANT_SHOCK",
            "target_yield_shift_bps": target_yield_bps,
            "target_yield_pct": round((ytm * 100) + (target_yield_bps / 100.0), 3),
            "target_instant_cap_gain_net_pct": round(target_cap_gain_net, 2),
            "target_total_return_net_pct": round(target_total_return_pct, 2),
            "stop_yield_shift_bps": stop_yield_bps,
            "stop_yield_pct": round((ytm * 100) + (stop_yield_bps / 100.0), 3),
            "stop_mtm_drawdown_pct": round(stop_cap_loss, 2),
            "stop_horizon_total_return_net_pct": round(stop_horizon_total_return_pct, 2),
            "risk_reward_ratio": rr_instant,
            "carry_to_mtm_shock_ratio": carry_to_shock_ratio,
        },
        "scores": {
            "opportunity_score": 78 if is_staged_buy else 68,
            "momentum_score": 60,
            "risk_score": bond_risk_score,  # Eksplisit mencerminkan risiko durasi!
            "evidence_confidence": "MEDIUM",
            "risk_gate_triggered": bond_risk_gate,
        },
        "verdict": apply_buy_guards(
            "BUY CANDIDATE (STAGED, IDR BASIS)" if is_staged_buy else "WATCH", bond_risk_score, "MEDIUM"
        ),
        "warning": "BUKAN CASH EQUIVALENT: Memiliki risiko durasi dan fluktuasi harga mark-to-market."
        + (
            f" Skor risiko {bond_risk_score:g} mencapai batas {RISK_GATE_THRESHOLD:g}: verdict BUY ditahan menjadi WATCH."
            if is_staged_buy and bond_risk_gate
            else ""
        )
        + (f" PERIKSA INPUT: {ai_warning}" if ai_warning else ""),
    }


# ==============================================================================
# 5. DETERMINISTIC QUANT ENGINE (TEKNIKAL, R:R 3 SKENARIO, SCORING 4D)
# ==============================================================================

def compute_atr(df: pd.DataFrame, window: int = 14) -> float:
    """
    AQ-09: ATR dengan Wilder's smoothing (alpha = 1/window).
    Nilai awal = rata-rata sederhana `window` True Range pertama (definisi asli Wilder), bukan TR bar pertama,
    supaya satu bar awal yang ekstrem tidak mendominasi saat histori pendek.
    """
    high = df["High"]
    low = df["Low"]
    prev_close = df["Close"].shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    tr = tr.dropna()
    if tr.empty:
        return float("nan")
    seeded = pd.concat([pd.Series([tr.iloc[:window].mean()]), tr.iloc[window:]], ignore_index=True)
    return float(seeded.ewm(alpha=1.0 / window, adjust=False).mean().iloc[-1])


def compute_relative_strength(asset_close: pd.Series, bench_close: Optional[pd.Series]) -> Dict[str, Any]:
    """Menghitung Relative Strength (outperformance %) pada 20D, 60D, 120D dengan status kelengkapan horizon (AQ-07)."""
    out: Dict[str, Any] = {
        "rs_20d": None,
        "rs_60d": None,
        "rs_120d": None,
        "rs_composite_score": 50.0,
        "benchmark_available": False,
        "available_horizons": [],
        "rs_completeness": "UNAVAILABLE",
    }
    if bench_close is None or len(asset_close) < 25:
        return out

    aligned = pd.concat([asset_close.rename("a"), bench_close.rename("b")], axis=1).dropna()
    if len(aligned) < 25:
        return out

    out["benchmark_available"] = True

    def ret(s: pd.Series, n: int) -> Optional[float]:
        if len(s) <= n:
            return None
        return float((s.iloc[-1] / s.iloc[-1 - n] - 1.0) * 100.0)

    avail_horizons: List[str] = []
    for label, tag, n in [("rs_20d", "20D", 20), ("rs_60d", "60D", 60), ("rs_120d", "120D", 120)]:
        ra, rb = ret(aligned["a"], n), ret(aligned["b"], n)
        if ra is not None and rb is not None:
            out[label] = round(ra - rb, 2)
            avail_horizons.append(tag)

    out["available_horizons"] = avail_horizons
    out["rs_completeness"] = (
        "FULL" if len(avail_horizons) == 3 else ("PARTIAL" if len(avail_horizons) > 0 else "UNAVAILABLE")
    )

    weights = [("rs_20d", 0.20), ("rs_60d", 0.40), ("rs_120d", 0.40)]
    total_w, weighted_rs = 0.0, 0.0
    for k, w in weights:
        if out[k] is not None:
            weighted_rs += out[k] * w
            total_w += w
    if total_w > 0:
        rs_avg = weighted_rs / total_w
        # Linear normalization: -20% -> 0, 0% -> 50, +20% -> 100
        out["rs_composite_score"] = round(clamp(50.0 + (rs_avg * 2.5)), 1)
    return out


# AQ-01: titik simpul (R:R, skor); skor pada 1.5 / 2.0 / 2.5 / 3.0 sama dengan tabel PRD v1.1
RR_SCORE_KNOTS: List[Tuple[float, float]] = [
    (0.0, 0.0),
    (1.0, 20.0),
    (1.5, 50.0),
    (2.0, 75.0),
    (2.5, 85.0),
    (3.0, 95.0),
]


def rr_to_score(rr: Optional[float], bucket: str) -> float:
    """AQ-01: skor R:R kontinu (interpolasi linear antar simpul), tanpa lompatan di batas tier."""
    if bucket == "CAPITAL_PRESERVATION":
        return 85.0
    if rr is None or rr <= 0:
        return 0.0
    xs, ys = zip(*RR_SCORE_KNOTS)
    return round(float(np.interp(rr, xs, ys)), 1)


def _vol_to_risk_score(ann_vol_pct: float) -> float:
    """PRD v1.1 §6B.3 tiered realized volatility risk score."""
    if ann_vol_pct < 2.0:
        return 10.0
    if ann_vol_pct <= 15.0:
        return 35.0
    if ann_vol_pct <= 30.0:
        return 65.0
    return 90.0


def _adtv_to_liquidity_risk(adtv: float, currency: str) -> float:
    """PRD v1.1 §6B.3 liquidity risk berbasis 20D Average Daily Traded Value (ADTV)."""
    if currency == "IDR":
        if adtv >= 100e9:
            return 20.0
        if adtv >= 25e9:
            return 35.0
        return 60.0
    if adtv >= 100e6:
        return 20.0
    if adtv >= 15e6:
        return 35.0
    return 60.0


def _build_fx_carry_simulation(
    currency: str,
    base_currency: str,
    base_carry_pct: float,
    usdidr_rate: float = 18448.0,
) -> Optional[Dict[str, Any]]:
    """PRD v1.1 §4B: Simulasi dampak penguatan/pelemahan Rupiah terhadap carry bersih aset mata uang asing."""
    if currency == base_currency:
        return None
    pair = f"{currency}/{base_currency}"
    # Jika base=IDR & aset=USD: IDR menguat -5% -> kurs USD/IDR turun 5% -> return dalam IDR turun ~5%
    scenarios = [
        {
            "label": "IDR Menguat 5% (Headwind)",
            "fx_shift_pct": -5.0,
            "projected_rate": round(usdidr_rate * 0.95, 0) if base_currency == "IDR" else None,
            "net_return_in_base_pct": round(((1.0 + base_carry_pct / 100.0) * 0.95 - 1.0) * 100.0, 2),
        },
        {
            "label": "Kurs Stabil (0%)",
            "fx_shift_pct": 0.0,
            "projected_rate": round(usdidr_rate, 0) if base_currency == "IDR" else None,
            "net_return_in_base_pct": round(base_carry_pct, 2),
        },
        {
            "label": "IDR Melemah 5% (Tailwind)",
            "fx_shift_pct": 5.0,
            "projected_rate": round(usdidr_rate * 1.05, 0) if base_currency == "IDR" else None,
            "net_return_in_base_pct": round(((1.0 + base_carry_pct / 100.0) * 1.05 - 1.0) * 100.0, 2),
        },
    ]
    return {
        "pair": pair,
        "reference_rate": round(usdidr_rate, 0) if base_currency == "IDR" else None,
        "assumed_asset_carry_pct": round(base_carry_pct, 2),
        "scenarios": scenarios,
    }


def analyze_instrument(
    meta: Dict[str, Any],
    df: Optional[pd.DataFrame],
    bench_df: Optional[pd.DataFrame],
    cot_data: Dict[str, Any],
    flow_override: Optional[Dict[str, Any]],
    base_currency: str = "IDR",
    ref_date: Optional[date] = None,
    usdidr_rate: float = 18448.0,
) -> Dict[str, Any]:
    """Menganalisis satu instrumen tradable secara 100% deterministik sesuai PRD v1.1 §6."""
    ticker = meta["ticker"]
    bucket = meta["bucket"]

    # Parameter-based benchmark instrument (RDPU_IDR — PRD v1.1 §4B)
    if meta.get("is_parameter_benchmark"):
        obs_str = (ref_date or date.today()).strftime("%Y-%m-%d")
        yield_pct = float(meta.get("sec_yield_pct", 4.85))
        fx_penalty = 25.0 if (meta["currency"] != base_currency) else 0.0
        vol_risk = 10.0
        policy_fx_risk = clamp(meta.get("policy_risk_base", 8) + fx_penalty, 5, 95)
        liq_risk = 15.0
        risk_score = round(0.40 * vol_risk + 0.30 * policy_fx_risk + 0.30 * liq_risk, 1)
        flow_score = float(flow_override["flow_score"]) if flow_override else 82.0
        flow_status = flow_override["flow_20d_status"] if flow_override else "POSITIVE"
        flow_note = (
            flow_override["note"]
            if flow_override
            else f"Benchmark RDPU IDR (net yield ~{yield_pct:.2f}% p.a., durasi ~0,08 thn, likuiditas T+1/T+2)"
        )
        fund_score = float(flow_override["fundamental_score"]) if (flow_override and flow_override.get("fundamental_score") is not None) else 86.0
        opp_score = round(0.35 * flow_score + 0.35 * 85.0 + 0.30 * fund_score, 1)
        return {
            "ticker": ticker,
            "name": meta["name"],
            "bucket": bucket,
            "currency": meta["currency"],
            "fx_exposure_note": f"Kena risiko kurs {meta['currency']}/{base_currency}" if meta["currency"] != base_currency else "Sesuai mata uang dasar (Nol risiko kurs)",
            "fx_carry_simulation": _build_fx_carry_simulation(meta["currency"], base_currency, yield_pct, usdidr_rate),
            "price_action": {
                "last_close": 1000.0,
                "observation_date": obs_str,
                "trading_days_old": 0,
                "is_stale": False,
                "ema20": 1000.0,
                "sma50": 1000.0,
                "sma200": 1000.0,
                "atr14": 0.0,
                "realized_vol_60d_pct": 0.35,
                "adtv_20d": None,
                "relative_strength": {"rs_20d": 0.4, "rs_60d": 1.2, "rs_120d": 2.4, "rs_composite_score": 55.0},
            },
            "flow_and_positioning": {
                "flow_20d_status": flow_status,
                "flow_score": flow_score,
                "detail": flow_note,
            },
            "execution_levels": {
                "current_price": 1000.0,
                "pullback_entry": None,
                "breakout_entry": None,
                "target_1": None,
                "target_2": None,
                "stop_loss": None,
                "rr_current": None,
                "rr_pullback": None,
                "rr_breakout": None,
            },
            "scores": {
                "opportunity_score": opp_score,
                "momentum_score": 70.0,
                "risk_score": risk_score,
                "evidence_confidence": "HIGH",
                "risk_gate_triggered": False,
            },
            "formula_breakdown": {
                "opportunity": f"0.35*Flow({flow_score}) + 0.35*RR(85) + 0.30*Fund({fund_score}) = {opp_score}",
                "risk": f"0.40*Vol({vol_risk}) + 0.30*PolicyFX({policy_fx_risk}) + 0.30*Liq({liq_risk}) = {risk_score}",
            },
            "alert_status": "PRESERVATION_READY",
            "verdict": "BUY CANDIDATE (PRESERVATION)",
        }

    if df is None or len(df) < 30:
        return {
            "ticker": ticker,
            "name": meta["name"],
            "bucket": bucket,
            "currency": meta["currency"],
            "fx_exposure_note": f"Kena risiko kurs {meta['currency']}/{base_currency}" if meta["currency"] != base_currency else "Sesuai mata uang dasar",
            "price_action": {"is_stale": True},
            "flow_and_positioning": {"flow_20d_status": "UNKNOWN", "flow_score": None, "detail": "Data OHLCV tidak tersedia"},
            "execution_levels": {"rr_current": None, "rr_pullback": None, "rr_breakout": None},
            "scores": {
                "opportunity_score": None,
                "momentum_score": None,
                "risk_score": None,
                "evidence_confidence": "LOW",
            },
            "alert_status": "DATA_UNAVAILABLE",
            "verdict": "WAIT — NO VALID ENTRY (DATA UNAVAILABLE)",
        }

    close = df["Close"]
    last_close = float(close.iloc[-1])
    obs_date = df.index[-1].strftime("%Y-%m-%d")
    bdays_old, is_stale = trading_days_stale(obs_date, ref_date=ref_date)

    # Teknikal (AQ-02: dilarang menyubstitusi SMA50 dengan EMA20 atau SMA200 dengan SMA50 saat histori pendek!)
    history_bars = len(df)
    history_status = "FULL" if history_bars >= 200 else "INSUFFICIENT_HISTORY"
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    sma50_series = close.rolling(50).mean()
    sma50: Optional[float] = float(sma50_series.iloc[-1]) if history_bars >= 50 else None
    sma50_prev: Optional[float] = float(sma50_series.iloc[-6]) if history_bars >= 56 else None
    sma200: Optional[float] = float(close.rolling(200).mean().iloc[-1]) if history_bars >= 200 else None
    atr14 = compute_atr(df, 14)

    swing_low_20 = float(df["Low"].tail(20).min())
    swing_high_20 = float(df["High"].tail(20).max())
    swing_high_60 = float(df["High"].tail(60).max()) if history_bars >= 60 else swing_high_20

    # Realized Volatility 60D Annualized (365 hari untuk kripto, 252 untuk bursa tradisional)
    rets = close.pct_change().dropna().tail(60)
    ann_factor = 365 if meta.get("asset_class") == "CRYPTO" else 252
    ann_vol_pct = float(rets.std() * math.sqrt(ann_factor) * 100.0) if len(rets) > 10 else 20.0

    # ADTV 20D (Average Daily Traded Value) untuk Liquidity Risk PRD §6B.3
    adtv_20d = float((df["Close"] * df["Volume"]).tail(20).mean()) if "Volume" in df.columns else 0.0

    # Relative Strength (AQ-07: dilengkapi benchmark_available & available_horizons)
    rs = compute_relative_strength(close, bench_df["Close"] if bench_df is not None else None)

    # Trend Structure Score (PRD v1.1 §6B.1: 15+20+15+10 = 60, dinormalisasi HANYA atas indikator tersedia!)
    trend_raw = 0.0
    available_trend_weight = 15.0
    available_trend_indicators = ["EMA20"]
    if last_close > ema20:
        trend_raw += 15.0
    if sma50 is not None:
        available_trend_weight += 20.0
        available_trend_indicators.append("SMA50")
        if last_close > sma50:
            trend_raw += 20.0
    if sma200 is not None:
        available_trend_weight += 15.0
        available_trend_indicators.append("SMA200")
        if last_close > sma200:
            trend_raw += 15.0
    if sma50 is not None and sma50_prev is not None:
        available_trend_weight += 10.0
        available_trend_indicators.append("SMA50_SLOPE")
        if sma50 > sma50_prev:
            trend_raw += 10.0
    trend_score = round((trend_raw / available_trend_weight) * 100.0, 1)

    # 1. MOMENTUM SCORE (50% RS + 50% Trend Structure)
    momentum_score = round(0.50 * rs["rs_composite_score"] + 0.50 * trend_score, 1)

    # 3-Scenario Entry, Stop & R:R Calculator (PRD v1.1 §6C exact ATR coefficients)
    if bucket == "CAPITAL_PRESERVATION":
        stop_loss = None
        pullback_entry = None
        breakout_entry = None
        target_1 = None
        target_2 = None
        rr_current = None
        rr_pullback = None
        rr_breakout = None
        alert_status = "PRESERVATION_READY"
    else:
        stop_loss = round(max(0.01, swing_low_20 - 0.50 * atr14), 2)
        pullback_entry = round(min(last_close, swing_low_20 + 0.25 * atr14), 2)
        breakout_entry = round(swing_high_20 + 0.10 * atr14, 2)
        target_1 = round(max(swing_high_20, pullback_entry + 1.8 * atr14), 2)
        target_2 = round(min(max(swing_high_60, last_close + 2.5 * atr14), pullback_entry + 4.0 * atr14), 2)
        if target_2 < target_1:
            target_2 = round(target_1 + 1.0 * atr14, 2)

        def calc_rr(entry: float, target: float, stop: float) -> Optional[float]:
            risk = entry - stop
            reward = target - entry
            if risk <= 0 or reward <= 0:
                return None
            return round(reward / risk, 2)

        rr_current = calc_rr(last_close, target_2, stop_loss)
        rr_pullback = calc_rr(pullback_entry, target_2, stop_loss)
        # Breakout stop & target berbasis struktur aktual (swing_high_60 vs ATR) agar R:R tidak konstan
        bo_stop = round(max(swing_low_20, swing_high_20 - 0.85 * atr14), 2)
        bo_target = round(max(swing_high_60 + 0.5 * atr14, breakout_entry + 2.2 * atr14), 2)
        bo_target = round(min(bo_target, breakout_entry + 3.5 * atr14), 2)
        rr_breakout = calc_rr(breakout_entry, bo_target, bo_stop)

        # Alert proximity detection (PRD §7.6 Alert Engine)
        if last_close <= stop_loss * 1.025:
            alert_status = "NEAR_INVALIDATION"
        elif abs(last_close - pullback_entry) / max(last_close, 1e-6) <= 0.025:
            alert_status = "NEAR_PULLBACK"
        elif abs(breakout_entry - last_close) / max(last_close, 1e-6) <= 0.025:
            alert_status = "NEAR_BREAKOUT"
        else:
            alert_status = "MONITORING"

    # Flow & Positioning Score (0-100) + BONUS-01: Internal TTL guard untuk flow_override berbasis UTC
    flow_20d_status = "NEUTRAL"
    flow_score = 50.0
    flow_source_note = "Default netral (belum ada input flow spesifik)"
    flow_freshness = "DEFAULT_NEUTRAL"
    active_flow_override: Optional[Dict[str, Any]] = None
    expired_override_note: Optional[str] = None

    if flow_override:
        ov_ts = flow_override.get("updated_at_utc") or flow_override.get("observed_at")
        ov_age_days = flow_override_age(ov_ts, ref_date or utc_today())

        if ov_age_days is not None and ov_age_days > FLOW_OVERRIDE_MAX_AGE_DAYS:
            flow_freshness = "STALE"
            expired_override_note = f"Override arus dana kedaluwarsa ({ov_age_days} hari > batas {FLOW_OVERRIDE_MAX_AGE_DAYS} hari) — kembali ke netral."
        else:
            active_flow_override = flow_override
            if ov_age_days is None:
                flow_freshness = "UNKNOWN_TIMESTAMP"
            elif ov_age_days > FLOW_OVERRIDE_DECAY_DAYS:
                flow_freshness = "AGING"
            else:
                flow_freshness = "FRESH"

    if active_flow_override:
        flow_score = float(active_flow_override.get("flow_score", 50.0))
        flow_20d_status = active_flow_override.get("flow_20d_status", "NEUTRAL")
        flow_source_note = active_flow_override.get("note", "External flow feed")
    elif (
        meta.get("cot_market")
        and meta["cot_market"] in cot_data
        and cot_data[meta["cot_market"]].get("divergence_score") is not None
        and cot_data[meta["cot_market"]].get("managed_money_52w_index") is not None
        and cot_data[meta["cot_market"]].get("producers_52w_index") is not None
        and not cot_data[meta["cot_market"]].get("is_stale")
    ):
        c = cot_data[meta["cot_market"]]
        mm_idx = c["managed_money_52w_index"]
        pr_idx = c["producers_52w_index"]
        if pr_idx > 80 and mm_idx < 20:
            flow_score = 90.0
        else:
            flow_score = round(clamp(50.0 + (c["divergence_score"] * 0.45)), 1)
        flow_20d_status = "POSITIVE" if flow_score >= 65 else ("NEGATIVE" if flow_score <= 35 else "NEUTRAL")
        flow_source_note = f"CFTC COT {meta['cot_market']} (MM 52W: {mm_idx}, Prod 52W: {pr_idx})"
        flow_freshness = str(c.get("data_freshness") or "LIVE")
    elif bucket == "CAPITAL_PRESERVATION":
        flow_score = 80.0
        flow_20d_status = "POSITIVE"
        flow_source_note = "Instrumen preservasi T-Bills (carry tinggi, durasi sangat pendek)"
        flow_freshness = "PRESERVATION_BENCHMARK"
    elif expired_override_note:
        flow_source_note = expired_override_note

    # Fundamental / Carry Score
    if bucket == "CAPITAL_PRESERVATION":
        fund_score = 88.0
    elif active_flow_override and active_flow_override.get("fundamental_score") is not None:
        fund_score = float(active_flow_override["fundamental_score"])
    else:
        fund_score = 60.0

    # 2. OPPORTUNITY SCORE (PRD v1.1 §6B.2: 35% Flow + 35% R:R + 30% Fundamental)
    best_rr_for_score = rr_pullback if rr_pullback is not None else rr_current
    rr_score_val = rr_to_score(best_rr_for_score, bucket)
    opportunity_score = round(0.35 * flow_score + 0.35 * rr_score_val + 0.30 * fund_score, 1)

    # 3. RISK SCORE (PRD v1.1 §6B.3: 40% Vol/Duration + 30% FX & Policy + 30% Liquidity/Crowding)
    if bucket == "CAPITAL_PRESERVATION":
        vol_risk = round(clamp(meta.get("effective_duration", 0.15) * 40.0 + 5.0, 10, 25), 1)
    else:
        vol_risk = _vol_to_risk_score(ann_vol_pct)

    fx_penalty = 25.0 if (meta["currency"] != base_currency) else 0.0
    policy_fx_risk = clamp(meta.get("policy_risk_base", 25) + fx_penalty, 5, 95)

    if (
        meta.get("cot_market")
        and meta["cot_market"] in cot_data
        and cot_data[meta["cot_market"]].get("managed_money_52w_index") is not None
        and not cot_data[meta["cot_market"]].get("is_stale")
    ):
        mm_idx = cot_data[meta["cot_market"]]["managed_money_52w_index"]
        crowding_risk = 85.0 if mm_idx >= 85 else (20.0 if mm_idx <= 20 else 45.0)
        liquidity_status = "COT_POSITIONING"
    elif adtv_20d > 0:
        crowding_risk = _adtv_to_liquidity_risk(adtv_20d, meta["currency"])
        liquidity_status = "VERIFIED"
    elif bucket == "CAPITAL_PRESERVATION":
        crowding_risk = 20.0
        liquidity_status = "PRESERVATION_BENCHMARK"
    else:
        # AQ-03: Data likuiditas/volume kosong tidak boleh diasumsikan aman (konservatif 65.0)
        crowding_risk = 65.0
        liquidity_status = "UNKNOWN"

    risk_score = round(0.40 * vol_risk + 0.30 * policy_fx_risk + 0.30 * crowding_risk, 1)

    # 4. EVIDENCE CONFIDENCE (PRD v1.1 §6B.4 + P0 freshness/liquidity + P1 AQ-02/AQ-07 completeness guards)
    rs_incomplete = (
        bucket != "CAPITAL_PRESERVATION"
        and (not rs.get("benchmark_available") or rs.get("rs_completeness") != "FULL")
    )
    evidence_dimensions = {
        "price": "LOW" if is_stale else ("MEDIUM" if bdays_old > 1 else "HIGH"),
        # Histori pendek otomatis memangkas horizon RS, jadi keduanya dihitung sebagai satu dimensi
        "technical": "MEDIUM" if (history_status != "FULL" or rs_incomplete) else "HIGH",
        "flow": (
            "MEDIUM"
            if flow_source_note.startswith("Default netral")
            or flow_freshness in ("AGING", "STALE", "CARRIED_FORWARD", "UNKNOWN_TIMESTAMP")
            else "HIGH"
        ),
        "liquidity": "MEDIUM" if liquidity_status == "UNKNOWN" else "HIGH",
    }
    confidence = combine_evidence_dimensions(evidence_dimensions)

    # GATEKEEPER VERDICT (PRD v1.1 §6D)
    if is_stale:
        verdict = "WAIT — STALE DATA"
    elif bucket == "CAPITAL_PRESERVATION":
        verdict = "BUY CANDIDATE (PRESERVATION)"
    elif best_rr_for_score is None or best_rr_for_score < 1.5 or flow_20d_status == "NEGATIVE":
        verdict = "WAIT — NO VALID ENTRY"
    elif (
        confidence != "LOW"
        and opportunity_score >= 75.0
        and flow_20d_status != "NEGATIVE"
        and best_rr_for_score >= 2.0
    ):
        verdict = "BUY CANDIDATE (PULLBACK/CONDITIONAL)"
    elif opportunity_score >= 60.0 and flow_20d_status != "NEGATIVE":
        verdict = "WATCH"
    else:
        verdict = "WAIT — NO VALID ENTRY"
    risk_gate_triggered = risk_score >= RISK_GATE_THRESHOLD
    verdict = apply_buy_guards(verdict, risk_score, confidence)

    # FX Carry Simulation (PRD §4B) untuk instrumen berbeda dari base currency
    assumed_carry = float(meta.get("sec_yield_pct", 0.0))
    if assumed_carry == 0.0 and target_2 and last_close > 0:
        assumed_carry = round(((target_2 - last_close) / last_close) * 100.0, 2)
    fx_sim = _build_fx_carry_simulation(meta["currency"], base_currency, assumed_carry, usdidr_rate)
    fetched_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    inst_freshness = "STALE" if is_stale else "LIVE"

    return {
        "ticker": ticker,
        "name": meta["name"],
        "bucket": bucket,
        "currency": meta["currency"],
        "is_custom": bool(meta.get("is_custom", False)),
        "data_freshness": inst_freshness,
        "fx_exposure_note": f"Kena risiko kurs {meta['currency']}/{base_currency}" if meta["currency"] != base_currency else "Sesuai mata uang dasar",
        "fx_carry_simulation": fx_sim,
        "price_action": {
            "last_close": round(last_close, 4 if last_close < 2.0 else 2),
            "observation_date": obs_date,
            "observed_at": obs_date,
            "fetched_at": fetched_at_utc,
            "trading_days_old": bdays_old,
            "is_stale": is_stale,
            "data_freshness": inst_freshness,
            "history_bars": history_bars,
            "history_status": history_status,
            "available_trend_indicators": available_trend_indicators,
            "ema20": round(ema20, 2),
            "sma50": round(sma50, 2) if sma50 is not None else None,
            "sma200": round(sma200, 2) if sma200 is not None else None,
            "atr14": round(atr14, 2),
            "realized_vol_60d_pct": round(ann_vol_pct, 2),
            "adtv_20d": round(adtv_20d, 0),
            "liquidity_status": liquidity_status,
            "relative_strength": rs,
        },
        "flow_and_positioning": {
            "flow_20d_status": flow_20d_status,
            "flow_score": flow_score,
            "flow_freshness": flow_freshness,
            "detail": flow_source_note,
        },
        "execution_levels": {
            "current_price": round(last_close, 2),
            "pullback_entry": pullback_entry,
            "breakout_entry": breakout_entry,
            "target_1": target_1,
            "target_2": target_2,
            "stop_loss": stop_loss,
            "rr_current": rr_current,
            "rr_pullback": rr_pullback,
            "rr_breakout": rr_breakout,
        },
        "scores": {
            "opportunity_score": opportunity_score,
            "momentum_score": momentum_score,
            "risk_score": risk_score,
            "evidence_confidence": confidence,
            "evidence_dimensions": evidence_dimensions,
            "risk_gate_triggered": risk_gate_triggered,
        },
        "formula_breakdown": {
            "opportunity": f"0.35*Flow({flow_score}) + 0.35*RR({rr_score_val}) + 0.30*Fund({fund_score}) = {opportunity_score}",
            "momentum": f"0.50*RS({rs['rs_composite_score']}) + 0.50*Trend({trend_score}) = {momentum_score}",
            "risk": f"0.40*Vol({vol_risk}) + 0.30*PolicyFX({policy_fx_risk}) + 0.30*LiqCrowd({crowding_risk}) = {risk_score}",
        },
        "alert_status": alert_status,
        "verdict": verdict,
    }


# ==============================================================================
# 5B. PRD v1.1 MODULE BUILDERS (FLOW RECONCILIATION, 4D MATRIX, ID DEEP DIVE, ALERTS)
# ==============================================================================

def build_default_flow_reconciliation() -> List[Dict[str, Any]]:
    """PRD v1.1 §7.2: Rekonsiliasi arus dana mingguan terpisah per penyedia (BofA EPFR vs LSEG Lipper vs ICI)."""
    return [
        {
            "provider": "BofA (EPFR)",
            "asset_class": "Global Equities (Net)",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": 72.5,
            "stock_usd_t": None,
            "universe_note": "ETF + Mutual Funds global EPFR (ETF Pasif +$126,2B vs Aktif -$53,7B)",
            "interpretation": "Didominasi kreasi ETF pasif; manajer aktif masih melepas posisi",
            "confidence": "HIGH",
            "source_url": "https://www.bofaml.com/",
        },
        {
            "provider": "LSEG / Reuters (Lipper)",
            "asset_class": "Global Equity Funds",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": 12.54,
            "stock_usd_t": None,
            "universe_note": "Lipper global equity fund universe (beda cutoff & klasifikasi ETF)",
            "interpretation": "Konfirmasi arah positif neto namun lebih moderat dibanding EPFR",
            "confidence": "MEDIUM",
            "source_url": "https://www.lseg.com/",
        },
        {
            "provider": "LSEG / Reuters (Lipper)",
            "asset_class": "Europe Equities",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": 13.59,
            "stock_usd_t": None,
            "universe_note": "Lipper regional European equity funds",
            "interpretation": "Bukti kuat rotasi regional keluar dari AS menuju Eropa Value",
            "confidence": "MEDIUM",
            "source_url": "https://www.lseg.com/",
        },
        {
            "provider": "LSEG / Reuters (Lipper)",
            "asset_class": "US Equities",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": -8.10,
            "stock_usd_t": None,
            "universe_note": "Lipper US domestic equity funds",
            "interpretation": "Arus keluar ekuitas AS berlanjut di tengah valuasi tinggi",
            "confidence": "MEDIUM",
            "source_url": "https://www.lseg.com/",
        },
        {
            "provider": "ICI (Primer)",
            "asset_class": "US Money Market Funds",
            "period": "Pekan 16 Des 2026",
            "dimension": "STOCK",
            "net_flow_usd_b": -23.22,
            "stock_usd_t": 8.068,
            "universe_note": "Seluruh US registered MMFs (Inst -$26,69B; Retail +$3,47B)",
            "interpretation": "Stock kas tetap sangat besar ($8,068T), tetapi flow mingguan keluar",
            "confidence": "HIGH",
            "source_url": "https://www.ici.org/research/stats/mmf",
        },
        {
            "provider": "BofA (EPFR)",
            "asset_class": "Global Cash / MMF",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": -97.40,
            "stock_usd_t": None,
            "universe_note": "EPFR Global Money Market / Cash funds",
            "interpretation": "Konvergen dengan LSEG (-$98,82B): penarikan kas taktis akhir tahun",
            "confidence": "HIGH",
            "source_url": "https://www.bofaml.com/",
        },
        {
            "provider": "BofA (EPFR)",
            "asset_class": "IG Bonds / Gold / Crypto",
            "period": "Pekan 16 Des 2026",
            "dimension": "FLOW",
            "net_flow_usd_b": -5.0,
            "stock_usd_t": None,
            "universe_note": "IG -$3,7B | Gold -$0,6B | Crypto -$0,7B",
            "interpretation": "Distribusi IG 5 pekan; ETF emas & kripto belum konfirmasi inflow",
            "confidence": "HIGH",
            "source_url": "https://www.bofaml.com/",
        },
    ]


def build_matrix_4d(
    macro_plumbing: Dict[str, Any],
    cot_data: Dict[str, Any],
    instruments: List[Dict[str, Any]],
    sbn_list: List[Dict[str, Any]],
    flow_reconciliation: Optional[List[Dict[str, Any]]] = None,
    indonesia_deep_dive: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """PRD v1.1 §7.3: Matriks Pemisahan 4 Dimensi (Stock vs Flow vs Positioning vs Price Action) — dinamis dari data terbaru."""
    inst_map = {i["ticker"]: i for i in instruments}
    mmf = macro_plumbing.get("us_mmf_ici", {})
    stable = macro_plumbing.get("stablecoin_mcap", {})
    ust10 = macro_plumbing.get("ust_10y", {})
    ust3m = macro_plumbing.get("ust_3m", {})
    gold_cot = cot_data.get("GOLD", {})
    cop_cot = cot_data.get("COPPER", {})
    sbn = sbn_list[0] if sbn_list else {}
    gld = inst_map.get("GLD", {})
    copx = inst_map.get("COPX", {})
    btc = inst_map.get("BTC-USD", {})
    bbca = inst_map.get("BBCA.JK", {})
    adro = inst_map.get("ADRO.JK", {})
    flows = list(flow_reconciliation or [])

    def _pick_flow(include_any: Tuple[str, ...], exclude_any: Tuple[str, ...] = (), dimension: Optional[str] = "FLOW") -> Optional[Dict[str, Any]]:
        for item in flows:
            if not isinstance(item, dict):
                continue
            if dimension and str(item.get("dimension") or "").upper() != dimension:
                continue
            blob = f"{item.get('provider', '')} {item.get('asset_class', '')} {item.get('universe_note', '')}".lower()
            if any(k in blob for k in include_any) and not any(x in blob for x in exclude_any):
                return item
        return None

    def _fmt_flow_b(val: Any) -> str:
        try:
            f = float(val)
            sign = "+" if f >= 0 else "-"
            return f"{sign}${abs(f):.2f}B"
        except Exception:
            return "N/A"

    # 1. US MMF / Global Cash
    ici_stock = _pick_flow(("ici",), dimension="STOCK")
    global_mmf_flow = _pick_flow(("money market", "mmf", "cash"), exclude_any=("ici",), dimension="FLOW")
    mmf_stock_str = (
        f"${float(ici_stock['stock_usd_t']):.3f}T Total US MMF (ICI · {ici_stock.get('period', '')})"
        if ici_stock and ici_stock.get("stock_usd_t") is not None
        else f"${mmf.get('value', 8068.0):,.0f}B Total US MMF (ICI)"
    )
    if global_mmf_flow and global_mmf_flow.get("net_flow_usd_b") is not None:
        mmf_flow_str = f"{_fmt_flow_b(global_mmf_flow['net_flow_usd_b'])} ({global_mmf_flow.get('provider', 'Global')} · {global_mmf_flow.get('period', '')})"
    else:
        mmf_flow_str = f"{mmf.get('weekly_flow', -23.22):+.2f}B (ICI 1W) / -$97.4B Global"
    ust3m_str = f"UST 3M {ust3m.get('value')}%" if ust3m.get("value") is not None else "SGOV Yield ~4.0-4.4%"

    # 2. Gold ETF Flow
    gold_flow = _pick_flow(("gold", "emas", "precious"), dimension="FLOW")
    if gold_flow and gold_flow.get("net_flow_usd_b") is not None:
        gold_flow_str = f"ETF Emas {_fmt_flow_b(gold_flow['net_flow_usd_b'])} ({gold_flow.get('provider', 'Global')} · {gold_flow.get('period', '')})"
    else:
        gold_flow_str = "ETF Emas -$0.60B (1W EPFR) — pantau konfirmasi inflow"

    # 3. Indonesia Equity Net Foreign Flow (dinamis dari indonesia_deep_dive.macro_kpis)
    id_kpis = (indonesia_deep_dive or {}).get("macro_kpis") or {}
    id_f1d = id_kpis.get("net_foreign_1d_idr_b", -315.22)
    id_fytd = id_kpis.get("net_foreign_ytd_idr_t", -105.97)
    id_obs = id_kpis.get("net_foreign_obs_date") or id_kpis.get("ihsg_obs_date") or ""
    id_obs_lbl = f" ({id_obs})" if id_obs else ""
    id_ihsg = id_kpis.get("ihsg_close")
    id_price_lead = f"IHSG {id_ihsg:,.2f}" if isinstance(id_ihsg, (int, float)) else f"ADRO Rp{adro.get('price_action', {}).get('last_close', '-')}"
    bbca_px = bbca.get("price_action", {}).get("last_close", "-")
    bbca_vd = bbca.get("verdict", "-")

    # 4. Crypto ETF / Fund Flow + Stablecoin
    crypto_flow = _pick_flow(("bitcoin", "crypto", "kripto", "digital asset"), dimension="FLOW")
    if crypto_flow and crypto_flow.get("net_flow_usd_b") is not None:
        crypto_flow_part = f"Dana Kripto {_fmt_flow_b(crypto_flow['net_flow_usd_b'])} ({crypto_flow.get('provider', 'Global')})"
    else:
        crypto_flow_part = "Crypto Funds -$0.70B"

    return [
        {
            "market": "US Money Market / T-Bills (SGOV)",
            "stock_ownership": mmf_stock_str,
            "net_flow": mmf_flow_str,
            "positioning": "Sangat defensif; serap ~40% suplai T-Bills jangka pendek",
            "price_action": f"UST 10Y {ust10.get('value', 4.98)}% | {ust3m_str} (Dur ~0.12y)",
        },
        {
            "market": "Emas (GLD / XAU)",
            "stock_ownership": "ETF Global 4.254t; Pembelian Bank Sentral +321t Q3 (WGC)",
            "net_flow": gold_flow_str,
            "positioning": f"CFTC MM 52W: {gold_cot.get('managed_money_52w_index', '-')}/100 | Prod: {gold_cot.get('producers_52w_index', '-')}/100",
            "price_action": f"GLD {gld.get('price_action', {}).get('last_close', '-')} | Verdict: {gld.get('verdict', '-')}",
        },
        {
            "market": "Tembaga (COPX / Copper)",
            "stock_ownership": "Stok LME 341k ton (93% di gudang AS — distorsi tarif)",
            "net_flow": "Arus dana komoditas pasif selektif; fokus defisit hulu",
            "positioning": f"CFTC MM 52W: {cop_cot.get('managed_money_52w_index', '-')}/100 | Prod: {cop_cot.get('producers_52w_index', '-')}/100",
            "price_action": f"COPX {copx.get('price_action', {}).get('last_close', '-')} | Verdict: {copx.get('verdict', '-')}",
        },
        {
            "market": "SBN Indonesia 10Y (FR0103)",
            "stock_ownership": f"Asing Rp{sbn.get('ownership_stock', {}).get('foreign_holding_idr_t', 943.16)}T (+Rp{sbn.get('ownership_stock', {}).get('foreign_mom_change_idr_t', 27.06)}T MoM, STOCK DJPPR)",
            "net_flow": "Weekly net flow spesifik DJPPR tidak di-proxy dari stock bulanan",
            "positioning": "Domestik & perbankan dominan; asing kembali menambah posisi Q4",
            "price_action": f"YTM {sbn.get('bond_specs', {}).get('ytm_gross_pct', '-')}% | ModDur {sbn.get('bond_specs', {}).get('modified_duration_yrs', '-')} thn (Bukan Kas)",
        },
        {
            "market": "Ekuitas Indonesia (BEI / BBCA, BMRI, ADRO)",
            "stock_ownership": "Kepemilikan domestik ~72%; kapitalisasi tertekan outflow YTD",
            "net_flow": f"Asing BEI Rp{float(id_f1d):+,.1f}M (1D{id_obs_lbl}) / Rp{float(id_fytd):+,.2f}T (YTD)",
            "positioning": "Overhang konsultasi MSCI Standalone (s.d. 30 Apr / final 30 Jun 2027)",
            "price_action": f"{id_price_lead} | BBCA Rp{bbca_px} ({bbca_vd})",
        },
        {
            "market": "Aset Digital (BTC / ETH / SOL)",
            "stock_ownership": f"Global Stablecoin MCap ${stable.get('value', 278.48)}B (DefiLlama)",
            "net_flow": f"Stablecoin 7D: {stable.get('weekly_flow', -2.10):+.2f}B | {crypto_flow_part}",
            "positioning": "Live Funding Rate & Open Interest Binance Futures (Tab Kripto)",
            "price_action": f"BTC ${btc.get('price_action', {}).get('last_close', '-')} | Verdict: {btc.get('verdict', '-')}",
        },
    ]


def build_indonesia_deep_dive(
    instruments: List[Dict[str, Any]],
    db_overrides: Dict[str, Dict[str, Any]],
    usdidr_rate: float = 18448.0,
    jkse_df: Optional[pd.DataFrame] = None,
    indonesia_macro_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """PRD v1.1 §7.5: Panel Indonesia Deep Dive (12 BEI Core + Custom .JK, Live IHSG, Arus Asing BEI Dinamis, Kalender MSCI/FTSE, & 14 HSC Blacklist)."""
    core_idx_tickers = [
        "ADRO.JK",
        "AADI.JK",
        "INCO.JK",
        "ANTM.JK",
        "PTBA.JK",
        "TINS.JK",
        "MDKA.JK",
        "MEDC.JK",
        "BMRI.JK",
        "BBCA.JK",
        "BBRI.JK",
        "BBNI.JK",
    ]
    custom_jk = [
        i["ticker"] for i in instruments
        if str(i.get("ticker") or "").endswith(".JK") and i["ticker"] not in core_idx_tickers
    ]
    idx_tickers = core_idx_tickers + custom_jk

    baseline_flows = {
        "ADRO.JK": {"net_1d_idr_b": -27.0, "net_5d_idr_b": -64.0, "net_20d_idr_b": -115.0, "net_ytd_idr_t": 1.55},
        "AADI.JK": {"net_1d_idr_b": 18.1, "net_5d_idr_b": 42.5, "net_20d_idr_b": 95.0, "net_ytd_idr_t": 0.48},
        "INCO.JK": {"net_1d_idr_b": 12.4, "net_5d_idr_b": 55.0, "net_20d_idr_b": 180.0, "net_ytd_idr_t": 1.98},
        "ANTM.JK": {"net_1d_idr_b": None, "net_5d_idr_b": None, "net_20d_idr_b": None, "net_ytd_idr_t": -3.03},
        "PTBA.JK": {"net_1d_idr_b": 6.2, "net_5d_idr_b": 21.0, "net_20d_idr_b": 48.0, "net_ytd_idr_t": 0.32},
        "TINS.JK": {"net_1d_idr_b": 9.4, "net_5d_idr_b": 38.0, "net_20d_idr_b": 112.0, "net_ytd_idr_t": 0.64},
        "MDKA.JK": {"net_1d_idr_b": 15.2, "net_5d_idr_b": 48.0, "net_20d_idr_b": 140.0, "net_ytd_idr_t": 0.85},
        "MEDC.JK": {"net_1d_idr_b": 8.7, "net_5d_idr_b": 29.5, "net_20d_idr_b": 74.0, "net_ytd_idr_t": 0.51},
        "BMRI.JK": {"net_1d_idr_b": -75.0, "net_5d_idr_b": -410.0, "net_20d_idr_b": -1450.0, "net_ytd_idr_t": -19.06},
        "BBCA.JK": {"net_1d_idr_b": 389.8, "net_5d_idr_b": -290.0, "net_20d_idr_b": -1820.0, "net_ytd_idr_t": -32.20},
        "BBRI.JK": {"net_1d_idr_b": -142.0, "net_5d_idr_b": -580.0, "net_20d_idr_b": -2150.0, "net_ytd_idr_t": -24.80},
        "BBNI.JK": {"net_1d_idr_b": None, "net_5d_idr_b": None, "net_20d_idr_b": None, "net_ytd_idr_t": -3.90},
    }

    # Hitung IHSG live secara dinamis dari ^JKSE jika tersedia
    ihsg_close = 5191.49
    ihsg_1d_pct = 2.57
    ihsg_ytd_pct = -39.97
    ihsg_obs_date = "2026-12-18"
    if jkse_df is not None and len(jkse_df) >= 2:
        try:
            closes = jkse_df["Close"].dropna()
            if len(closes) >= 2:
                ihsg_close = round(float(closes.iloc[-1]), 2)
                prev_close = float(closes.iloc[-2])
                ihsg_1d_pct = round(((ihsg_close / prev_close) - 1.0) * 100.0, 2) if prev_close > 0 else 0.0
                ihsg_obs_date = closes.index[-1].strftime("%Y-%m-%d")
                latest_yr = closes.index[-1].year
                ytd_slice = closes[closes.index.year == latest_yr]
                if len(ytd_slice) >= 2:
                    first_ytd = float(ytd_slice.iloc[0])
                    if first_ytd > 0:
                        ihsg_ytd_pct = round(((ihsg_close / first_ytd) - 1.0) * 100.0, 2)
        except Exception:
            pass

    inst_map = {i["ticker"]: i for i in instruments}
    stocks = []
    for tk in idx_tickers:
        inst = inst_map.get(tk)
        base = baseline_flows.get(tk, {})
        ov = db_overrides.get(tk)
        stocks.append(
            {
                "ticker": tk,
                "name": inst["name"] if inst else tk,
                "last_close": inst["price_action"].get("last_close") if inst else None,
                "flow_20d_status": inst["flow_and_positioning"]["flow_20d_status"] if inst else "UNKNOWN",
                "flow_score": inst["flow_and_positioning"]["flow_score"] if inst else None,
                "verdict": inst["verdict"] if inst else "WAIT",
                "net_1d_idr_b": base.get("net_1d_idr_b"),
                "net_5d_idr_b": base.get("net_5d_idr_b"),
                "net_20d_idr_b": base.get("net_20d_idr_b"),
                "net_ytd_idr_t": base.get("net_ytd_idr_t"),
                "note": ov["note"] if ov else (inst["flow_and_positioning"]["detail"] if inst else ""),
                "has_manual_override": bool(ov),
            }
        )

    ov_id = indonesia_macro_override if isinstance(indonesia_macro_override, dict) else {}

    def _pick_num(key: str, default: float) -> float:
        v = ov_id.get(key)
        if v is None or v == "":
            return default
        try:
            return round(float(v), 2)
        except Exception:
            return default

    return {
        "macro_kpis": {
            "ihsg_close": ihsg_close,
            "ihsg_1d_pct": ihsg_1d_pct,
            "ihsg_ytd_pct": ihsg_ytd_pct,
            "ihsg_obs_date": ihsg_obs_date,
            "net_foreign_1d_idr_b": _pick_num("net_foreign_1d_idr_b", -315.22),
            "net_foreign_ytd_idr_t": _pick_num("net_foreign_ytd_idr_t", -105.97),
            "net_foreign_obs_date": str(ov_id.get("as_of_date") or "2026-12-18"),
            "bi_rate_pct": _pick_num("bi_rate_pct", 6.25),
            "sbn_10y_yield_pct": _pick_num("sbn_10y_yield_pct", 8.19),
            "fx_reserves_usd_b": _pick_num("fx_reserves_usd_b", 147.9),
            "usdidr": round(usdidr_rate, 0),
        },
        "idx_stocks": stocks,
        "hsc_blacklist": IDX_HSC_BLACKLIST,
        "index_review_calendar": [
            {
                "index_provider": "MSCI Indonesia",
                "event": "Batas Akhir Konsultasi Klasifikasi & Aksesibilitas Pasar (Standalone Risk)",
                "target_date": "2027-04-30",
                "impact": "HIGH — Overhang utama pada Big-4 Bank (BBCA, BMRI, BBRI, BBNI)",
                "status": "ACTIVE_OVERHANG",
            },
            {
                "index_provider": "MSCI Indonesia",
                "event": "Keputusan Final Reklasifikasi Tahunan MSCI Market Classification Review",
                "target_date": "2027-06-30",
                "impact": "CRITICAL — Potensi passive outflow tambahan jika turun dari EM",
                "status": "UPCOMING",
            },
            {
                "index_provider": "FTSE Russell",
                "event": "Semi-Annual Equity Index Review & Free-Float Evaluation",
                "target_date": "2027-03-19",
                "impact": "MEDIUM — Penyesuaian bobot emiten komoditas, bank & 14 daftar HSC",
                "status": "WATCH",
            },
            {
                "index_provider": "Bank Indonesia (RDG)",
                "event": "Rapat Dewan Gubernur BI — Penetapan BI-Rate & Operasi SRBI",
                "target_date": "2027-01-21",
                "impact": "HIGH — Menentukan arah kurva SBN FR dan stabilitas USD/IDR",
                "status": "WATCH",
            },
        ],
    }


def build_alert_triggers(instruments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """PRD v1.1 §7.6: Menghasilkan daftar sinyal kedekatan harga ke Pullback, Breakout, atau Stop Loss."""
    alerts: List[Dict[str, Any]] = []
    for inst in instruments:
        st = inst.get("alert_status")
        ex = inst.get("execution_levels", {})
        cur = ex.get("current_price")
        if not cur or st in (None, "PRESERVATION_READY", "MONITORING", "DATA_UNAVAILABLE"):
            continue
        if st == "NEAR_PULLBACK" and ex.get("pullback_entry"):
            dist = round(((cur - ex["pullback_entry"]) / cur) * 100.0, 2)
            alerts.append(
                {
                    "ticker": inst["ticker"],
                    "severity": "OPPORTUNITY",
                    "trigger_type": "PULLBACK_ZONE",
                    "current_price": cur,
                    "trigger_level": ex["pullback_entry"],
                    "distance_pct": dist,
                    "verdict": inst["verdict"],
                    "message": f"{inst['ticker']} dekat zona Pullback Entry ({ex['pullback_entry']}; jarak {dist:+.2f}%).",
                }
            )
        elif st == "NEAR_BREAKOUT" and ex.get("breakout_entry"):
            dist = round(((ex["breakout_entry"] - cur) / cur) * 100.0, 2)
            alerts.append(
                {
                    "ticker": inst["ticker"],
                    "severity": "WATCH",
                    "trigger_type": "BREAKOUT_ZONE",
                    "current_price": cur,
                    "trigger_level": ex["breakout_entry"],
                    "distance_pct": dist,
                    "verdict": inst["verdict"],
                    "message": f"{inst['ticker']} mendekati Breakout Entry ({ex['breakout_entry']}; jarak +{dist:.2f}%).",
                }
            )
        elif st == "NEAR_INVALIDATION" and ex.get("stop_loss"):
            dist = round(((cur - ex["stop_loss"]) / cur) * 100.0, 2)
            alerts.append(
                {
                    "ticker": inst["ticker"],
                    "severity": "RISK",
                    "trigger_type": "INVALIDATION_WARNING",
                    "current_price": cur,
                    "trigger_level": ex["stop_loss"],
                    "distance_pct": dist,
                    "verdict": inst["verdict"],
                    "message": f"PERINGATAN: {inst['ticker']} dekat level Stop Loss / Invalidasi ({ex['stop_loss']}).",
                }
            )
    return alerts


def build_data_health_audit(
    macro_plumbing: Dict[str, Any],
    cftc_cot: Dict[str, Any],
    cftc_tff: Dict[str, Any],
    indonesia_deep_dive: Dict[str, Any],
    instruments: List[Dict[str, Any]],
    ohlcv: Optional[Dict[str, pd.DataFrame]] = None,
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Auditor Kualitas Data Deterministik (0 token LLM, 0 extra API calls):
    Mendeteksi data basi, peer-date drift (mis. IHSG tertinggal dari saham .JK atau ETF AS tertinggal dari UST),
    kegagalan/keterlambatan feed makro & CFTC COT/TFF, serta anomali lonjakan harga 1 hari (>=25% non-kripto).
    """
    ref = ref_date or date.today()
    warnings: List[Dict[str, Any]] = []

    def _parse_d(s: Optional[str]) -> Optional[date]:
        if not s:
            return None
        try:
            return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
        except Exception:
            return None

    def _add(source: str, target: str, severity: str, obs_date: Optional[str], message: str) -> None:
        warnings.append(
            {
                "source": source,
                "target": target,
                "severity": severity,
                "observation_date": obs_date,
                "message": message,
            }
        )

    # 1. Cek harga & kesegaran seluruh instrumen + kumpulkan tanggal terbaru per bursa
    jk_dates: List[Tuple[str, date]] = []
    us_dates: List[Tuple[str, date]] = []
    stale_tickers: List[str] = []

    for inst in instruments:
        tk = str(inst.get("ticker") or "")
        if not tk or tk == "RDPU_IDR":
            continue
        pa = inst.get("price_action") or {}
        close = pa.get("last_close")
        obs_str = pa.get("observation_date")
        obs_dt = _parse_d(obs_str)
        if close is None or float(close) <= 0:
            _add("PRICE_MISSING", tk, "ERROR", obs_str, f"Harga {tk} tidak tersedia atau <= 0.")
            continue
        if pa.get("is_stale"):
            stale_tickers.append(f"{tk} ({obs_str or 'N/A'})")

        if tk.endswith(".JK") and obs_dt:
            jk_dates.append((tk, obs_dt))
        elif tk.endswith("-USD") and obs_dt:
            # Kripto buka 24/7: jika tertinggal >= 2 hari kalender, langsung tandai
            if (ref - obs_dt).days >= 2:
                _add("CRYPTO", tk, "WARN", obs_str, f"Harga kripto {tk} tertinggal ({obs_str}, {(ref - obs_dt).days} hari lalu).")
        elif inst.get("currency") == "USD" and not tk.endswith(".L") and obs_dt:
            us_dates.append((tk, obs_dt))

    if stale_tickers:
        label = ", ".join(stale_tickers[:6]) + (f" (+{len(stale_tickers) - 6} lainnya)" if len(stale_tickers) > 6 else "")
        _add("PRICE_STALE", "INSTRUMENTS", "WARN", None, f"Harga instrumen tertinggal >=3 hari bursa: {label}.")

    # 2. Peer-Date Drift: IHSG vs saham BEI (.JK)
    id_kpis = (indonesia_deep_dive or {}).get("macro_kpis") or {}
    ihsg_obs_str = id_kpis.get("ihsg_obs_date")
    ihsg_dt = _parse_d(ihsg_obs_str)
    if jk_dates:
        max_jk_dt = max(d for _, d in jk_dates)
        if ihsg_dt and ihsg_dt < max_jk_dt:
            _add(
                "IHSG_DRIFT",
                "IHSG (^JKSE)",
                "WARN",
                ihsg_obs_str,
                f"IHSG tertinggal ({ihsg_obs_str}) dibanding penutupan saham BEI ({max_jk_dt.isoformat()}).",
            )
        lagging_jk = [f"{tk} ({d.isoformat()})" for tk, d in jk_dates if d < max_jk_dt and (max_jk_dt - d).days >= 1]
        if lagging_jk:
            _add(
                "BEI_DRIFT",
                "BEI",
                "WARN",
                None,
                f"Saham BEI tertinggal dibanding sesi BEI terbaru ({max_jk_dt.isoformat()}): {', '.join(lagging_jk[:5])}.",
            )

    # 3. Peer-Date Drift: ETF/Saham AS vs Yield US Treasury & sesama ETF AS
    ust10 = macro_plumbing.get("ust_10y") if isinstance(macro_plumbing, dict) else None
    ust10_dt = _parse_d(ust10.get("observation_date")) if isinstance(ust10, dict) else None
    if us_dates:
        max_us_dt = max(d for _, d in us_dates)
        if ust10_dt and max_us_dt < ust10_dt:
            _add(
                "US_ETF_DRIFT",
                "US_EQUITIES",
                "WARN",
                max_us_dt.isoformat(),
                f"{len(us_dates)} ETF/saham AS masih di {max_us_dt.isoformat()}, tertinggal dari yield UST ({ust10_dt.isoformat()}).",
            )
        else:
            lagging_us = [f"{tk} ({d.isoformat()})" for tk, d in us_dates if d < max_us_dt]
            if lagging_us:
                _add(
                    "US_ETF_DRIFT",
                    "US_EQUITIES",
                    "WARN",
                    None,
                    f"ETF/saham AS tertinggal dibanding sesi Wall Street terbaru ({max_us_dt.isoformat()}): {', '.join(lagging_us[:5])}.",
                )

    # 4. Makro Plumbing (FRED, US Treasury, NY Fed, OFR FSI, FX, DefiLlama)
    macro_sla_days = MACRO_SLA_DAYS
    required_core_macro = {"ofr_fsi", "ust_10y", "sofr", "effr", "stablecoin_mcap", "dxy", "usdidr"}
    macro_issues: List[str] = []
    seen_groups = set()
    for k, max_age in macro_sla_days.items():
        m = (macro_plumbing or {}).get(k)
        group = "OFR FSI" if k.startswith("ofr_") else ("UST Yield" if k.startswith("ust_") else k.upper())
        if not isinstance(m, dict):
            if k in required_core_macro and group not in seen_groups:
                seen_groups.add(group)
                macro_issues.append(f"{group} belum termuat")
            continue
        if "error" in m or m.get("value") is None:
            if group not in seen_groups:
                seen_groups.add(group)
                macro_issues.append(f"{group} gagal dimuat")
            continue
        obs_str = m.get("observation_date")
        obs_dt = _parse_d(obs_str)
        if obs_dt is None or (ref - obs_dt).days > max_age:
            if group not in seen_groups:
                seen_groups.add(group)
                macro_issues.append(f"{group} basi ({obs_str or 'N/A'})")
    if macro_issues:
        _add(
            "MACRO_STALE",
            "MACRO_PLUMBING",
            "WARN",
            None,
            f"Data makro terlambat/error: {'; '.join(macro_issues[:5])}.",
        )

    # 5. CFTC COT & TFF (batas 21 hari kalender)
    cot_issues: List[str] = []
    for label_prefix, dataset in (("COT", cftc_cot or {}), ("TFF", cftc_tff or {})):
        for code, entry in dataset.items():
            if not isinstance(entry, dict):
                continue
            if "error" in entry:
                cot_issues.append(f"{label_prefix} {code} error")
            elif entry.get("is_stale"):
                cot_issues.append(f"{label_prefix} {code} basi ({entry.get('observation_date') or 'N/A'})")
            else:
                dt = _parse_d(entry.get("observation_date"))
                if dt and (ref - dt).days > 21:
                    cot_issues.append(f"{label_prefix} {code} basi ({entry.get('observation_date')})")
    if cot_issues:
        _add(
            "CFTC_STALE",
            "CFTC",
            "WARN",
            None,
            f"Posisi CFTC tertinggal/error (diabaikan dari skor): {', '.join(cot_issues[:6])}.",
        )

    # 6. Anomali Pergerakan Harga 1 Hari (>=25% pada non-kripto -> indikasi stock split / bad tick)
    if ohlcv:
        anomalies: List[str] = []
        for tk, df in ohlcv.items():
            if not tk or tk.endswith("-USD") or df is None or len(df) < 2:
                continue
            try:
                closes = df["Close"].dropna()
                if len(closes) < 2:
                    continue
                c_now = float(closes.iloc[-1])
                c_prev = float(closes.iloc[-2])
                if c_prev > 0 and c_now > 0:
                    chg_pct = ((c_now / c_prev) - 1.0) * 100.0
                    if abs(chg_pct) >= 25.0:
                        anomalies.append(f"{tk} ({chg_pct:+.1f}%)")
            except Exception:
                continue
        if anomalies:
            _add(
                "PRICE_ANOMALY",
                "OHLCV",
                "WARN",
                None,
                f"Pergerakan 1 hari ekstrem (cek potensi stock split / glitch data): {', '.join(anomalies[:5])}.",
            )

    return {
        "status": "WARN" if warnings else "OK",
        "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "warnings_count": len(warnings),
        "warnings": warnings,
    }


def evaluate_monitoring_checklist(
    macro_plumbing: Dict[str, Any],
    cftc_cot: Dict[str, Any],
    flow_reconciliation: List[Dict[str, Any]],
    indonesia_deep_dive: Dict[str, Any],
    fixed_income_sbn: List[Dict[str, Any]],
    instruments: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Evaluasi otomatis deterministik (0 token LLM) untuk seluruh 12 item Checklist Pemantauan (m1-m12).
    Menghasilkan status ('OK' | 'WATCH' | 'ACTION'), auto_checked, dan ringkasan data 1 baris Bahasa Indonesia.
    """
    items: List[Dict[str, Any]] = []
    inst_map = {x["ticker"]: x for x in instruments}

    def _mval(key: str) -> Optional[float]:
        m = macro_plumbing.get(key)
        if isinstance(m, dict) and m.get("value") is not None:
            try:
                return float(m["value"])
            except Exception:
                return None
        return None

    def _mwk(key: str) -> Optional[float]:
        m = macro_plumbing.get(key)
        if isinstance(m, dict) and m.get("weekly_flow") is not None:
            try:
                return float(m["weekly_flow"])
            except Exception:
                return None
        return None

    # m1: UST 10Y (4.70% - 5.15%) & kurva 10Y-2Y
    ust10 = _mval("ust_10y")
    curve = _mval("curve_10y_2y")
    if ust10 is not None:
        wk10 = _mwk("ust_10y")
        wk_str = f" ({wk10:+.2f} ppt/mgg)" if wk10 is not None else ""
        c_str = f", kurva 10Y–2Y {curve:+.2f}%" if curve is not None else ""
        if ust10 >= 5.15 or (curve is not None and curve < 0):
            st1 = "ACTION"
        elif ust10 >= 4.70:
            st1 = "WATCH"
        else:
            st1 = "OK"
        items.append({"id": "m1", "cadence": "daily", "status": st1, "auto_checked": True, "summary": f"UST 10Y {ust10:.2f}%{wk_str}{c_str} (ambang 4,70%–5,15%)."})
    else:
        items.append({"id": "m1", "cadence": "daily", "status": "WATCH", "auto_checked": False, "summary": "Data UST 10Y belum termuat pada snapshot ini."})

    # m2: Ketegangan likuiditas dolar (Spread SOFR-IORB < 20 bps / SOFR-EFFR / OFR Funding)
    spr_iorb = _mval("sofr_iorb_spread_bps")
    spr_effr = _mval("sofr_effr_spread_bps")
    ofr_fund = _mval("ofr_funding")
    spr_val = spr_iorb if spr_iorb is not None else spr_effr
    spr_lbl = "SOFR–IORB" if spr_iorb is not None else "SOFR–EFFR"
    if spr_val is not None:
        fund_str = f" | OFR Funding {ofr_fund:+.3f}" if ofr_fund is not None else ""
        if spr_val >= 20.0 or (ofr_fund is not None and ofr_fund >= 1.0):
            st2 = "ACTION"
        elif spr_val >= 12.0 or (ofr_fund is not None and ofr_fund >= 0.25):
            st2 = "WATCH"
        else:
            st2 = "OK"
        items.append({"id": "m2", "cadence": "daily", "status": st2, "auto_checked": True, "summary": f"Spread {spr_lbl} {spr_val:+.1f} bps (batas <20 bps){fund_str}."})
    else:
        items.append({"id": "m2", "cadence": "daily", "status": "WATCH", "auto_checked": False, "summary": "Spread SOFR belum tersedia; cek OFR FSI secara manual."})

    # m3: Arus asing harian BEI (bank besar & komoditas)
    id_kpis = (indonesia_deep_dive or {}).get("macro_kpis") or {}
    f1d = id_kpis.get("net_foreign_1d_idr_b", id_kpis.get("idx_net_foreign_1d_idr_b"))
    fytd = id_kpis.get("net_foreign_ytd_idr_t", id_kpis.get("idx_net_foreign_ytd_idr_t"))
    idx_insts = [x for x in instruments if x.get("currency") == "IDR" and x.get("ticker", "").endswith(".JK")]
    idx_pos = sum(1 for x in idx_insts if x.get("flow_and_positioning", {}).get("flow_20d_status") == "POSITIVE")
    idx_neg = sum(1 for x in idx_insts if x.get("flow_and_positioning", {}).get("flow_20d_status") == "NEGATIVE")
    if f1d is not None or idx_insts:
        f1d_str = f"1D Rp{float(f1d):+,.1f}M" if f1d is not None else "1D N/A"
        fytd_str = f", YTD Rp{float(fytd):+,.1f}T" if fytd is not None else ""
        if (f1d is not None and float(f1d) < -200) or idx_neg > max(idx_pos * 2, 3):
            st3 = "ACTION"
        elif (fytd is not None and float(fytd) < -10) or idx_neg >= idx_pos:
            st3 = "WATCH"
        else:
            st3 = "OK"
        items.append({"id": "m3", "cadence": "daily", "status": st3, "auto_checked": True, "summary": f"Asing BEI {f1d_str}{fytd_str} | Radar 20D: {idx_pos} positif, {idx_neg} negatif."})
    else:
        items.append({"id": "m3", "cadence": "daily", "status": "WATCH", "auto_checked": False, "summary": "Arus asing BEI belum terkonfirmasi pada snapshot."})

    # m4: USD/IDR & kesegaran harga watchlist
    usdidr = _mval("usdidr")
    stale_list = [x["ticker"] for x in instruments if x.get("price_action", {}).get("is_stale")]
    if usdidr is not None:
        stale_str = f"{len(stale_list)} harga tertinggal ({', '.join(stale_list[:3])})" if stale_list else f"semua {len(instruments)} aset segar"
        if stale_list or usdidr >= 18500:
            st4 = "ACTION"
        elif usdidr >= 17000:
            st4 = "WATCH"
        else:
            st4 = "OK"
        items.append({"id": "m4", "cadence": "daily", "status": st4, "auto_checked": True, "summary": f"USD/IDR Rp{usdidr:,.0f} | Status harga: {stale_str}."})
    else:
        items.append({"id": "m4", "cadence": "daily", "status": "WATCH", "auto_checked": False, "summary": "Kurs USD/IDR belum termuat."})

    # m5: Dana Pasar Uang AS (ICI / Lipper / EPFR MMF) — pisahkan saldo (STOCK) vs arus mingguan (FLOW)
    ici_m = macro_plumbing.get("us_mmf_ici") if isinstance(macro_plumbing.get("us_mmf_ici"), dict) else None
    flows_list = list(flow_reconciliation or [])
    ici_stock_ff = next(
        (f for f in flows_list if "ici" in str(f.get("provider", "")).lower() and f.get("stock_usd_t") is not None),
        None,
    )
    ici_flow_ff = next((f for f in flows_list if "ici" in str(f.get("provider", "")).lower()), None)
    mmf_ff = next(
        (
            f for f in flows_list
            if any(k in str(f.get("asset_class", "")).lower() for k in ("money market", "mmf", "cash"))
            and str(f.get("dimension", "FLOW")).upper() == "FLOW"
        ),
        None,
    )
    stock_val_t: Optional[float] = None
    if ici_m and ici_m.get("value") is not None:
        stock_val_t = float(ici_m["value"]) / 1000.0
    elif ici_stock_ff and ici_stock_ff.get("stock_usd_t") is not None:
        stock_val_t = float(ici_stock_ff["stock_usd_t"])

    if stock_val_t is not None or mmf_ff or ici_flow_ff:
        stock_str = f"Saldo US MMF ${stock_val_t:.2f}T (STOCK)" if stock_val_t is not None else "Saldo US MMF ~$8.07T (STOCK ICI)"
        if ici_m and ici_m.get("weekly_flow") is not None:
            flow_str = f"Arus 1Mgg ICI {float(ici_m['weekly_flow']):+.2f}B USD"
        elif mmf_ff:
            flow_str = f"Arus 1Mgg {mmf_ff.get('provider', 'Global')} {float(mmf_ff.get('net_flow_usd_b', 0)):+.2f}B USD ({mmf_ff.get('period', '-')})"
        elif ici_flow_ff:
            flow_str = f"Arus 1Mgg ICI {float(ici_flow_ff.get('net_flow_usd_b', 0)):+.2f}B USD ({ici_flow_ff.get('period', '-')})"
        else:
            flow_str = "arus mingguan menunggu rilis Kamis"
        items.append({"id": "m5", "cadence": "weekly", "status": "OK", "auto_checked": True, "summary": f"{stock_str} | {flow_str}."})
    else:
        items.append({"id": "m5", "cadence": "weekly", "status": "WATCH", "auto_checked": False, "summary": "Data MMF AS (ICI) mingguan menunggu pembaruan Kamis."})

    # m6: Perbandingan apple-to-apple BofA (EPFR) vs LSEG (Lipper) pada kelas aset yang sama
    def _match_prov_asset(prov_kw: str, inc: Tuple[str, ...], exc: Tuple[str, ...] = ()) -> Optional[Dict[str, Any]]:
        for f in flows_list:
            if not isinstance(f, dict) or str(f.get("dimension", "FLOW")).upper() != "FLOW":
                continue
            p = str(f.get("provider", "")).lower()
            a = str(f.get("asset_class", "")).lower()
            if prov_kw in p and any(k in a for k in inc) and not any(x in a for x in exc):
                return f
        return None

    pair_candidates = [
        ("Ekuitas AS", ("us equit", "u.s. equit"), ("sector", "tech", "health", "finan", "small")),
        ("Ekuitas Global", ("global equit",), ("sector", "tech", "ex-us", "em")),
        ("Pasar Uang Global", ("money market", "mmf", "cash"), ("us money", "u.s. money")),
    ]
    matched_m6 = None
    for pair_label, inc_kw, exc_kw in pair_candidates:
        ep = _match_prov_asset("epfr", inc_kw, exc_kw)
        lp = _match_prov_asset("lipper", inc_kw, exc_kw)
        if ep and lp:
            matched_m6 = (pair_label, ep, lp)
            break

    if matched_m6:
        pair_label, epfr_eq, lipper_eq = matched_m6
        ev = float(epfr_eq.get("net_flow_usd_b", 0))
        lv = float(lipper_eq.get("net_flow_usd_b", 0))
        divergent = (ev * lv < 0) or (abs(ev - lv) >= 25.0)
        st6 = "WATCH" if divergent else "OK"
        lbl6 = "divergen metodologi" if divergent else "searah"
        items.append({"id": "m6", "cadence": "weekly", "status": st6, "auto_checked": True, "summary": f"{pair_label}: EPFR {ev:+.1f}B vs Lipper {lv:+.1f}B ({lbl6})."})
    else:
        items.append({"id": "m6", "cadence": "weekly", "status": "WATCH", "auto_checked": False, "summary": f"Tercatat {len(flows_list)} entri arus dana; bandingkan EPFR vs Lipper tiap Jumat."})

    # m7: Posisi CFTC COT (Emas, Perak, Tembaga, Minyak)
    cot_parts = []
    max_div = 0.0
    for cm in ("GOLD", "SILVER", "COPPER", "WTI"):
        c = (cftc_cot or {}).get(cm)
        if isinstance(c, dict) and not c.get("is_stale") and c.get("divergence_score") is not None:
            dv = float(c["divergence_score"])
            max_div = max(max_div, abs(dv))
            cot_parts.append(f"{cm} {dv:+.0f}")
    if cot_parts:
        st7 = "ACTION" if max_div >= 65.0 else ("WATCH" if max_div >= 40.0 else "OK")
        items.append({"id": "m7", "cadence": "weekly", "status": st7, "auto_checked": True, "summary": f"Divergensi COT 52M: {', '.join(cot_parts)} (ekstrem ≥65 = sinyal rotasi)."})
    else:
        items.append({"id": "m7", "cadence": "weekly", "status": "WATCH", "auto_checked": False, "summary": "Data posisi CFTC COT mingguan belum termuat."})

    # m8: Pertumbuhan Stablecoin global & risiko kredit global (OFR FSI)
    sc_val = _mval("stablecoin_mcap")
    sc_wk = _mwk("stablecoin_mcap")
    ofr_fsi = _mval("ofr_fsi")
    ofr_cred = _mval("ofr_credit")
    if sc_val is not None or ofr_fsi is not None:
        sc_txt = f"Stablecoin ${sc_val:.1f}B" + (f" ({sc_wk:+.2f}B/mgg)" if sc_wk is not None else "") if sc_val is not None else "Stablecoin N/A"
        fsi_txt = f"OFR FSI {ofr_fsi:+.2f}" + (f" (Kredit {ofr_cred:+.2f})" if ofr_cred is not None else "") if ofr_fsi is not None else "OFR FSI N/A"
        if (ofr_fsi is not None and ofr_fsi >= 1.0) or (ofr_cred is not None and ofr_cred >= 0.5):
            st8 = "ACTION"
        elif (sc_wk is not None and sc_wk < -1.0) or (ofr_fsi is not None and ofr_fsi > 0):
            st8 = "WATCH"
        else:
            st8 = "OK"
        items.append({"id": "m8", "cadence": "weekly", "status": st8, "auto_checked": True, "summary": f"{sc_txt} | {fsi_txt}."})
    else:
        items.append({"id": "m8", "cadence": "weekly", "status": "WATCH", "auto_checked": False, "summary": "Data Stablecoin & OFR FSI belum termuat."})

    # m9: DJPPR Kemenkeu — Kepemilikan asing SBN & perubahan bulanan
    sbn0 = (fixed_income_sbn or [None])[0]
    if isinstance(sbn0, dict):
        specs = sbn0.get("bond_specs") or {}
        flow_sbn = sbn0.get("ownership_stock") or sbn0.get("foreign_flow_context") or {}
        hold = flow_sbn.get("foreign_holding_idr_t")
        mom = flow_sbn.get("foreign_mom_change_idr_t")
        ytm = specs.get("ytm_gross_pct")
        st9 = "WATCH" if (mom is not None and float(mom) < 0) else "OK"
        hold_str = f"Rp{float(hold):,.1f}T" if hold is not None else "N/A"
        mom_str = f" (MoM {float(mom):+.2f}T)" if mom is not None else ""
        ytm_str = f" | FR0103 YTM {float(ytm):.2f}%" if ytm is not None else ""
        items.append({"id": "m9", "cadence": "monthly", "status": st9, "auto_checked": True, "summary": f"Kepemilikan asing SBN {hold_str}{mom_str}{ytm_str}."})
    else:
        items.append({"id": "m9", "cadence": "monthly", "status": "WATCH", "auto_checked": False, "summary": "Data kepemilikan asing SBN (DJPPR) belum tersedia."})

    # m10: Bank Indonesia (cadangan devisa, BI-Rate, SBN 10Y / SRBI)
    bi_rate = id_kpis.get("bi_rate_pct")
    fx_res = id_kpis.get("fx_reserves_usd_b")
    sbn10 = id_kpis.get("sbn_10y_yield_pct")
    if bi_rate is not None or fx_res is not None:
        st10 = "WATCH" if ((bi_rate is not None and float(bi_rate) >= 6.0) or (sbn10 is not None and float(sbn10) >= 8.0)) else "OK"
        items.append({"id": "m10", "cadence": "monthly", "status": st10, "auto_checked": True, "summary": f"BI-Rate {bi_rate or '-'}% | Cadeva ${fx_res or '-'}B | SBN 10Y {sbn10 or '-'}%."})
    else:
        items.append({"id": "m10", "cadence": "monthly", "status": "WATCH", "auto_checked": False, "summary": "Parameter BI-Rate & cadeva belum termuat."})

    # m11: World Gold Council / ETF Emas & Perak (GLD & SLV)
    gld = inst_map.get("GLD")
    slv = inst_map.get("SLV")
    if gld:
        g_ver = gld.get("verdict", "-")
        g_opp = (gld.get("scores") or {}).get("opportunity_score")
        g_opp_str = f"{float(g_opp):.0f}" if g_opp is not None else "N/A"
        if slv:
            s_opp = (slv.get("scores") or {}).get("opportunity_score")
            s_opp_str = f"{float(s_opp):.0f}" if s_opp is not None else "N/A"
            s_txt = f" | SLV {slv.get('verdict', '-')} (Opp {s_opp_str})"
        else:
            s_txt = ""
        st11 = "OK" if "BUY" in str(g_ver).upper() else "WATCH"
        items.append({"id": "m11", "cadence": "monthly", "status": st11, "auto_checked": True, "summary": f"GLD {g_ver} (Opp {g_opp_str}){s_txt}."})
    else:
        items.append({"id": "m11", "cadence": "monthly", "status": "WATCH", "auto_checked": False, "summary": "Instrumen GLD belum tersedia pada snapshot."})

    # m12: Kalender review MSCI Indonesia & FTSE Russell
    hsc_cnt = len((indonesia_deep_dive or {}).get("hsc_blacklist") or IDX_HSC_BLACKLIST)
    ihsg_ytd = id_kpis.get("ihsg_ytd_pct")
    ihsg_str = f"IHSG YTD {float(ihsg_ytd):+.1f}%" if ihsg_ytd is not None else "IHSG YTD N/A"
    st12 = "WATCH" if (ihsg_ytd is not None and float(ihsg_ytd) <= -15.0) else "OK"
    items.append({"id": "m12", "cadence": "monthly", "status": st12, "auto_checked": True, "summary": f"Guard {hsc_cnt} saham HSC Blacklist aktif | {ihsg_str} (waspadai jadwal review MSCI/FTSE)."})

    return items


# ==============================================================================
# 6. DEMO / SELF-TEST GENERATOR (VERIFIKASI OFFLINE)
# ==============================================================================

def generate_synthetic_ohlcv(end_price: float, drift_annual: float, vol_annual: float, seed: int = 42, days: int = 260, end_date: str = "2026-12-18") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=end_date, periods=days)
    dt = 1.0 / 252.0
    shocks = rng.normal((drift_annual - 0.5 * vol_annual ** 2) * dt, vol_annual * math.sqrt(dt), size=days)
    path = np.exp(np.cumsum(shocks))
    closes = path * (end_price / path[-1])
    highs = closes * (1.0 + np.abs(rng.normal(0, vol_annual * math.sqrt(dt) * 0.6, size=days)))
    lows = closes * (1.0 - np.abs(rng.normal(0, vol_annual * math.sqrt(dt) * 0.6, size=days)))
    opens = (highs + lows) / 2.0
    vols = rng.integers(500_000, 15_000_000, size=days)
    return pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols}, index=dates)


def run_demo_mode(
    base_currency: str,
    db_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    custom_fund_flows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Menjalankan simulasi end-to-end dengan angka penutupan 18 Des 2026 + dukungan recalc override deterministik."""
    ref_date = date(2026, 12, 20)
    usdidr_rate = 18448.0
    demo_specs = {
        "SPY": (730.13, 0.06, 0.14, 1),
        "^JKSE": (5191.49, -0.35, 0.22, 2),
        "DBC": (24.50, 0.12, 0.16, 3),
        "SGOV": (100.45, 0.042, 0.0021, 10),
        "IB01.L": (112.20, 0.041, 0.004, 11),
        "GLD": (336.50, -0.10, 0.15, 12),
        "SLV": (34.80, 0.12, 0.27, 33),
        "COPX": (48.20, 0.05, 0.28, 13),
        "XLE": (63.10, 0.28, 0.22, 14),
        "QQQ": (565.40, 0.14, 0.20, 34),
        "TLT": (86.20, -0.08, 0.16, 35),
        "VGK": (72.40, 0.10, 0.14, 15),
        "MCHI": (52.10, 0.08, 0.25, 36),
        "EWY": (84.60, 0.45, 0.22, 16),
        "EWT": (62.80, 0.26, 0.21, 27),
        "ADRO.JK": (2360.0, 0.15, 0.28, 17),
        "AADI.JK": (10850.0, 0.10, 0.30, 18),
        "INCO.JK": (4120.0, 0.08, 0.32, 19),
        "ANTM.JK": (1690.0, 0.16, 0.31, 37),
        "PTBA.JK": (2890.0, 0.12, 0.24, 20),
        "TINS.JK": (1245.0, 0.22, 0.36, 28),
        "MDKA.JK": (2180.0, 0.14, 0.34, 29),
        "MEDC.JK": (1320.0, 0.18, 0.30, 30),
        "BMRI.JK": (3860.0, -0.22, 0.26, 21),
        "BBCA.JK": (5750.0, -0.20, 0.22, 22),
        "BBRI.JK": (3420.0, -0.25, 0.27, 31),
        "BBNI.JK": (3910.0, -0.21, 0.26, 38),
        "MU": (806.37, 0.35, 0.48, 23),
        "BTC-USD": (44800.0, -0.45, 0.55, 24),
        "ETH-USD": (1441.0, -0.40, 0.62, 25),
        "SOL-USD": (118.50, -0.25, 0.68, 39),
        "ALGO-USD": (0.28, -0.30, 0.72, 26),
        "NEAR-USD": (2.95, -0.20, 0.70, 32),
    }
    ohlcv = {k: generate_synthetic_ohlcv(*v, end_date="2026-12-18") for k, v in demo_specs.items()}

    demo_cot = {
        "GOLD": {
            "managed_money_52w_index": 17.0,
            "managed_money_3y_index": 24.5,
            "producers_52w_index": 85.0,
            "producers_3y_index": 79.0,
            "divergence_score": 68.0,
            "divergence_3y_score": 54.5,
            "observation_date": "2026-12-15",
        },
        "SILVER": {
            "managed_money_52w_index": 26.0,
            "managed_money_3y_index": 31.0,
            "producers_52w_index": 80.0,
            "producers_3y_index": 76.0,
            "divergence_score": 54.0,
            "divergence_3y_score": 45.0,
            "observation_date": "2026-12-15",
        },
        "COPPER": {
            "managed_money_52w_index": 35.0,
            "managed_money_3y_index": 41.0,
            "producers_52w_index": 75.0,
            "producers_3y_index": 72.0,
            "divergence_score": 40.0,
            "divergence_3y_score": 31.0,
            "observation_date": "2026-12-15",
        },
        "WTI": {
            "managed_money_52w_index": 4.0,
            "managed_money_3y_index": 11.0,
            "producers_52w_index": 78.0,
            "producers_3y_index": 81.0,
            "divergence_score": 74.0,
            "divergence_3y_score": 70.0,
            "observation_date": "2026-12-15",
        },
    }

    demo_tff = {
        "SP500_EMINI": {
            "dimension": "POSITIONING",
            "provider": "CFTC_TFF_SOCRATA",
            "observation_date": "2026-12-15",
            "asset_mgr_net": 912450.0,
            "asset_mgr_52w_index": 64.2,
            "asset_mgr_3y_index": 71.5,
            "lev_funds_net": -384200.0,
            "lev_funds_52w_index": 28.4,
            "lev_funds_3y_index": 32.0,
            "divergence_score": 35.8,
        },
        "UST_10Y": {
            "dimension": "POSITIONING",
            "provider": "CFTC_TFF_SOCRATA",
            "observation_date": "2026-12-15",
            "asset_mgr_net": 1620400.0,
            "asset_mgr_52w_index": 78.0,
            "asset_mgr_3y_index": 82.4,
            "lev_funds_net": -1910200.0,
            "lev_funds_52w_index": 19.5,
            "lev_funds_3y_index": 22.1,
            "divergence_score": 58.5,
        },
        "UST_2Y": {
            "dimension": "POSITIONING",
            "provider": "CFTC_TFF_SOCRATA",
            "observation_date": "2026-12-15",
            "asset_mgr_net": 1410800.0,
            "asset_mgr_52w_index": 71.5,
            "asset_mgr_3y_index": 74.0,
            "lev_funds_net": -1640500.0,
            "lev_funds_52w_index": 23.0,
            "lev_funds_3y_index": 26.8,
            "divergence_score": 48.5,
        },
    }

    # Contoh override flow terukur (memisahkan horizon 20D vs YTD!) + merge db_overrides agar recalc penuh!
    merged_flows: Dict[str, Dict[str, Any]] = {
        "ADRO.JK": {"flow_score": 45.0, "flow_20d_status": "NEGATIVE", "fundamental_score": 72.0, "note": "YTD asing +Rp1,55T, tetapi 20D & 18 Des net sell (-Rp27M)"},
        "BMRI.JK": {"flow_score": 18.0, "flow_20d_status": "NEGATIVE", "fundamental_score": 82.0, "note": "Distribusi asing berat (-Rp19,06T YTD; 18 Des -Rp75M)"},
        "BBCA.JK": {"flow_score": 30.0, "flow_20d_status": "NEGATIVE", "fundamental_score": 85.0, "note": "Asing +Rp389,8M (1 hari) belum membalik tren -Rp32,2T YTD"},
        "BBRI.JK": {"flow_score": 20.0, "flow_20d_status": "NEGATIVE", "fundamental_score": 78.0, "note": "Outflow asing berat (-Rp24,8T YTD) di tengah overhang MSCI"},
        "MU": {"flow_score": 65.0, "flow_20d_status": "POSITIVE", "fundamental_score": 92.0, "note": "FQ1 $63,6B (+366% YoY), volatilitas tinggi pasca-OPEX"},
        "VGK": {"flow_score": 82.0, "flow_20d_status": "POSITIVE", "fundamental_score": 70.0, "note": "LSEG European Equity inflow +$13,59B (pekan 16 Des)"},
    }
    if db_overrides:
        for tk, ov in db_overrides.items():
            prev = merged_flows.get(tk, {})
            merged_flows[tk] = {
                **prev,
                **ov,
                "note": f"[DB Override] {ov['note']}",
            }

    analyzed = []
    for meta in INSTRUMENT_UNIVERSE:
        tk = meta["ticker"]
        bm = meta.get("benchmark")
        res = analyze_instrument(
            meta=meta,
            df=ohlcv.get(tk),
            bench_df=ohlcv.get(bm),
            cot_data=demo_cot,
            flow_override=merged_flows.get(tk),
            base_currency=base_currency,
            ref_date=ref_date,
            usdidr_rate=usdidr_rate,
        )
        analyzed.append(res)

    sbn_fr0103 = calculate_sbn_bond_math(
        series_code="FR0103",
        clean_price_pct=91.20,
        coupon_rate_pct=6.75,
        maturity_date_str="2035-07-15",
        settlement_date_str="2026-12-18",
        tax_rate=0.10,
        target_yield_bps=-75.0,
        stop_yield_bps=50.0,
        accrued_interest_pct=2.87,
        foreign_holding_idr_t=943.16,
        foreign_mom_change_idr_t=27.06,
    )

    macro_plumbing = {
        "ust_10y": make_provenance_metric("ust_10y", "PRICE_ACTION", "US_TREASURY", 4.98, "PERCENT", "2026-12-18", "https://home.treasury.gov/", weekly_flow=0.10),
        "ust_2y": make_provenance_metric("ust_2y", "PRICE_ACTION", "US_TREASURY", 4.81, "PERCENT", "2026-12-18", "https://home.treasury.gov/", weekly_flow=0.07),
        "ust_3m": make_provenance_metric("ust_3m", "PRICE_ACTION", "US_TREASURY", 4.42, "PERCENT", "2026-12-18", "https://home.treasury.gov/", weekly_flow=0.05),
        "ust_30y": make_provenance_metric("ust_30y", "PRICE_ACTION", "US_TREASURY", 5.37, "PERCENT", "2026-12-18", "https://home.treasury.gov/", weekly_flow=0.11),
        "curve_10y_2y": make_provenance_metric("curve_10y_2y", "PRICE_ACTION", "US_TREASURY_DERIVED", 0.17, "PERCENT", "2026-12-18", "https://home.treasury.gov/"),
        "on_rrp": make_provenance_metric("on_rrp", "STOCK", "NY_FED", 0.468, "USD_BILLION", "2026-12-18", "https://www.newyorkfed.org/markets/desk-operations/reverse-repo", weekly_flow=-0.12),
        "sofr": make_provenance_metric("sofr", "PRICE_ACTION", "NY_FED", 4.17, "PERCENT", "2026-12-17", "https://www.newyorkfed.org/markets/reference-rates/sofr"),
        "effr": make_provenance_metric("effr", "PRICE_ACTION", "NY_FED", 4.14, "PERCENT", "2026-12-17", "https://www.newyorkfed.org/markets/reference-rates/effr"),
        "sofr_effr_spread_bps": make_provenance_metric("sofr_effr_spread_bps", "PRICE_ACTION", "NY_FED_DERIVED", 3.0, "BPS", "2026-12-17", "https://www.newyorkfed.org/markets/reference-rates/sofr"),
        "sofr_iorb_spread_bps": make_provenance_metric("sofr_iorb_spread_bps", "PRICE_ACTION", "FRED_DERIVED", 13.0, "BPS", "2026-12-18", "https://fred.stlouisfed.org/series/SOFR"),
        "ofr_fsi": make_provenance_metric("ofr_fsi", "PRICE_ACTION", "OFR_TREASURY", -1.294, "INDEX", "2026-12-16", "https://www.financialresearch.gov/financial-stress-index/", weekly_flow=-0.04),
        "ofr_credit": make_provenance_metric("ofr_credit", "PRICE_ACTION", "OFR_TREASURY", -0.677, "INDEX", "2026-12-16", "https://www.financialresearch.gov/financial-stress-index/"),
        "ofr_funding": make_provenance_metric("ofr_funding", "PRICE_ACTION", "OFR_TREASURY", -0.131, "INDEX", "2026-12-16", "https://www.financialresearch.gov/financial-stress-index/"),
        "dxy": make_provenance_metric("dxy", "PRICE_ACTION", "ICE/YAHOO", 106.45, "INDEX", "2026-12-18", "https://finance.yahoo.com/quote/DX-Y.NYB"),
        "usdidr": make_provenance_metric("usdidr", "PRICE_ACTION", "BI/YAHOO", usdidr_rate, "IDR", "2026-12-18", "https://www.bi.go.id/"),
        "us_mmf_ici": make_provenance_metric("us_mmf_ici", "STOCK", "ICI", 8068.0, "USD_BILLION", "2026-12-16", "https://www.ici.org/research/stats/mmf", weekly_flow=-23.22),
        "stablecoin_mcap": make_provenance_metric("global_stablecoin_mcap", "STOCK", "DefiLlama", 278.48, "USD_BILLION", "2026-12-18", "https://defillama.com/stablecoins", weekly_flow=-2.10),
    }

    flow_reconciliation = custom_fund_flows if custom_fund_flows else build_default_flow_reconciliation()
    indonesia_deep_dive = build_indonesia_deep_dive(analyzed, db_overrides or {}, usdidr_rate=usdidr_rate, jkse_df=ohlcv.get("^JKSE"))
    matrix_4d = build_matrix_4d(
        macro_plumbing,
        demo_cot,
        analyzed,
        [sbn_fr0103],
        flow_reconciliation=flow_reconciliation,
        indonesia_deep_dive=indonesia_deep_dive,
    )
    alert_triggers = build_alert_triggers(analyzed)
    data_health = build_data_health_audit(
        macro_plumbing, demo_cot, demo_tff, indonesia_deep_dive, analyzed, ohlcv=ohlcv, ref_date=ref_date
    )
    checklist_auto = evaluate_monitoring_checklist(
        macro_plumbing, demo_cot, flow_reconciliation, indonesia_deep_dive, [sbn_fr0103], analyzed
    )

    return {
        "meta": {
            "engine_version": "1.2.0-prd",
            "mode": "DEMO_SYNTHETIC_VERIFICATION",
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "base_currency": base_currency,
            "db_overrides_applied": len(db_overrides or {}),
            "disclaimer": "Alat riset kuantitatif deterministik (PRD v1.1+), bukan nasihat investasi personal.",
        },
        "macro_plumbing": macro_plumbing,
        "cftc_cot": demo_cot,
        "cftc_tff": demo_tff,
        "flow_reconciliation": flow_reconciliation,
        "matrix_4d": matrix_4d,
        "indonesia_deep_dive": indonesia_deep_dive,
        "alert_triggers": alert_triggers,
        "data_health": data_health,
        "checklist_auto": checklist_auto,
        "fixed_income_sbn": [sbn_fr0103],
        "instruments": analyzed,
    }


# ==============================================================================
# 7. MAIN CLI ENTRYPOINT
# ==============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description="Global Money Flow & Capital Rotation Radar Engine (PRD v1.1)")
    parser.add_argument("--base-currency", default="IDR", choices=["IDR", "USD"], help="Mata uang dasar portofolio")
    parser.add_argument("--output", default="radar_snapshot.json", help="Nama file output JSON")
    parser.add_argument("--demo", action="store_true", help="Jalankan mode uji offline/demo tanpa panggilan API eksternal")
    args = parser.parse_args()

    if args.demo:
        snapshot = run_demo_mode(base_currency=args.base_currency)
    else:
        fred_key = os.getenv("FRED_API_KEY")
        macro = fetch_fred_macro(fred_key)
        stablecoins = fetch_defillama_stablecoins()
        cot = fetch_cftc_cot_disaggregated()

        all_tickers = sorted(
            {m["ticker"] for m in INSTRUMENT_UNIVERSE if not m.get("is_parameter_benchmark")}
            | {m["benchmark"] for m in INSTRUMENT_UNIVERSE if m.get("benchmark")}
            | {"IDR=X", "DX-Y.NYB"}
        )
        ohlcv = fetch_ohlcv_yfinance(all_tickers, period="1y")
        usdidr_rate = float(ohlcv["IDR=X"]["Close"].iloc[-1]) if "IDR=X" in ohlcv else 18448.0

        analyzed = [
            analyze_instrument(
                meta=m,
                df=ohlcv.get(m["ticker"]),
                bench_df=ohlcv.get(m.get("benchmark")),
                cot_data=cot,
                flow_override=None,
                base_currency=args.base_currency,
                usdidr_rate=usdidr_rate,
            )
            for m in INSTRUMENT_UNIVERSE
        ]

        sbn_fr0103 = calculate_sbn_bond_math(
            series_code="FR0103",
            clean_price_pct=91.20,
            coupon_rate_pct=6.75,
            maturity_date_str="2035-07-15",
            settlement_date_str=date.today().strftime("%Y-%m-%d"),
            tax_rate=0.10,
            target_yield_bps=-75.0,
            stop_yield_bps=50.0,
        )

        macro_plumbing = {**macro, "stablecoin_mcap": stablecoins}
        snapshot = {
            "meta": {
                "engine_version": "1.1.0-prd",
                "mode": "LIVE",
                "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "base_currency": args.base_currency,
            },
            "macro_plumbing": macro_plumbing,
            "cftc_cot": cot,
            "flow_reconciliation": build_default_flow_reconciliation(),
            "matrix_4d": build_matrix_4d(macro_plumbing, cot, analyzed, [sbn_fr0103]),
            "indonesia_deep_dive": build_indonesia_deep_dive(analyzed, {}, usdidr_rate=usdidr_rate),
            "alert_triggers": build_alert_triggers(analyzed),
            "fixed_income_sbn": [sbn_fr0103],
            "instruments": analyzed,
        }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)

    print(f"[OK] Snapshot tersimpan di {args.output}")
    print(f"     Total instrumen: {len(snapshot['instruments'])} | SBN Bond Math: {len(snapshot['fixed_income_sbn'])}")


if __name__ == "__main__":
    main()
