"""Kontrak provenance, evaluasi umur data, dan pengaman verdict bersama."""

from __future__ import annotations

import copy
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional, Tuple

import numpy as np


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


def parse_utc_timestamp(raw_ts: Any) -> Optional[datetime]:
    """Parse timestamp ISO-8601 menjadi datetime UTC (tanpa offset dianggap UTC); None bila kosong/rusak."""
    raw = str(raw_ts or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", raw))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        return None


def flow_override_age(raw_ts: Any, ref_date: date) -> Optional[int]:
    """
    P1.1-01: Umur flow_override dalam hari (UTC), atau None bila timestamp kosong, tidak bisa diparse,
    atau bertanggal setelah ref_date. None berarti umur tidak diketahui dan tidak boleh dianggap FRESH.
    """
    dt = parse_utc_timestamp(raw_ts)
    if dt is None:
        return None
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
