"""
Basis pasar arus asing BEI: angka 1 hari dan YTD wajib sama-sama SELURUH PASAR (reguler + nego + tunai).

Media memakai dua basis yang selisihnya bisa puluhan triliun (YTD per 11 Des 2026: seluruh pasar -Rp104,6T,
reguler saja -Rp133,1T), jadi basis dibaca dari kutipan sumber, tidak diserahkan ke label dari LLM.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, Optional, Set, Tuple

import numpy as np

from app.evidence_claims import extract_money_amounts

ALL_MARKET = "ALL"
REGULAR_MARKET = "REGULAR"
UNKNOWN_MARKET = "UNKNOWN"

# Acuan seluruh pasar per 18 Des 2026 (BEI); dipakai bila belum ada data tersimpan yang basisnya terbukti
BASELINE_1D_IDR_B = -315.22
BASELINE_YTD_IDR_T = -105.97
BASELINE_DATE = "2026-12-18"

# YTD tanpa keterangan pasar hanya diterima bila perubahannya wajar terhadap angka terverifikasi sebelumnya
YTD_DRIFT_PER_DAY_T = 1.5
YTD_DRIFT_MIN_T = 2.0

_MARKERS = {
    ALL_MARKET: re.compile(r"\b(?:(?:seluruh|semua|keseluruhan)\s+pasar|all[\s-]?markets?|(?:overall|entire|whole)\s+market)\b", re.IGNORECASE),
    REGULAR_MARKET: re.compile(r"\b(?:reguler|regular)\b", re.IGNORECASE),
    "NEGO": re.compile(r"\b(?:nego|negosiasi|negotiated|tunai)\b", re.IGNORECASE),
}
# Koma/titik di antara angka (Rp140,11) bukan batas klausa
_CLAUSE_BREAK = re.compile(
    r"[,.](?!\d)|[;:…]|\b(?:dan|serta|sedangkan|sementara|namun|tetapi|and|while|but)\b", re.IGNORECASE
)


def _markers(text: str) -> Set[str]:
    return {name for name, rx in _MARKERS.items() if rx.search(text)}


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 0.005 * max(abs(a), abs(b))


def market_basis(quote: str, value_idr: float) -> str:
    """Basis pasar untuk nominal `value_idr` (Rupiah penuh) menurut `quote`: ALL, REGULAR, atau UNKNOWN."""
    text = quote or ""
    target = abs(value_idr)
    labelled = []
    for amt in extract_money_amounts(text):
        if amt.currency not in ("IDR", "UNKNOWN"):
            continue
        breaks = list(_CLAUSE_BREAK.finditer(text))
        lo = max((b.end() for b in breaks if b.end() <= amt.start), default=0)
        hi = min((b.start() for b in breaks if b.start() >= amt.end), default=len(text))
        labelled.append((amt.value, _markers(text[lo:hi])))

    found = [marks for value, marks in labelled if _same(value, target)]
    if not found:
        return UNKNOWN_MARKET
    named = {next(iter(m)) if len(m) == 1 else "MIXED" for m in found if m}
    if named:
        return named.pop() if len(named) == 1 and named <= {ALL_MARKET, REGULAR_MARKET} else UNKNOWN_MARKET
    # Tanpa keterangan di klausanya: terbukti seluruh pasar bila sama dengan jumlah reguler + nego/tunai
    regular = [v for v, m in labelled if m == {REGULAR_MARKET}]
    nego = [v for v, m in labelled if m == {"NEGO"}]
    if regular and nego and _same(regular[0] + sum(nego), target):
        return ALL_MARKET
    return ALL_MARKET if _markers(text) == {ALL_MARKET} else UNKNOWN_MARKET


def _parse_date(raw: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(raw or "")[:10])
    except ValueError:
        return None


def _to_float(raw: Any) -> Optional[float]:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if np.isfinite(val) else None


def ytd_is_plausible(value_t: float, as_of: Any, prev_t: float, prev_as_of: Any) -> bool:
    """Apakah YTD (triliun Rp) wajar sebagai kelanjutan angka seluruh pasar sebelumnya?"""
    cur, prev = _parse_date(as_of), _parse_date(prev_as_of)
    if cur is None or prev is None:
        return False
    if cur.year > prev.year:  # YTD mulai dari nol lagi tiap awal tahun
        prev_t, prev = 0.0, date(cur.year, 1, 1)
    days = abs(int(np.busday_count(prev, cur)))
    return abs(value_t - prev_t) <= max(YTD_DRIFT_MIN_T, YTD_DRIFT_PER_DAY_T * days)


def ytd_basis_ok(value_t: float, quote: str, as_of: Any, prev: Tuple[float, str]) -> bool:
    basis = market_basis(quote, value_t * 1e12)
    if basis == UNKNOWN_MARKET:
        return ytd_is_plausible(value_t, as_of, *prev)
    return basis == ALL_MARKET


def resolve_foreign_flow(stored: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Pilih angka 1D & YTD seluruh pasar beserta tanggalnya dari data tersimpan.
    Data lama tanpa tag basis diperiksa ulang; yang tidak terbukti seluruh pasar diganti angka acuan.
    """
    st = stored if isinstance(stored, dict) else {}
    out: Dict[str, Any] = {
        "net_foreign_1d_idr_b": BASELINE_1D_IDR_B,
        "net_foreign_obs_date": BASELINE_DATE,
        "net_foreign_ytd_idr_t": BASELINE_YTD_IDR_T,
        "net_foreign_ytd_obs_date": BASELINE_DATE,
        "net_foreign_market": ALL_MARKET,
    }
    quote = str(st.get("evidence_quote") or "")

    d1 = _to_float(st.get("net_foreign_1d_idr_b"))
    if d1 is not None and (
        st.get("net_foreign_1d_market") == ALL_MARKET
        or (not st.get("net_foreign_1d_market") and market_basis(quote, d1 * 1e9) == ALL_MARKET)
    ):
        out["net_foreign_1d_idr_b"] = round(d1, 2)
        out["net_foreign_obs_date"] = str(st.get("net_foreign_1d_as_of") or st.get("as_of_date") or "")[:10]

    ytd = _to_float(st.get("net_foreign_ytd_idr_t"))
    ytd_date = str(st.get("net_foreign_ytd_as_of") or st.get("as_of_date") or "")[:10]
    if ytd is not None and (
        st.get("net_foreign_ytd_market") == ALL_MARKET
        or (
            not st.get("net_foreign_ytd_market")
            and ytd_basis_ok(ytd, quote, ytd_date, (BASELINE_YTD_IDR_T, BASELINE_DATE))
        )
    ):
        out["net_foreign_ytd_idr_t"] = round(ytd, 2)
        out["net_foreign_ytd_obs_date"] = ytd_date
    return out
