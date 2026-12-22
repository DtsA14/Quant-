from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Dict

from apscheduler.schedulers.background import BackgroundScheduler

from app.cache import cache
from app.config import settings
from app.database import get_all_flow_overrides, list_fund_flow_entries, save_snapshot
from app.firestore_state import get_custom_universe, get_indonesia_macro_override
from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    build_alert_triggers,
    build_data_health_audit,
    build_default_flow_reconciliation,
    build_indonesia_deep_dive,
    build_matrix_4d,
    calculate_sbn_bond_math,
    evaluate_monitoring_checklist,
    fetch_cftc_cot_disaggregated,
    fetch_cftc_tff_financial,
    fetch_defillama_stablecoins,
    fetch_fred_macro,
    fetch_nyfed_rates_and_rrp,
    fetch_ofr_fsi,
    fetch_ohlcv_yfinance,
    fetch_us_treasury_yield_curve,
    make_provenance_metric,
    run_demo_mode,
)

logger = logging.getLogger("radar.scheduler")
scheduler = BackgroundScheduler(timezone="Asia/Jakarta")


def build_radar_snapshot(base_currency: str = "IDR") -> Dict[str, Any]:
    """Menjalankan Quant Engine (Demo atau Live) + menyuntikkan flow overrides, fund flows & custom BEI universe."""
    base_ccy = base_currency.upper()
    db_overrides = get_all_flow_overrides()
    custom_fund_flows = list_fund_flow_entries()

    if settings.demo_mode:
        # Kirim db_overrides ke run_demo_mode agar opportunity_score, confidence, & verdict dihitung ulang penuh!
        return run_demo_mode(
            base_currency=base_ccy,
            db_overrides=db_overrides,
            custom_fund_flows=custom_fund_flows if custom_fund_flows else None,
        )

    # LIVE MODE (eksekusi paralel seluruh endpoint publik resmi gratis: US Treasury, NY Fed, OFR FSI, CFTC, DefiLlama, Yahoo)
    from concurrent.futures import ThreadPoolExecutor

    custom_universe = get_custom_universe()
    core_tickers = {m["ticker"] for m in INSTRUMENT_UNIVERSE}
    active_universe = list(INSTRUMENT_UNIVERSE) + [
        {**c, "is_custom": True} for c in custom_universe if c.get("ticker") and c["ticker"] not in core_tickers
    ]

    all_tickers = sorted(
        {m["ticker"] for m in active_universe if not m.get("is_parameter_benchmark")}
        | {m["benchmark"] for m in active_universe if m.get("benchmark")}
        | {"IDR=X", "DX-Y.NYB", "^TNX", "^IRX", "^FVX", "^JKSE"}
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_treasury = pool.submit(fetch_us_treasury_yield_curve)
        f_nyfed = pool.submit(fetch_nyfed_rates_and_rrp)
        f_ofr = pool.submit(fetch_ofr_fsi)
        f_sc = pool.submit(fetch_defillama_stablecoins)
        f_cot = pool.submit(fetch_cftc_cot_disaggregated)
        f_tff = pool.submit(fetch_cftc_tff_financial)
        f_ohlcv = pool.submit(fetch_ohlcv_yfinance, all_tickers, "1y")
        f_fred = pool.submit(fetch_fred_macro, settings.fred_api_key) if settings.fred_api_key else None

        treasury = f_treasury.result()
        nyfed = f_nyfed.result()
        ofr = f_ofr.result()
        stablecoins = f_sc.result()
        cot = f_cot.result()
        tff = f_tff.result()
        ohlcv = f_ohlcv.result()
        fred = f_fred.result() if f_fred else {}

    usdidr_rate = float(ohlcv["IDR=X"]["Close"].iloc[-1]) if "IDR=X" in ohlcv else 18448.0
    dxy_val = float(ohlcv["DX-Y.NYB"]["Close"].iloc[-1]) if "DX-Y.NYB" in ohlcv else None

    analyzed = [
        analyze_instrument(
            meta=m,
            df=ohlcv.get(m["ticker"]),
            bench_df=ohlcv.get(m.get("benchmark")),
            cot_data=cot,
            flow_override=db_overrides.get(m["ticker"]),
            base_currency=base_ccy,
            usdidr_rate=usdidr_rate,
        )
        for m in active_universe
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
        accrued_interest_pct=2.87,
        foreign_holding_idr_t=943.16,
        foreign_mom_change_idr_t=27.06,
    )

    macro_plumbing: Dict[str, Any] = {}
    # Prioritas 1: Official free public APIs (US Treasury, NY Fed, OFR FSI)
    for src in (fred, treasury, nyfed, ofr):
        for k, v in src.items():
            if isinstance(v, dict) and v.get("value") is not None:
                macro_plumbing[k] = v
    macro_plumbing["stablecoin_mcap"] = stablecoins
    today_str = date.today().strftime("%Y-%m-%d")

    # Fallback LIVE Treasury Yield dari Yahoo (^TNX = 10Y, ^IRX = 3M T-Bill) jika US Treasury CSV tidak merespons
    if "ust_10y" not in macro_plumbing and "^TNX" in ohlcv:
        tnx_df = ohlcv["^TNX"]
        tnx_val = float(tnx_df["Close"].iloc[-1])
        tnx_prev = float(tnx_df["Close"].iloc[-6]) if len(tnx_df) > 5 else None
        macro_plumbing["ust_10y"] = make_provenance_metric(
            "ust_10y", "PRICE_ACTION", "YAHOO_TREASURY", tnx_val, "PERCENT",
            tnx_df.index[-1].strftime("%Y-%m-%d"), "https://finance.yahoo.com/quote/%5ETNX",
            weekly_flow=(tnx_val - tnx_prev) if tnx_prev is not None else None,
        )
    if "ust_3m" not in macro_plumbing and "^IRX" in ohlcv:
        irx_df = ohlcv["^IRX"]
        irx_val = float(irx_df["Close"].iloc[-1])
        macro_plumbing["ust_3m"] = make_provenance_metric(
            "ust_3m", "PRICE_ACTION", "YAHOO_TREASURY", irx_val, "PERCENT",
            irx_df.index[-1].strftime("%Y-%m-%d"), "https://finance.yahoo.com/quote/%5EIRX",
        )
    if "curve_10y_2y" not in macro_plumbing and "ust_10y" in macro_plumbing and "ust_3m" in macro_plumbing:
        c_val = round(macro_plumbing["ust_10y"]["value"] - macro_plumbing["ust_3m"]["value"], 2)
        macro_plumbing["curve_10y_2y"] = make_provenance_metric(
            "curve_10y_3m", "PRICE_ACTION", "YAHOO_DERIVED", c_val, "PERCENT",
            macro_plumbing["ust_10y"]["observation_date"], "https://finance.yahoo.com/quote/%5ETNX",
        )

    if "sofr" in macro_plumbing and "iorb" in macro_plumbing:
        spread_bps = round((macro_plumbing["sofr"]["value"] - macro_plumbing["iorb"]["value"]) * 100.0, 1)
        macro_plumbing["sofr_iorb_spread_bps"] = make_provenance_metric(
            "sofr_iorb_spread_bps", "PRICE_ACTION", "FRED_DERIVED", spread_bps, "BPS", today_str, "https://fred.stlouisfed.org/series/SOFR"
        )
    if dxy_val is not None:
        macro_plumbing["dxy"] = make_provenance_metric("dxy", "PRICE_ACTION", "YAHOO", dxy_val, "INDEX", ohlcv["DX-Y.NYB"].index[-1].strftime("%Y-%m-%d"), "https://finance.yahoo.com/quote/DX-Y.NYB")
    macro_plumbing["usdidr"] = make_provenance_metric(
        "usdidr", "PRICE_ACTION", "YAHOO", usdidr_rate, "IDR",
        ohlcv["IDR=X"].index[-1].strftime("%Y-%m-%d") if "IDR=X" in ohlcv else today_str,
        "https://finance.yahoo.com/quote/IDR=X",
    )

    flow_reconciliation = custom_fund_flows if custom_fund_flows else build_default_flow_reconciliation()
    id_macro_override = get_indonesia_macro_override()
    indonesia_deep_dive = build_indonesia_deep_dive(
        analyzed,
        db_overrides,
        usdidr_rate=usdidr_rate,
        jkse_df=ohlcv.get("^JKSE"),
        indonesia_macro_override=id_macro_override,
    )
    matrix_4d = build_matrix_4d(
        macro_plumbing,
        cot,
        analyzed,
        [sbn_fr0103],
        flow_reconciliation=flow_reconciliation,
        indonesia_deep_dive=indonesia_deep_dive,
    )
    alert_triggers = build_alert_triggers(analyzed)
    data_health = build_data_health_audit(
        macro_plumbing, cot, tff, indonesia_deep_dive, analyzed, ohlcv=ohlcv
    )
    checklist_auto = evaluate_monitoring_checklist(
        macro_plumbing, cot, flow_reconciliation, indonesia_deep_dive, [sbn_fr0103], analyzed
    )

    return {
        "meta": {
            "engine_version": settings.app_version,
            "mode": "LIVE",
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "base_currency": base_ccy,
            "db_overrides_applied": len(db_overrides),
            "disclaimer": "Alat riset kuantitatif deterministik (PRD v1.1+), bukan nasihat investasi personal.",
        },
        "macro_plumbing": macro_plumbing,
        "cftc_cot": cot,
        "cftc_tff": tff,
        "flow_reconciliation": flow_reconciliation,
        "matrix_4d": matrix_4d,
        "indonesia_deep_dive": indonesia_deep_dive,
        "alert_triggers": alert_triggers,
        "data_health": data_health,
        "checklist_auto": checklist_auto,
        "fixed_income_sbn": [sbn_fr0103],
        "instruments": analyzed,
    }


def refresh_and_cache(base_currency: str = "IDR") -> Dict[str, Any]:
    snap = build_radar_snapshot(base_currency=base_currency)
    cache_key = f"radar:snapshot:{base_currency.upper()}"
    cache.set_json(cache_key, snap)
    save_snapshot(snap, base_currency=base_currency.upper())
    logger.info("Snapshot %s diperbarui & disimpan ke cache + DB.", base_currency.upper())
    return snap


def start_scheduler() -> None:
    if not scheduler.running:
        scheduler.add_job(
            refresh_and_cache,
            trigger="interval",
            minutes=settings.refresh_interval_minutes,
            kwargs={"base_currency": settings.default_base_currency},
            id="periodic_radar_refresh",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("APScheduler berjalan (interval %d menit).", settings.refresh_interval_minutes)


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
