"""Engine teknikal, R:R 3 skenario, skoring 4 dimensi, dan gatekeeper verdict."""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.radar_freshness import (
    FLOW_OVERRIDE_DECAY_DAYS,
    FLOW_OVERRIDE_MAX_AGE_DAYS,
    RISK_GATE_THRESHOLD,
    apply_buy_guards,
    clamp,
    combine_evidence_dimensions,
    flow_override_age,
    trading_days_stale,
    utc_today,
)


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
