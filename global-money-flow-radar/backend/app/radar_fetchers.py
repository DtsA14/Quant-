"""Pengambil data live: FRED, DefiLlama, CFTC, US Treasury, NY Fed, OFR, dan OHLCV."""

from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

try:
    import requests
except ImportError:
    requests = None

try:
    import yfinance as yf
except Exception:
    yf = None

from app.radar_freshness import (
    CFTC_MAX_AGE_DAYS,
    make_provenance_metric,
    utc_today,
)
from app.radar_universe import (
    FRED_SERIES,
)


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


def has_weekday_gap(prev: Any, last: Any) -> bool:
    """True bila ada hari kerja di antara dua bar: bisa libur bursa, bisa juga bar yang hilang."""
    return len(pd.bdate_range(prev, last)) > 2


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
        null_dates = [d.strftime("%Y-%m-%d") for d in df.index[df["Close"].isna()]]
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

        df.attrs["null_dates"] = null_dates
        return df if len(df) >= 30 else None
    except Exception:
        return None


def fetch_intraday_daily_closes(ticker: str) -> Optional[Dict[str, float]]:
    """Harga terakhir per tanggal bursa dari candle 1 jam (5 hari terakhir), untuk mengisi bar harian yang hilang."""
    if requests is None:
        return None
    try:
        r = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
            params={"range": "5d", "interval": "60m", "includePrePost": "false"},
            headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"},
            timeout=8,
        )
        res = r.json()["chart"]["result"][0]
        gmtoff = int((res.get("meta") or {}).get("gmtoffset") or 0)
        closes = res["indicators"]["quote"][0]["close"]
        out: Dict[str, float] = {}
        for ts, close in sorted(zip(res["timestamp"], closes), key=lambda x: x[0]):
            if close is not None and float(close) > 0:
                out[datetime.fromtimestamp(int(ts) + gmtoff, timezone.utc).strftime("%Y-%m-%d")] = float(close)
        return out or None
    except Exception:
        return None


def fetch_ohlcv_yfinance(tickers: List[str], period: str = "1y") -> Dict[str, pd.DataFrame]:
    """Menarik data OHLCV harian 1 tahun secara paralel (HTTP ringan utama agar aman di Cloud Run, fallback yfinance)."""
    from concurrent.futures import ThreadPoolExecutor

    def _one(tk: str) -> Tuple[str, Optional[pd.DataFrame]]:
        eff_period = "2y" if (tk == "^JKSE" and period == "1y") else period
        df = fetch_ohlcv_http_single(tk, period=eff_period)
        if df is not None:
            if tk == "^JKSE" and has_weekday_gap(df.index[-2], df.index[-1]):
                df.attrs["intraday_closes"] = fetch_intraday_daily_closes(tk)
            return tk, df
        if yf is None:
            return tk, None
        try:
            df_yf = yf.download(tk, period=eff_period, interval="1d", progress=False, auto_adjust=True)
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
