"""Penyusun modul snapshot: rekonsiliasi arus, matriks 4D, Indonesia, alert, audit data, checklist."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

from app.foreign_flow import BASELINE_1D_IDR_B, BASELINE_YTD_IDR_T, resolve_foreign_flow
from app.radar_freshness import (
    MACRO_SLA_DAYS,
)
from app.radar_universe import (
    IDX_HSC_BLACKLIST,
)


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
    id_f1d = id_kpis.get("net_foreign_1d_idr_b", BASELINE_1D_IDR_B)
    id_fytd = id_kpis.get("net_foreign_ytd_idr_t", BASELINE_YTD_IDR_T)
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


def _ihsg_previous_close(jkse_df: pd.DataFrame, closes: pd.Series, idx_dates: Iterable[str] = ()) -> Tuple[Optional[float], Optional[str]]:
    """
    NEW-10: penutupan sebelumnya + tanggalnya. Yahoo kadang tidak punya bar harian kemarin, sehingga bar kedua dari akhir
    ternyata penutupan 2 hari lalu dan arah perubahan 1 hari bisa terbalik. Field "previousClose" Yahoo ikut basi pada
    kasus ini, jadi hari yang hilang diisi dari candle 1 jam, dan hanya bila candle itu cocok dengan kedua bar yang ada.
    """
    bar_date, last_date = (d.strftime("%Y-%m-%d") for d in closes.index[-2:])
    bar_close, last_close = float(closes.iloc[-2]), float(closes.iloc[-1])
    if len(pd.bdate_range(bar_date, last_date)) <= 2:
        return bar_close, bar_date
    intraday = jkse_df.attrs.get("intraday_closes")
    if not intraday:
        return None, None  # libur bursa atau bar hilang tidak bisa dibedakan: lebih baik kosong daripada salah
    missing = {d for d in {*intraday, *(jkse_df.attrs.get("null_dates") or ()), *idx_dates} if bar_date < d < last_date}
    if not missing:
        return bar_close, bar_date

    def matches(day: str, close: float) -> bool:
        return day in intraday and abs(intraday[day] / close - 1.0) <= 5e-5

    day = max(missing)
    if day in intraday and matches(bar_date, bar_close) and matches(last_date, last_close):
        return intraday[day], day
    return None, None


def build_indonesia_deep_dive(
    instruments: List[Dict[str, Any]],
    db_overrides: Dict[str, Dict[str, Any]],
    usdidr_rate: float = 18448.0,
    jkse_df: Optional[pd.DataFrame] = None,
    indonesia_macro_override: Optional[Dict[str, Any]] = None,
    idx_trading_dates: Iterable[str] = (),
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
    ihsg_1d_pct: Optional[float] = 2.57
    ihsg_prev_obs_date: Optional[str] = None
    ihsg_ytd_pct = -39.97
    ihsg_obs_date = "2026-12-18"
    if jkse_df is not None and len(jkse_df) >= 2:
        try:
            closes = jkse_df["Close"].dropna()
            if len(closes) >= 2:
                ihsg_close = round(float(closes.iloc[-1]), 2)
                prev_close, ihsg_prev_obs_date = _ihsg_previous_close(jkse_df, closes, idx_trading_dates)
                ihsg_1d_pct = round(((ihsg_close / prev_close) - 1.0) * 100.0, 2) if prev_close else None
                ihsg_obs_date = closes.index[-1].strftime("%Y-%m-%d")
                latest_yr = closes.index[-1].year
                prev_yr_closes = closes[closes.index.year < latest_yr]
                ytd_base: Optional[float] = None
                if len(prev_yr_closes) >= 1:
                    ytd_base = float(prev_yr_closes.iloc[-1])
                else:
                    ytd_slice = closes[closes.index.year == latest_yr]
                    if len(ytd_slice) >= 2:
                        ytd_base = float(ytd_slice.iloc[0])
                if ytd_base is not None and ytd_base > 0:
                    ihsg_ytd_pct = round(((ihsg_close / ytd_base) - 1.0) * 100.0, 2)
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
            "ihsg_prev_obs_date": ihsg_prev_obs_date,
            "ihsg_ytd_pct": ihsg_ytd_pct,
            "ihsg_obs_date": ihsg_obs_date,
            **resolve_foreign_flow(ov_id),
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
        items.append({"id": "m3", "cadence": "daily", "status": st3, "auto_checked": True, "summary": f"Asing BEI (seluruh pasar) {f1d_str}{fytd_str} | Radar 20D: {idx_pos} positif, {idx_neg} negatif."})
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
