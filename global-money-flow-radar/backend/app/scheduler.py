from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Dict

from apscheduler.schedulers.background import BackgroundScheduler

from app.cache import cache
from app.config import settings
from app.database import get_all_flow_overrides, list_fund_flow_entries, save_snapshot
from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    build_alert_triggers,
    build_default_flow_reconciliation,
    build_indonesia_deep_dive,
    build_matrix_4d,
    calculate_sbn_bond_math,
    fetch_cftc_cot_disaggregated,
    fetch_defillama_stablecoins,
    fetch_fred_macro,
    fetch_ohlcv_yfinance,
    make_provenance_metric,
    run_demo_mode,
)

logger = logging.getLogger("radar.scheduler")
scheduler = BackgroundScheduler(timezone="Asia/Jakarta")


def build_radar_snapshot(base_currency: str = "IDR") -> Dict[str, Any]:
    """Menjalankan Quant Engine (Demo atau Live) + menyuntikkan flow overrides & fund flows dari database."""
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

    # LIVE MODE
    macro = fetch_fred_macro(settings.fred_api_key or None)
    stablecoins = fetch_defillama_stablecoins()
    cot = fetch_cftc_cot_disaggregated()

    all_tickers = sorted(
        {m["ticker"] for m in INSTRUMENT_UNIVERSE if not m.get("is_parameter_benchmark")}
        | {m["benchmark"] for m in INSTRUMENT_UNIVERSE if m.get("benchmark")}
        | {"IDR=X", "DX-Y.NYB"}
    )
    ohlcv = fetch_ohlcv_yfinance(all_tickers, period="1y")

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
        accrued_interest_pct=2.87,
        foreign_holding_idr_t=943.16,
        foreign_mom_change_idr_t=27.06,
    )

    macro_plumbing: Dict[str, Any] = {**macro, "stablecoin_mcap": stablecoins}
    today_str = date.today().strftime("%Y-%m-%d")
    if "sofr" in macro and "iorb" in macro and isinstance(macro["sofr"], dict) and isinstance(macro["iorb"], dict):
        if macro["sofr"].get("value") is not None and macro["iorb"].get("value") is not None:
            spread_bps = round((macro["sofr"]["value"] - macro["iorb"]["value"]) * 100.0, 1)
            macro_plumbing["sofr_iorb_spread_bps"] = make_provenance_metric(
                "sofr_iorb_spread_bps", "PRICE_ACTION", "FRED_DERIVED", spread_bps, "BPS", today_str, "https://fred.stlouisfed.org/series/SOFR"
            )
    if dxy_val is not None:
        macro_plumbing["dxy"] = make_provenance_metric("dxy", "PRICE_ACTION", "YAHOO", dxy_val, "INDEX", today_str, "https://finance.yahoo.com/quote/DX-Y.NYB")
    macro_plumbing["usdidr"] = make_provenance_metric("usdidr", "PRICE_ACTION", "YAHOO", usdidr_rate, "IDR", today_str, "https://finance.yahoo.com/quote/IDR=X")

    flow_reconciliation = custom_fund_flows if custom_fund_flows else build_default_flow_reconciliation()
    matrix_4d = build_matrix_4d(macro_plumbing, cot, analyzed, [sbn_fr0103])
    indonesia_deep_dive = build_indonesia_deep_dive(analyzed, db_overrides, usdidr_rate=usdidr_rate)
    alert_triggers = build_alert_triggers(analyzed)

    return {
        "meta": {
            "engine_version": settings.app_version,
            "mode": "LIVE",
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "base_currency": base_ccy,
            "db_overrides_applied": len(db_overrides),
            "disclaimer": "Alat riset kuantitatif deterministik (PRD v1.1), bukan nasihat investasi personal.",
        },
        "macro_plumbing": macro_plumbing,
        "cftc_cot": cot,
        "flow_reconciliation": flow_reconciliation,
        "matrix_4d": matrix_4d,
        "indonesia_deep_dive": indonesia_deep_dive,
        "alert_triggers": alert_triggers,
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
