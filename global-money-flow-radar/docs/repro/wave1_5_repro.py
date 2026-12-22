"""
Wave 1.5 — Deterministic Reproduction & Verification Script (5 Experiments)
===========================================================================
Repo-local, offline-deterministic reproduction harness for QUANT_AUDIT_TRACKER.md.
Run from `global-money-flow-radar/backend`:
    .venv/bin/python ../docs/repro/wave1_5_repro.py
"""
from __future__ import annotations

import platform
import sys
from dataclasses import replace as dc_replace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pandas as pd

from app import scheduler
from app.ai_validator import (
    validate_flow_override_deterministic,
    validate_fund_flow_deterministic,
)
from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    calculate_sbn_bond_math,
    fetch_cftc_cot_disaggregated,
    generate_synthetic_ohlcv,
)


def print_header(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


# ------------------------------------------------------------------------------
# EXPERIMENT 1: Stale Data Carry-Forward (5 consecutive fetch failures)
# ------------------------------------------------------------------------------
def exp1_stale_data_carry_forward() -> dict:
    print_header("EXP 1 — STALE DATA CARRY-FORWARD (5x Kegagalan Fetch Berturut-turut)")
    day1 = date(2026, 12, 10)
    gld_meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
    df_day1 = generate_synthetic_ohlcv(300.0, 0.25, 0.14, seed=42, end_date=day1.isoformat(), days=260)
    inst_day1 = analyze_instrument(
        meta=gld_meta,
        df=df_day1,
        bench_df=df_day1,
        cot_data={},
        flow_override={
            "flow_score": 85.0,
            "flow_20d_status": "POSITIVE",
            "fundamental_score": 80.0,
            "note": "Inflow ETF emas",
        },
        base_currency="IDR",
        usdidr_rate=18400.0,
        ref_date=day1,
    )
    print(
        f"Day 1 ({day1}): obs_date={inst_day1['price_action']['observation_date']}, "
        f"is_stale={inst_day1['price_action']['is_stale']}, "
        f"confidence={inst_day1['scores']['evidence_confidence']}, "
        f"verdict={inst_day1['verdict']}"
    )

    prev_snap = {
        "macro_plumbing": {
            "ust_10y": {"value": 4.95, "observation_date": "2026-12-10", "is_stale": False},
            "ofr_fsi": {"value": -1.2, "observation_date": "2026-12-10", "is_stale": False},
            "usdidr": {"value": 18400.0, "observation_date": "2026-12-10", "is_stale": False},
        },
        "cftc_cot": {
            "GOLD": {
                "observation_date": "2026-11-15",
                "is_stale": False,
                "managed_money_52w_index": 15.0,
                "producers_52w_index": 88.0,
                "divergence_score": 73.0,
            }
        },
        "cftc_tff": {},
        "instruments": [inst_day1],
    }

    live_settings = dc_replace(scheduler.settings, demo_mode=False, fred_api_key="")

    # 1A: Cold SLV outage crash check (BONUS-02)
    outage_crash = None
    try:
        with (
            patch.object(scheduler, "settings", live_settings),
            patch.object(scheduler.cache, "get_json", return_value=prev_snap),
            patch.object(scheduler, "get_all_flow_overrides", return_value={}),
            patch.object(scheduler, "list_fund_flow_entries", return_value=[]),
            patch.object(scheduler, "get_custom_universe", return_value=[]),
            patch.object(scheduler, "get_indonesia_macro_override", return_value=None),
            patch.object(scheduler, "fetch_us_treasury_yield_curve", return_value={}),
            patch.object(scheduler, "fetch_nyfed_rates_and_rrp", return_value={}),
            patch.object(scheduler, "fetch_ofr_fsi", return_value={}),
            patch.object(scheduler, "fetch_defillama_stablecoins", return_value={"error": "timeout"}),
            patch.object(
                scheduler, "fetch_cftc_cot_disaggregated", return_value={"GOLD": {"error": "timeout", "is_stale": True}}
            ),
            patch.object(scheduler, "fetch_cftc_tff_financial", return_value={}),
            patch.object(scheduler, "fetch_ohlcv_yfinance", return_value={}),
        ):
            scheduler.build_radar_snapshot("IDR")
    except Exception as exc:
        outage_crash = f"{type(exc).__name__}: {exc}"
        print(f"  [BONUS-02] Cold SLV outage crashed build_radar_snapshot -> {outage_crash}")

    # 1B: Warm cache carry-forward over 5 consecutive fetch failures (QA-09)
    all_day1_insts = [inst_day1]
    for m in INSTRUMENT_UNIVERSE:
        if m["ticker"] == "GLD":
            continue
        all_day1_insts.append(
            analyze_instrument(m, df_day1, df_day1, {}, None, base_currency="IDR", usdidr_rate=18400.0, ref_date=day1)
        )
    current_snap = {**prev_snap, "instruments": all_day1_insts}
    for _ in range(5):
        with (
            patch.object(scheduler, "settings", live_settings),
            patch.object(scheduler.cache, "get_json", return_value=current_snap),
            patch.object(scheduler, "get_all_flow_overrides", return_value={}),
            patch.object(scheduler, "list_fund_flow_entries", return_value=[]),
            patch.object(scheduler, "get_custom_universe", return_value=[]),
            patch.object(scheduler, "get_indonesia_macro_override", return_value=None),
            patch.object(scheduler, "fetch_us_treasury_yield_curve", return_value={}),
            patch.object(scheduler, "fetch_nyfed_rates_and_rrp", return_value={}),
            patch.object(scheduler, "fetch_ofr_fsi", return_value={}),
            patch.object(scheduler, "fetch_defillama_stablecoins", return_value={"error": "timeout"}),
            patch.object(
                scheduler, "fetch_cftc_cot_disaggregated", return_value={"GOLD": {"error": "timeout", "is_stale": True}}
            ),
            patch.object(scheduler, "fetch_cftc_tff_financial", return_value={}),
            patch.object(scheduler, "fetch_ohlcv_yfinance", return_value={}),
        ):
            current_snap = scheduler.build_radar_snapshot("IDR")

    gld_after = next(i for i in current_snap["instruments"] if i["ticker"] == "GLD")
    cot_gold_after = current_snap["cftc_cot"].get("GOLD", {})
    dh = current_snap["data_health"]

    print(f"After 5 consecutive failures (today={date.today()}):")
    print(
        f"  GLD obs_date={gld_after['price_action']['observation_date']} "
        f"(age={(date.today() - day1).days} calendar days)"
    )
    print(
        f"  GLD actual   -> is_stale={gld_after['price_action']['is_stale']}, "
        f"confidence={gld_after['scores']['evidence_confidence']}, verdict={gld_after['verdict']}"
    )
    print("  GLD expected -> is_stale=True, confidence=LOW, verdict='WAIT — STALE DATA'")
    print(
        f"  COT GOLD obs_date={cot_gold_after.get('observation_date')} -> "
        f"actual is_stale={cot_gold_after.get('is_stale')} (expected True)"
    )
    print(f"  data_health status={dh['status']}, warnings_count={dh['warnings_count']}")

    passed = (
        outage_crash is None
        and gld_after["price_action"]["is_stale"] is True
        and gld_after["scores"]["evidence_confidence"] == "LOW"
        and gld_after["verdict"] == "WAIT — STALE DATA"
        and cot_gold_after.get("is_stale") is True
    )
    print(f"RESULT: {'PASS' if passed else 'FAIL (QA-09 / BONUS-02)'}")
    return {"passed": passed, "outage_crash": outage_crash}


# ------------------------------------------------------------------------------
# EXPERIMENT 2: Momentum & Short-History Trend Inflation (30, 50, 100, 200 bars)
# ------------------------------------------------------------------------------
def exp2_momentum_short_history() -> dict:
    print_header("EXP 2 — MOMENTUM & SHORT-HISTORY TREND INFLATION (30, 50, 100, 200 bar)")
    meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
    ref = date(2026, 12, 22)
    full_df = generate_synthetic_ohlcv(100.0, 0.35, 0.12, seed=99, end_date=ref.isoformat(), days=260)
    rows = []
    for n in (30, 50, 100, 200):
        sub = full_df.tail(n).copy()
        res = analyze_instrument(meta, sub, None, {}, None, base_currency="IDR", ref_date=ref)
        pa = res["price_action"]
        sc = res["scores"]
        rows.append(
            {
                "bars": n,
                "ema20": pa.get("ema20"),
                "sma50": pa.get("sma50"),
                "sma200": pa.get("sma200"),
                "momentum_score": sc["momentum_score"],
                "confidence": sc["evidence_confidence"],
            }
        )
        print(
            f"  bars={n:3d} | close={pa['last_close']:6.2f} | ema20={pa.get('ema20')} | "
            f"sma50={pa.get('sma50')} | sma200={pa.get('sma200')} | "
            f"mom={sc['momentum_score']:5.1f} | conf={sc['evidence_confidence']:6s}"
        )

    res_30_bench = analyze_instrument(
        meta,
        full_df.tail(30),
        full_df.tail(30) * 0.98,
        {},
        {"flow_score": 80, "flow_20d_status": "POSITIVE", "note": "Inflow"},
        base_currency="IDR",
        ref_date=ref,
    )
    print(
        f"  30-bar w/ flow_override -> confidence={res_30_bench['scores']['evidence_confidence']} "
        f"(expected MEDIUM/LOW because SMA50/SMA200/RS60/RS120 missing)"
    )

    r30 = rows[0]
    r100 = rows[2]
    passed = (
        r30["sma50"] is None
        and r30["sma200"] is None
        and r100["sma200"] is None
        and res_30_bench["scores"]["evidence_confidence"] != "HIGH"
    )
    print(f"RESULT: {'PASS' if passed else 'FAIL (AQ-02 / AQ-07)'}")
    return {"passed": passed}


# ------------------------------------------------------------------------------
# EXPERIMENT 3: CFTC History Length (10, 52, 156 observations) & Min-Max vs Percentile
# ------------------------------------------------------------------------------
def exp3_cftc_history_and_percentile() -> dict:
    print_header("EXP 3 — CFTC COT HISTORY (10, 52, 156 obs) & MIN-MAX vs PERCENTILE")

    class FakeResp:
        def __init__(self, payload):
            self._p = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._p

    def make_rows(n: int) -> list:
        base_d = date(2026, 12, 15)
        out = []
        for i in range(n):
            d = (base_d - timedelta(days=7 * i)).isoformat()
            mm = 50.0 if i == 0 else (1000.0 if i == 1 else float(i % 40))
            out.append(
                {
                    "report_date_as_yyyy_mm_dd": d,
                    "m_money_positions_long_all": str(mm + 10000),
                    "m_money_positions_short_all": "10000",
                    "prod_merc_positions_long": "5000",
                    "prod_merc_positions_short": str(5000 + mm),
                }
            )
        return out

    results = {}
    for n in (10, 52, 156):
        fake_rows = make_rows(n)
        with patch("app.radar_engine.requests.get", return_value=FakeResp(fake_rows)):
            res = fetch_cftc_cot_disaggregated()
        gold = res.get("GOLD", {})
        mm_vals = [float(r["m_money_positions_long_all"]) - float(r["m_money_positions_short_all"]) for r in fake_rows]
        emp_pct = (sum(1 for v in mm_vals if v <= mm_vals[0]) / len(mm_vals)) * 100.0
        results[n] = {
            "mm_52w_index": gold.get("managed_money_52w_index"),
            "mm_3y_index": gold.get("managed_money_3y_index"),
            "empirical_percentile": round(emp_pct, 1),
        }
        print(
            f"  n={n:3d} weeks | actual mm_52w_index={gold.get('managed_money_52w_index')} | "
            f"actual mm_3y_index={gold.get('managed_money_3y_index')} | "
            f"true empirical percentile={emp_pct:.1f}%"
        )

    passed = (
        results[10]["mm_52w_index"] is None
        and results[10]["mm_3y_index"] is None
        and results[52]["mm_3y_index"] is None
    )
    print(f"RESULT: {'PASS' if passed else 'FAIL (QA-10)'}")
    return {"passed": passed}


# ------------------------------------------------------------------------------
# EXPERIMENT 4: Bond Math Dirty-Price YTM vs Independent Exact Act/Act Benchmark
# ------------------------------------------------------------------------------
def _exact_act_act_fr0103(settle: date, clean_price: float = 91.20) -> dict:
    """Independent Act/Act ICMA benchmark for FR0103 (6.75% semiannual, 15 Jan / 15 Jul, mat 2035-07-15)."""
    coupon_annual = 6.75
    freq = 2
    c = coupon_annual / freq
    # Generate actual coupon dates after settle up to 2035-07-15
    all_cpns = []
    for y in range(2025, 2036):
        all_cpns.append(date(y, 1, 15))
        all_cpns.append(date(y, 7, 15))
    future_cpns = [d for d in all_cpns if d > settle and d <= date(2035, 7, 15)]
    prev_cpn = max(d for d in all_cpns if d <= settle)
    next_cpn = future_cpns[0]
    days_in_period = (next_cpn - prev_cpn).days
    days_accrued = (settle - prev_cpn).days
    days_to_next = (next_cpn - settle).days
    w = days_to_next / days_in_period
    exact_ai = c * (days_accrued / days_in_period)
    dirty_price = clean_price + exact_ai
    n_exact = len(future_cpns)

    def pv_dirty(y: float) -> float:
        r = y / freq
        pv = sum(c / ((1.0 + r) ** (w + k)) for k in range(n_exact))
        pv += 100.0 / ((1.0 + r) ** (w + n_exact - 1))
        return pv

    lo, hi = -0.05, 0.50
    for _ in range(100):
        mid = (lo + hi) / 2.0
        if pv_dirty(mid) > dirty_price:
            lo = mid
        else:
            hi = mid
    ytm = (lo + hi) / 2.0
    r = ytm / freq
    mac = (
        sum(((w + k) / freq) * (c / ((1.0 + r) ** (w + k))) for k in range(n_exact))
        + ((w + n_exact - 1) / freq) * (100.0 / ((1.0 + r) ** (w + n_exact - 1)))
    ) / dirty_price
    mod = mac / (1.0 + r)
    return {
        "n_coupons": n_exact,
        "w": w,
        "ai": exact_ai,
        "dirty": dirty_price,
        "ytm_pct": ytm * 100.0,
        "mod_dur": mod,
    }


def exp4_bond_math_exact_comparison() -> dict:
    print_header("EXP 4 — BOND MATH FR0103 (Disaggregated Sub-Checks vs Independent Act/Act)")
    sub_checks = {}
    for label, settle in (("near-coupon 2026-12-22", date(2026, 12, 22)), ("mid-coupon 2026-10-15", date(2026, 10, 15))):
        bm = _exact_act_act_fr0103(settle, 91.20)
        res = calculate_sbn_bond_math(
            series_code="FR0103",
            clean_price_pct=91.20,
            coupon_rate_pct=6.75,
            maturity_date_str="2035-07-15",
            settlement_date_str=settle.isoformat(),
            tax_rate=0.10,
            target_yield_bps=-75.0,
            stop_yield_bps=50.0,
            accrued_interest_pct=round(bm["ai"], 4),
        )
        specs = res["bond_specs"]
        ytm_diff_bps = (specs["ytm_gross_pct"] - bm["ytm_pct"]) * 100.0
        mod_diff = specs["modified_duration_yrs"] - bm["mod_dur"]
        print(f"  [{label}] Exact (n={bm['n_coupons']}, w={bm['w']:.4f}, AI={bm['ai']:.4f}%): "
              f"YTM={bm['ytm_pct']:.3f}%, ModDur={bm['mod_dur']:.2f}y")
        print(f"  [{label}] Actual: YTM={specs['ytm_gross_pct']:.3f}% (diff={ytm_diff_bps:+.1f} bps -> "
              f"{'PASS' if abs(ytm_diff_bps) < 1.0 else 'FAIL'}), "
              f"ModDur={specs['modified_duration_yrs']:.2f}y (diff={mod_diff:+.2f}y -> "
              f"{'PASS' if abs(mod_diff) < 0.02 else 'FAIL'})")
        sub_checks[label] = {
            "ytm_pass": abs(ytm_diff_bps) < 1.0,
            "mod_pass": abs(mod_diff) < 0.02,
            "rr": res["scenario_math"]["risk_reward_ratio"],
        }

    # R:R horizon check & adversarial B01/B02
    b01_valerr = False
    try:
        calculate_sbn_bond_math("FR0103", 0.0, 6.75, "2035-07-15", "2026-12-22")
    except ValueError:
        b01_valerr = True
    except Exception as e:
        print(f"  [B01 clean_price=0] raised {type(e).__name__} (expected ValueError) -> FAIL")

    b02_valerr = False
    try:
        calculate_sbn_bond_math("FR0103", 91.2, -5.0, "2035-07-15", "2026-12-22")
        print("  [B02 coupon=-5%] ACCEPTED without ValueError -> FAIL")
    except ValueError:
        b02_valerr = True

    all_ytm_pass = all(v["ytm_pass"] for v in sub_checks.values())
    all_mod_pass = all(v["mod_pass"] for v in sub_checks.values())
    passed = all_ytm_pass and all_mod_pass and b01_valerr and b02_valerr
    print(f"RESULT: {'PASS' if passed else 'FAIL (AQ-04 / AQ-05 / AQ-06 / B01-B02)'}")
    return {"passed": passed}


# ------------------------------------------------------------------------------
# EXPERIMENT 5: AI Evidence Validator (Unknown Date, Numeric Mismatch, Same-Domain)
# ------------------------------------------------------------------------------
def exp5_ai_evidence_validator() -> dict:
    print_header("EXP 5 — AI EVIDENCE VALIDATOR (Unknown Date, Numeric Mismatch, Same-Domain)")
    today_iso = date.today().isoformat()
    old_iso = (date.today() - timedelta(days=20)).isoformat()

    c5a = validate_flow_override_deterministic(
        {
            "ticker": "BBCA.JK",
            "flow_score": 82,
            "flow_20d_status": "POSITIVE",
            "source_url": "https://www.reuters.com/markets/bbca-1",
            "evidence_quote": "BBCA naik 2% kemarin di harga 5950",
        },
        [
            {"title": "BBCA rally 1", "url": "https://www.reuters.com/markets/bbca-1", "published": "fetched"},
            {"title": "BBCA rally 2", "url": "https://www.reuters.com/markets/bbca-2", "published": "fetched"},
        ],
    )
    c5b = validate_fund_flow_deterministic(
        {
            "provider": "LSEG (Lipper)",
            "dimension": "FLOW",
            "net_flow_usd_b": 95.0,
            "source_url": "https://www.reuters.com/markets/funds-1",
            "evidence_quote": "Global equity funds drew $12.54 billion in weekly inflows",
        },
        [
            {"title": "Global equity fund flows rise", "url": "https://www.reuters.com/markets/funds-1", "published": today_iso},
            {"title": "Another unrelated ETF fund flow article", "url": "https://www.reuters.com/markets/funds-2", "published": today_iso},
        ],
    )
    c5c = validate_flow_override_deterministic(
        {
            "ticker": "BBCA.JK",
            "flow_score": 82,
            "flow_20d_status": "POSITIVE",
            "source_url": "https://www.reuters.com/markets/bbca-old",
            "evidence_quote": "BBCA net buy Rp630 miliar",
        },
        [{"title": "BBCA net buy", "url": "https://www.reuters.com/markets/bbca-old", "published": old_iso}],
    )
    c5d = validate_flow_override_deterministic(
        {
            "ticker": "BBCA.JK",
            "flow_score": 82,
            "flow_20d_status": "POSITIVE",
            "source_url": "https://www.idx.co.id/bbca",
            "evidence_quote": "BBCA net buy Rp630 miliar",
        },
        [{"title": "BBCA net buy", "url": "https://www.idx.co.id/bbca", "published": "not-a-valid-date"}],
    )

    print(f"  5A (published='fetched' + 2 SAME-domain + non-flow quote) -> actual={c5a['status']} (expected != PASS)")
    print(f"  5B (extracted $95B vs quote '$12.54B' + 2 SAME-domain)    -> actual={c5b['status']} (expected != PASS)")
    print(f"  5C (known old date {old_iso}, 20d)                        -> actual={c5c['status']} (expected REJECT)")
    print(f"  5D (broken date 'not-a-valid-date' on Tier-1)             -> actual={c5d['status']} (expected != PASS)")

    passed = (
        c5a["status"] != "PASS"
        and c5b["status"] != "PASS"
        and c5c["status"] == "REJECT"
        and c5d["status"] != "PASS"
    )
    print(f"RESULT: {'PASS' if passed else 'FAIL (AI-01 / AI-02 / AI-03)'}")
    return {"passed": passed}


if __name__ == "__main__":
    print(f"Environment: Python {platform.python_version()} | pandas {pd.__version__} | OS {platform.system()}")
    summary = {
        "exp1_stale_carry_forward": exp1_stale_data_carry_forward(),
        "exp2_momentum_short_history": exp2_momentum_short_history(),
        "exp3_cftc_history": exp3_cftc_history_and_percentile(),
        "exp4_bond_math": exp4_bond_math_exact_comparison(),
        "exp5_ai_evidence": exp5_ai_evidence_validator(),
    }
    print("\n" + "=" * 78)
    print("WAVE 1.5 SUMMARY")
    print("=" * 78)
    for k, v in summary.items():
        print(f"  {k:30s}: {'PASS' if v['passed'] else 'FAIL'}")
