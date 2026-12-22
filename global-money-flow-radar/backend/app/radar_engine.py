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
    python -m app.radar_engine --base-currency IDR --output radar_snapshot.json

  Demo / Offline Verification Mode (uji seluruh rumus matematika & skema JSON):
    python -m app.radar_engine --demo --base-currency IDR --output radar_snapshot_demo.json

Implementasi dipecah per modul (W1-05); file ini tetap menjadi pintu masuk publik dan me-re-export semuanya.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

try:
    import requests  # noqa: F401  (dipakai test untuk patch app.radar_engine.requests)
except ImportError:
    requests = None

from app.radar_universe import (  # noqa: F401
    INSTRUMENT_UNIVERSE,
    IDX_HSC_BLACKLIST,
    FRED_SERIES,
)
from app.radar_freshness import (  # noqa: F401
    MACRO_SLA_DAYS,
    CFTC_MAX_AGE_DAYS,
    FLOW_OVERRIDE_DECAY_DAYS,
    ACCRUED_INTEREST_TOLERANCE_PCT,
    FLOW_OVERRIDE_MAX_AGE_DAYS,
    RISK_GATE_THRESHOLD,
    utc_today,
    make_provenance_metric,
    clamp,
    trading_days_stale,
    flow_override_age,
    combine_evidence_dimensions,
    apply_buy_guards,
    reevaluate_carried_forward_metric,
    reevaluate_carried_forward_cftc,
    reevaluate_carried_forward_instrument,
)
from app.radar_fetchers import (  # noqa: F401
    _fetch_single_fred,
    fetch_fred_macro,
    fetch_defillama_stablecoins,
    _cot_minmax_index,
    _cot_empirical_percentile,
    _sort_cftc_rows_desc,
    fetch_cftc_cot_disaggregated,
    fetch_us_treasury_yield_curve,
    fetch_nyfed_rates_and_rrp,
    fetch_ofr_fsi,
    fetch_cftc_tff_financial,
    fetch_ohlcv_http_single,
    fetch_ohlcv_yfinance,
)
from app.bond_math import (  # noqa: F401
    _shift_months,
    calculate_sbn_bond_math,
)
from app.quant_scoring import (  # noqa: F401
    compute_atr,
    compute_relative_strength,
    RR_SCORE_KNOTS,
    rr_to_score,
    _vol_to_risk_score,
    _adtv_to_liquidity_risk,
    _build_fx_carry_simulation,
    analyze_instrument,
)
from app.radar_builders import (  # noqa: F401
    build_default_flow_reconciliation,
    build_matrix_4d,
    build_indonesia_deep_dive,
    build_alert_triggers,
    build_data_health_audit,
    evaluate_monitoring_checklist,
)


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
