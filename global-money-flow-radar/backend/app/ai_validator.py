from __future__ import annotations

import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import urlparse

from app.ai_assistant import (
    UNIVERSE_TICKERS,
    _call_llm_provider,
    _deepseek_tools_search,
    _extract_json_block,
    fetch_public_news_feed,
    run_ai_executive_brief,
    run_ai_extract,
    select_numeric_rss_for_extractor,
    select_rss_context_for_brief,
)
from app.evidence_claims import (
    CLAIM_DIMENSIONS,
    MATCH,
    MISMATCH,
    UNVERIFIED,
    assess_corroboration,
    check_fund_amount,
    check_fund_direction,
    check_override_direction,
    has_flow_context,
    is_category_figure,
    is_duplicate_fund_flow,
    quoted_amount_confirmed,
    same_period,
    is_syndicated_copy,
    matching_idr_amounts,
    source_origin,
)
from app.foreign_flow import ALL_MARKET, REGULAR_MARKET, market_basis, resolve_foreign_flow, ytd_basis_ok
from app.radar_engine import IDX_HSC_BLACKLIST
from app.source_verify import QUOTE_NOT_FOUND, find_citation, is_homepage, verify_sources

HSC_BLACKLIST_SET = {x["ticker"].upper() for x in IDX_HSC_BLACKLIST}
VALID_UNIVERSE_SET = set(UNIVERSE_TICKERS)

# Sumber Primer Resmi (Tier 1: Bank Sentral, Kementerian, Regulator, Bursa, Indeks & Asosiasi Resmi)
TIER_1_DOMAINS = (
    # Global & US Official
    "federalreserve.gov",
    "home.treasury.gov",
    "treasury.gov",
    "newyorkfed.org",
    "financialresearch.gov",
    "cftc.gov",
    "sec.gov",
    "bls.gov",
    "bea.gov",
    "fred.stlouisfed.org",
    "ici.org",
    "bis.org",
    "imf.org",
    "worldbank.org",
    "ecb.europa.eu",
    "boj.or.jp",
    "bankofengland.co.uk",
    "gold.org",
    "msci.com",
    "ftserussell.com",
    "lseg.com",
    "spglobal.com",
    "cmegroup.com",
    "lme.com",
    "defillama.com",
    "epfr.com",
    # Indonesia Official
    "bi.go.id",
    "djppr.kemenkeu.go.id",
    "kemenkeu.go.id",
    "idx.co.id",
    "ksei.co.id",
    "ojk.go.id",
    "bps.go.id",
    "ibpa.co.id",
    "phei.co.id",
)

# Media Finansial Kredibel, Wire Services, Portal Data Pasar & Media Bisnis Indonesia (Tier 2)
TIER_2_DOMAINS = (
    # Global Wire Services & Financial Press
    "reuters.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "economist.com",
    "barrons.com",
    "cnbc.com",
    "marketwatch.com",
    "forbes.com",
    "fortune.com",
    "businessinsider.com",
    "apnews.com",
    "nikkei.com",
    "asia.nikkei.com",
    "scmp.com",
    "caixinglobal.com",
    "caixin.com",
    "channelnewsasia.com",
    "straitstimes.com",
    # Global Research, ETF, Commodities & Crypto Flow Portals
    "finance.yahoo.com",
    "yahoo.com",
    "morningstar.com",
    "tradingview.com",
    "investing.com",
    "nasdaq.com",
    "nyse.com",
    "euronext.com",
    "londonstockexchange.com",
    "sgx.com",
    "hkex.com.hk",
    "jpx.co.jp",
    "deutsche-boerse.com",
    "asx.com.au",
    "tmx.com",
    "msn.com",
    "seekingalpha.com",
    "etf.com",
    "etftrends.com",
    "kitco.com",
    "mining.com",
    "oilprice.com",
    "fitchratings.com",
    "moodys.com",
    "coindesk.com",
    "theblock.co",
    "cointelegraph.com",
    "farside.co.uk",
    "sosovalue.com",
    "glassnode.com",
    "coinshares.com",
    # Indonesia Capital Market & Business Media
    "kontan.co.id",
    "bisnis.com",
    "cnbcindonesia.com",
    "investor.id",
    "bloombergtechnoz.com",
    "katadata.co.id",
    "idnfinancials.com",
    "bareksa.com",
    "pluang.com",
    "stockbit.com",
    "idxchannel.com",
    "emitennews.com",
    "infobanknews.com",
    "tempo.co",
    "kompas.com",
    "detik.com",
    "liputan6.com",
    "cnnindonesia.com",
    "antaranews.com",
    "thejakartapost.com",
)

TIER_2_PUBLISHER_KEYWORDS = (
    "reuters",
    "bloomberg",
    "wall street journal",
    "financial times",
    "cnbc",
    "kontan",
    "bisnis",
    "investor.id",
    "yahoo finance",
    "morningstar",
    "tradingview",
    "nasdaq",
    "euronext",
    "london stock exchange",
    "nyse",
    "sgx",
    "hkex",
    "kitco",
    "investing.com",
    "marketwatch",
    "barron",
    "coindesk",
    "the block",
    "coinshares",
    "farside",
    "katadata",
    "idnfinancials",
    "pluang",
    "idx channel",
    "emitennews",
    "bank indonesia",
    "federal reserve",
    "ici",
    "bofa",
    "bank of america",
    "lipper",
    "lseg",
    "epfr",
)

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def classify_source_tier(url: Optional[str], title_or_source: str = "", authority: int = -1) -> str:
    """Mengklasifikasikan kredibilitas sumber menjadi TIER_1, TIER_2, atau TIER_3."""
    host = ""
    if url:
        try:
            host = (urlparse(url).hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
        except Exception:
            host = ""

    if host and any(host == d or host.endswith(f".{d}") for d in TIER_1_DOMAINS):
        return "TIER_1"
    if host and any(host == d or host.endswith(f".{d}") for d in TIER_2_DOMAINS):
        return "TIER_2"

    # Google News RSS memakai URL redirect news.google.com — cek nama publisher di title/source
    low = (title_or_source or "").lower()
    if host == "news.google.com" or not host:
        if any(pub in low for pub in TIER_2_PUBLISHER_KEYWORDS):
            return "TIER_2"

    # DeepSeek Search authority >= 3 menandakan sumber berotoritas tinggi (mis. sindikasi Reuters/EPFR)
    if authority >= 3:
        return "TIER_2"
    return "TIER_3"


def _parse_pub_age(published_str: str) -> Tuple[Optional[int], str]:
    """
    AI-01: Memisahkan PUBLISHED_AT, FETCHED_AT, dan UNKNOWN_DATE.
    - 'fetched' atau kosong -> (None, 'FETCHED_AT') — TIDAK pernah dianggap 0 hari fresh.
    - Tanggal valid (RFC2822 / ISO YYYY-MM-DD) -> (age_days_utc, 'PUBLISHED_AT').
    - Format rusak / tidak bisa diparse -> (None, 'UNKNOWN_DATE').
    """
    raw = (published_str or "").strip()
    if not raw or raw.lower() == "fetched":
        return None, "FETCHED_AT"
    now_utc = datetime.now(timezone.utc)
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, (now_utc - dt).days), "PUBLISHED_AT"
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(raw[:10]).replace(tzinfo=timezone.utc)
        return max(0, (now_utc - dt).days), "PUBLISHED_AT"
    except Exception:
        return None, "UNKNOWN_DATE"


def _parse_age_days(published_str: str) -> Optional[int]:
    """Wrapper kompatibilitas: mengembalikan umur hari (UTC) hanya jika PUBLISHED_AT valid, selain itu None."""
    age_days, _ = _parse_pub_age(published_str)
    return age_days


def _evidence_has_number(quote: str) -> bool:
    return bool(_NUM_RE.search(quote or ""))


_DATE_REASON_PREFIX = "Tanggal publikasi"
_HARD_REASON_MARKERS = ("Inkonsistensi", "tidak memuat angka", "stock_usd_t kosong")


def _too_many_doubts(reasons: List[str]) -> bool:
    """
    NEW-03: dua keraguan berarti REJECT, tetapi tanggal yang tidak terbaca tidak ikut dihitung: itu keterbatasan
    pembacaan halaman, bukan bukti datanya salah. Tanggal kosong + pelanggaran nyata tetap REJECT.
    """
    others = [r for r in reasons if not r.startswith(_DATE_REASON_PREFIX)]
    undated = len(others) < len(reasons)
    return len(others) >= 2 or (undated and any(m in r for r in others for m in _HARD_REASON_MARKERS))


def _source_page_reasons(src_url: Optional[str], check: Dict[str, Any]) -> List[str]:
    if is_homepage(src_url):
        return ["Sumber hanya halaman depan situs, bukan artikel — angkanya tidak bisa dicek ulang."]
    if check.get("quote_status") == QUOTE_NOT_FOUND:
        return ["Kutipan tidak ditemukan di halaman sumbernya."]
    return []


def _single_source_reason(tier: str, corro: Dict[str, Any]) -> str:
    """Jelaskan mengapa sumber non-Tier-1 belum cukup terkonfirmasi (AI-03)."""
    msg = f"Sumber {tier} belum dikonfirmasi penerbit independen ({corro['unique_root_domains']} domain unik)"
    best = corro.get("best_corroboration")
    if best:
        gaps = [f"{d}={best['checks'][d]}" for d in CLAIM_DIMENSIONS if best["checks"][d] != MATCH]
        msg += f"; pembanding terdekat kurang: {', '.join(gaps)}"
    return msg + "."


def validate_flow_override_deterministic(
    item: Dict[str, Any],
    citations: List[Dict[str, str]],
    max_age_days: int = 5,
    extra_valid_tickers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Lapisan A: Deterministic Rule Guard untuk kandidat Flow Override ticker."""
    reasons: List[str] = []
    ticker = str(item.get("ticker", "")).upper().strip()
    status = str(item.get("flow_20d_status", "NEUTRAL")).upper().strip()
    score = float(item.get("flow_score", 50.0))
    quote = str(item.get("evidence_quote") or "").strip()
    src_url = item.get("source_url") or (citations[0]["url"] if citations else None)
    matched_cit = find_citation(src_url, citations)
    check = item.get("source_check") or {}
    src_title = str(matched_cit.get("title", ""))
    src_pub = str(matched_cit.get("published", ""))
    src_auth = int(matched_cit.get("authority", -1)) if matched_cit.get("authority") is not None else -1

    # 1. Universe & HSC Blacklist Guard
    if ticker in HSC_BLACKLIST_SET:
        return {
            "status": "REJECT",
            "source_tier": "BLOCKED",
            "reasons": [f"{ticker} masuk daftar 14 HSC Blacklist (FTSE/S&P DJI) — diblokir otomatis."],
        }
    active_valid_set = VALID_UNIVERSE_SET | {str(t).upper().strip() for t in (extra_valid_tickers or []) if t}
    if ticker not in active_valid_set:
        return {
            "status": "REJECT",
            "source_tier": "UNKNOWN",
            "reasons": [f"{ticker} tidak berada di universe utama maupun custom BEI aktif."],
        }

    if is_category_figure(ticker, quote):
        return {
            "status": "REJECT",
            "source_tier": classify_source_tier(src_url, src_title, authority=src_auth),
            "reasons": [f"Angka di kutipan adalah total satu kategori/indeks, bukan arus {ticker} sendiri."],
        }

    # 2. Source Trust Tier (termasuk DeepSeek Search authority >= 3)
    tier = classify_source_tier(src_url, f"{src_title} {item.get('note', '')}", authority=src_auth)
    if tier == "TIER_3":
        reasons.append("Sumber belum termasuk whitelist resmi/media finansial Tier-1/Tier-2.")

    # 3. Freshness Guard (AI-01: unknown/fetched publication date wajib masuk QUARANTINE, bukan dianggap fresh!)
    age_days, pub_status = _parse_pub_age(src_pub)
    if age_days is not None and age_days > max_age_days:
        return {
            "status": "REJECT",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            "reasons": [f"Artikel terlalu lama ({age_days} hari > batas {max_age_days} hari)."],
        }
    if pub_status != "PUBLISHED_AT":
        reasons.append(f"Tanggal publikasi sumber belum terverifikasi ({pub_status}) — perlu review freshness.")

    # 4. Sign & Score Consistency Guard (ketat untuk semua 3 status: POSITIVE >=60, NEUTRAL 40-60, NEGATIVE <=40)
    if status == "POSITIVE" and score < 60.0:
        reasons.append(f"Inkonsistensi: status POSITIVE tapi flow_score {score} (<60).")
    elif status == "NEGATIVE" and score > 40.0:
        reasons.append(f"Inkonsistensi: status NEGATIVE tapi flow_score {score} (>40).")
    elif status == "NEUTRAL" and (score < 40.0 or score > 60.0):
        reasons.append(f"Inkonsistensi: status NEUTRAL tapi flow_score {score} di luar rentang 40–60.")

    # 5. Evidence Quote Guard (wajib ada kutipan angka nyata)
    if not quote or not _evidence_has_number(quote):
        reasons.append("Kutipan bukti (evidence_quote) tidak memuat angka eksplisit.")
    elif not has_flow_context(quote) and not check.get("flow_context"):
        # AI-02: angka harga saham saja bukan bukti arus dana
        reasons.append("Kutipan bukti hanya memuat angka tanpa konteks arus dana/asing (mis. harga saham).")
    else:
        dir_check = check_override_direction(item, check.get("context_direction"))
        if dir_check == MISMATCH:
            reasons.append(f"Inkonsistensi arah: kutipan menyatakan outflow tapi status {status}.")
        elif dir_check == UNVERIFIED:
            reasons.append(f"Arah arus pada kutipan belum mendukung status {status} — perlu review.")
    reasons.extend(_source_page_reasons(src_url, check))

    # 6. AI-03: konfirmasi lintas penerbit pada 6 dimensi klaim (jumlah domain unik hanya syarat minimum)
    corro = assess_corroboration("flow_override", item, citations, matched_cit, _parse_age_days, max_gap_days=max_age_days)
    corroborating = corro["corroborating_sources"]

    if _too_many_doubts(reasons):
        return {
            "status": "REJECT",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            **corro,
            "reasons": reasons,
        }
    if reasons or (tier != "TIER_1" and corroborating < 2):
        if not reasons:
            reasons.append(_single_source_reason(tier, corro))
        return {
            "status": "QUARANTINE",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            **corro,
            "reasons": reasons,
        }
    return {
        "status": "PASS",
        "source_tier": tier,
        "published_date_status": pub_status,
        "published_age_days": age_days,
        **corro,
        "reasons": [f"Lolos rule guard ({tier}, {corroborating} sumber terkonfirmasi, angka & tanda konsisten)."],
    }


def _is_bei_equity_flow(item: Dict[str, Any]) -> bool:
    label = f"{item.get('provider') or ''} {item.get('asset_class') or ''}"
    asset = str(item.get("asset_class") or "")
    return bool(re.search(r"\b(?:indonesia\w*|bei|idx|ihsg)\b", label, re.IGNORECASE)) and not re.search(
        r"\b(?:bonds?|sbn|obligasi)\b", asset, re.IGNORECASE
    )


def validate_fund_flow_deterministic(
    item: Dict[str, Any],
    citations: List[Dict[str, Any]],
    max_age_days: int = 10,
) -> Dict[str, Any]:
    """Lapisan A: Deterministic Rule Guard untuk kandidat Global Fund Flow (EPFR/Lipper/ICI)."""
    reasons: List[str] = []
    net_b = float(item.get("net_flow_usd_b", 0.0))
    stock_t = item.get("stock_usd_t")
    quote = str(item.get("evidence_quote") or "").strip()
    src_url = item.get("source_url") or (citations[0]["url"] if citations else None)
    matched_cit = find_citation(src_url, citations)
    check = item.get("source_check") or {}
    src_title = str(matched_cit.get("title", ""))
    src_pub = str(matched_cit.get("published", ""))
    src_auth = int(matched_cit.get("authority", -1)) if matched_cit.get("authority") is not None else -1

    # 1. Magnitude & Dimension Sanity Guard
    dim = str(item.get("dimension", "FLOW")).upper().strip()
    if dim == "FLOW" and net_b == 0.0:
        return {
            "status": "REJECT",
            "source_tier": "INVALID",
            "reasons": ["Dimensi FLOW tetapi net_flow_usd_b = 0 (tidak ada nominal arus aktual)."],
        }
    if dim == "STOCK" and stock_t is None:
        reasons.append("Dimensi STOCK tetapi nilai stock_usd_t kosong.")
    if abs(net_b) > 500.0:
        return {
            "status": "REJECT",
            "source_tier": "INVALID",
            "reasons": [f"Nominal weekly flow tidak wajar (${net_b}B > $500B — kemungkinan salah satuan Million vs Billion)."],
        }
    if stock_t is not None and (stock_t < 0 or stock_t > 30.0):
        return {
            "status": "REJECT",
            "source_tier": "INVALID",
            "reasons": [f"Nominal stock tidak wajar (${stock_t}T)."],
        }

    # 2. Sign vs Evidence Quote Consistency Guard (anti-terbalik tanda +/- pada Global Fund Flows)
    # Gunakan word boundary (\b) agar "withdrew" tidak salah cocok dengan "drew" atau "pushed" dengan "shed".
    q_low = quote.lower()
    has_out = bool(
        re.search(
            r"\b(outflows?|withdrew|withdrawals?|shed|lost|redemptions?|net\s+sell|net\s+sales|keluar|dilepas)\b|流出",
            q_low,
        )
    )
    has_in = bool(
        re.search(
            r"\b(inflows?|drew|attracted|took\s+in|net\s+buy|net\s+purchases?|masuk)\b|流入",
            q_low,
        )
    )
    if has_out and not has_in and net_b > 0:
        reasons.append(f"Inkonsistensi tanda: kutipan menyatakan outflow tapi net_flow_usd_b positif (+${net_b}B).")
    elif has_in and not has_out and net_b < 0:
        reasons.append(f"Inkonsistensi tanda: kutipan menyatakan inflow tapi net_flow_usd_b negatif (${net_b}B).")

    # 3. Source Tier & Freshness (AI-01: unknown/fetched date masuk QUARANTINE, bukan fresh 0 hari)
    tier = classify_source_tier(src_url, f"{src_title} {item.get('provider', '')}", authority=src_auth)
    if tier == "TIER_3":
        reasons.append("Sumber belum termasuk whitelist Tier-1/Tier-2.")

    age_days, pub_status = _parse_pub_age(src_pub)
    if age_days is not None and age_days > max_age_days:
        return {
            "status": "REJECT",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            "reasons": [f"Laporan fund flow terlalu lama ({age_days} hari > batas {max_age_days} hari)."],
        }
    if pub_status != "PUBLISHED_AT":
        reasons.append(f"Tanggal publikasi laporan belum terverifikasi ({pub_status}) — perlu review freshness.")

    if not quote or not _evidence_has_number(quote):
        reasons.append("Kutipan bukti (evidence_quote) tidak memuat angka eksplisit.")
    else:
        # AI-02: nominal & arah yang diekstrak wajib benar-benar ada di kutipan
        amt_check, amt_detail = check_fund_amount(item)
        dir_check = check_fund_direction(item)
        idr = matching_idr_amounts(item)
        if amt_check == UNVERIFIED and idr:
            amt_check = MATCH
        if _is_bei_equity_flow(item):
            # NEW-03: basis yang sama dengan arus asing harian/YTD (NEW-02)
            bases = {market_basis(quote, a.value) for a in idr}
            if ALL_MARKET not in bases:
                if REGULAR_MARKET in bases:
                    reasons.append("Inkonsistensi basis pasar: angka asing BEI hanya pasar reguler, bukan seluruh pasar.")
                else:
                    reasons.append("Basis pasar angka asing BEI tidak disebut (reguler atau seluruh pasar).")
        if amt_check == MISMATCH:
            reasons.append(f"Inkonsistensi nominal: {amt_detail}.")
        if dir_check == MISMATCH and not any("Inkonsistensi tanda" in r for r in reasons):
            reasons.append("Inkonsistensi tanda: arah pada klausa nominal berlawanan dengan net_flow_usd_b.")
        unverified = [
            label
            for label, chk in ((f"nominal ({amt_detail})", amt_check), ("arah arus", dir_check))
            if chk == UNVERIFIED
        ]
        if unverified:
            reasons.append(f"Klaim belum terverifikasi di kutipan: {', '.join(unverified)}.")
    reasons.extend(_source_page_reasons(src_url, check))

    # AI-03: konfirmasi lintas penerbit pada 6 dimensi klaim (jumlah domain unik hanya syarat minimum)
    corro = assess_corroboration("fund_flow", item, citations, matched_cit, _parse_age_days, max_gap_days=7)
    corroborating = corro["corroborating_sources"]

    if _too_many_doubts(reasons):
        return {
            "status": "REJECT",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            **corro,
            "reasons": reasons,
        }
    if reasons or (tier != "TIER_1" and corroborating < 2):
        if not reasons:
            reasons.append(_single_source_reason(tier, corro))
        return {
            "status": "QUARANTINE",
            "source_tier": tier,
            "published_date_status": pub_status,
            "published_age_days": age_days,
            **corro,
            "reasons": reasons,
        }
    return {
        "status": "PASS",
        "source_tier": tier,
        "published_date_status": pub_status,
        "published_age_days": age_days,
        **corro,
        "reasons": [f"Lolos rule guard ({tier}, {corroborating} sumber terkonfirmasi, skala & tanda valid)."],
    }


def run_ai_critic_audit(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    flow_overrides: List[Dict[str, Any]],
    fund_flows: List[Dict[str, Any]],
    citations: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """
    Lapisan B: AI Skeptical Critic (Second-Pass Auditor).
    Mengecek kesalahan umum ekstraksi LLM: salah Stock vs Flow, salah 1D vs YTD, salah satuan, & periode pembanding lama.
    """
    if not flow_overrides and not fund_flows:
        return {}

    candidates = []
    for idx, ov in enumerate(flow_overrides):
        candidates.append({"id": f"ov_{idx}", "kind": "flow_override", "data": ov})
    for idx, ff in enumerate(fund_flows):
        candidates.append({"id": f"ff_{idx}", "kind": "fund_flow", "data": ff})

    system_prompt = (
        "Kamu adalah Skeptical Quant Auditor (Lapisan Validator ke-2).\n"
        "Tugasmu memeriksa kandidat ekstraksi data pasar berikut dan mencegah data palsu/lama/duplikat/salah tafsir masuk ke sistem.\n"
        "Cek 7 hal ketat:\n"
        "1. Apakah evidence_quote benar-benar mendukung angka & arah (POSITIVE/NEGATIVE/NEUTRAL) yang diekstrak?\n"
        "2. Apakah tidak tertukar antara STOCK (saldo kumulatif) vs FLOW (arus harian/mingguan)?\n"
        "3. Apakah tidak tertukar antara horizon 1D/5D/20D vs YTD (misal net buy 1 hari TIDAK cukup untuk 20D POSITIVE jika tren masih outflow -> wajib QUARANTINE/REJECT)?\n"
        "4. Apakah satuan akurat (USD Billion vs Million; IDR Miliar vs Triliun)?\n"
        "5. HANYA PERIODE TERBARU: Jika kandidat fund_flow ternyata angka periode pembanding lama (mis. pekan lalu / 2 pekan lalu / bulan lalu seperti 2 Des, 9 Des, atau November ketika sudah ada data pekan lebih baru di sitasi), WAJIB beri putusan REJECT dengan alasan 'Angka periode pembanding lama (bukan periode terbaru)'.\n"
        "6. KONSISTENSI SKOR vs STATUS (flow_override): POSITIVE wajib score >= 60, NEUTRAL wajib score 40–60, NEGATIVE wajib score <= 40. Jika bertabrakan, WAJIB REJECT!\n"
        "7. KONSISTENSI TANDA & ANTI-DUPLIKAT (fund_flow): Pastikan tanda +/- pada net_flow_usd_b 100% cocok dengan evidence_quote (outflow = negatif, inflow = positif), dan jika ada 2 kandidat fund_flow untuk provider & kelas aset yang sama persis di batch ini, lolosan hanya 1 yang paling akurat dan REJECT duplikatnya!\n"
        "Balas HANYA dalam JSON valid:\n"
        "{\n"
        '  "verdicts": [\n'
        '    {"id": "ov_0", "decision": "PASS | QUARANTINE | REJECT", "reason": "Alasan singkat 1 kalimat Bahasa Indonesia"}\n'
        "  ]\n"
        "}"
    )

    user_prompt = (
        f"SITASI BERITA:\n{json.dumps(citations[:10], ensure_ascii=False)}\n\n"
        f"KANDIDAT EKSTRAKSI UNTUK DIAUDIT:\n{json.dumps(candidates, ensure_ascii=False)}"
    )

    try:
        res = _call_llm_provider(
            provider=provider,
            api_key=api_key,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            enable_web_search=False,
            expect_json=True,
        )
        parsed = _extract_json_block(res["content"])
        verdict_map: Dict[str, Dict[str, Any]] = {}
        for v in parsed.get("verdicts") or []:
            if isinstance(v, dict) and v.get("id"):
                dec = str(v.get("decision", "QUARANTINE")).upper().strip()
                if dec not in ("PASS", "QUARANTINE", "REJECT"):
                    dec = "QUARANTINE"
                verdict_map[str(v["id"])] = {
                    "decision": dec,
                    "reason": str(v.get("reason") or "Audit AI Critic selesai.")[:220],
                }
        return verdict_map
    except Exception as exc:
        # Jika AI Critic gagal dipanggil, fail-safe ke QUARANTINE (tidak pernah auto-PASS tanpa audit)
        return {
            c["id"]: {"decision": "QUARANTINE", "reason": f"AI Critic dilewati ({str(exc)[:80]}) — dialihkan ke review manual."}
            for c in candidates
        }


def _combine_decisions(det_status: str, critic_decision: str) -> Literal["PASS", "QUARANTINE", "REJECT"]:
    """
    Gabungan konservatif 3-lapis:
    - Keduanya PASS -> PASS (auto-apply).
    - Salah satu REJECT -> REJECT.
    - Keduanya QUARANTINE (double-doubt: Rule Guard DAN AI Critic sama-sama ragu) -> otomatis REJECT agar tidak menumpuk sampah.
    - Hanya salah satu QUARANTINE (zona abu-abu, mis. Rule QUARANTINE + Critic PASS) -> QUARANTINE (lanjut ke Lapisan C Cross-Check).
    """
    if det_status == "REJECT" or critic_decision == "REJECT":
        return "REJECT"
    if det_status == "PASS" and critic_decision == "PASS":
        return "PASS"
    if det_status == "QUARANTINE" and critic_decision == "QUARANTINE":
        return "REJECT"
    return "QUARANTINE"


def _has_hard_integrity_error(record: Dict[str, Any]) -> Optional[str]:
    """Cek ulang pelanggaran integritas keras (HSC blacklist, skor-status bentrok, tanda +/- terbalik)."""
    kind = str(record.get("kind", "")).lower()
    data = record.get("data") or {}
    val = record.get("validation") or {}
    det_reasons = " ".join(str(r) for r in (val.get("deterministic_reasons") or [])).lower()
    for kw in ("blacklist", "bukan arus", "inkonsistensi", "tidak memuat angka", "terlalu lama", "tidak wajar", "kosong", "periode lain"):
        if kw in det_reasons:
            return f"Pelanggaran integritas deterministik ({kw})."

    if kind == "flow_override":
        ticker = str(data.get("ticker", "")).upper().strip()
        if ticker in HSC_BLACKLIST_SET:
            return f"{ticker} masuk 14 HSC Blacklist."
        if is_category_figure(ticker, str(data.get("evidence_quote") or "")):
            return f"Angka di kutipan adalah total satu kategori/indeks, bukan arus {ticker} sendiri."
        status = str(data.get("flow_20d_status", "NEUTRAL")).upper().strip()
        score = float(data.get("flow_score", 50.0))
        if status == "POSITIVE" and score < 60.0:
            return f"Inkonsistensi skor: POSITIVE tapi score {score} (<60)."
        if status == "NEGATIVE" and score > 40.0:
            return f"Inkonsistensi skor: NEGATIVE tapi score {score} (>40)."
        if status == "NEUTRAL" and (score < 40.0 or score > 60.0):
            return f"Inkonsistensi skor: NEUTRAL tapi score {score} di luar 40–60."
    elif kind == "fund_flow":
        net_b = float(data.get("net_flow_usd_b", 0.0))
        dim = str(data.get("dimension", "FLOW")).upper().strip()
        if dim == "FLOW" and net_b == 0.0:
            return "Dimensi FLOW dengan nominal 0."
        q_low = str(data.get("evidence_quote") or "").lower()
        has_out = bool(
            re.search(
                r"\b(outflows?|withdrew|withdrawals?|shed|lost|redemptions?|net\s+sell|net\s+sales|keluar|dilepas)\b|流出",
                q_low,
            )
        )
        has_in = bool(
            re.search(
                r"\b(inflows?|drew|attracted|took\s+in|net\s+buy|net\s+purchases?|masuk)\b|流入",
                q_low,
            )
        )
        if has_out and not has_in and net_b > 0:
            return f"Inkonsistensi tanda: kutipan outflow tapi net_flow_usd_b positif (+${net_b}B)."
        if has_in and not has_out and net_b < 0:
            return f"Inkonsistensi tanda: kutipan inflow tapi net_flow_usd_b negatif (${net_b}B)."
        # AI-02: dihitung ulang agar item antrean lama (sebelum guard ini ada) ikut tersaring
        amt_check, amt_detail = check_fund_amount(data)
        if amt_check == MISMATCH:
            return f"Inkonsistensi nominal: {amt_detail}."
    return None


_ID_MONTHS = {
    1: "Januari",
    2: "Februari",
    3: "Maret",
    4: "April",
    5: "Mei",
    6: "Juni",
    7: "Juli",
    8: "Agustus",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Desember",
}
_EN_MONTHS = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}


def _current_month_stamps() -> Tuple[str, str]:
    now = datetime.now(timezone.utc)
    return f"{_ID_MONTHS[now.month]} {now.year}", f"{_EN_MONTHS[now.month]} {now.year}"


LAYER_C_CHECKLIST = (
    "instrument_match",
    "direction_match",
    "amount_currency_match",
    "period_match",
    "metric_match",
    "independent_origin",
)


def _build_crosscheck_query(record: Dict[str, Any]) -> str:
    """Bangun query pencarian pembanding yang ringkas + stempel bulan/tahun berjalan otomatis."""
    month_id, month_en = _current_month_stamps()
    kind = str(record.get("kind", "")).lower()
    data = record.get("data") or {}
    if kind == "flow_override":
        ticker = str(data.get("ticker", "")).upper().strip()
        base = ticker.split(".")[0].split("-")[0]
        if ticker.endswith(".JK"):
            return f"{base} net buy OR net sell asing BEI {month_id}"
        return f"{base} ETF OR fund flows weekly {month_en}"
    prov = str(data.get("provider", "")).lower()
    if "lseg" in prov or "lipper" in prov:
        return f"LSEG Lipper global equity money market bond fund flows {month_en}"
    if "bofa" in prov or "epfr" in prov or "bank of america" in prov:
        return f"BofA EPFR Flow Show equity money market bond gold crypto flows {month_en}"
    if "ici" in prov:
        return f"ICI mutual fund ETF weekly flows money market {month_en}"
    if "bei" in prov or "idx" in prov:
        return f"BEI IHSG net foreign buy sell mingguan {month_id}"
    asset = str(data.get("asset_class", "fund flows"))[:40]
    return f"{data.get('provider', '')} {asset} fund flows {month_en}".strip()


def _record_origin(record: Dict[str, Any]) -> str:
    """Penerbit asal item karantina; item lama tanpa source_origin diturunkan dari source_url."""
    stored = str((record.get("validation") or {}).get("source_origin") or "")
    return stored or source_origin((record.get("data") or {}).get("source_url"))


def _verify_promotion(verdict: Dict[str, Any], indep: List[Dict[str, Any]], data: Dict[str, Any]) -> Optional[str]:
    """AI-04: None bila PROMOTE_PASS sah; selain itu alasan penolakannya. Putusan Judge saja tidak pernah cukup."""
    if not indep:
        return "belum ditemukan sumber independen TIER_1/TIER_2"
    url = verdict.get("corroborating_url")
    if not isinstance(url, str) or url not in {h["url"] for h in indep}:
        return "corroborating_url tidak ada di daftar sumber independen hasil pencarian"
    checklist = verdict.get("checklist") or {}
    # Hanya boolean True asli yang diterima; "true"/1/null dianggap belum terverifikasi
    missing = [k for k in LAYER_C_CHECKLIST if checklist.get(k) is not True]
    if missing:
        return f"checklist belum terpenuhi ({', '.join(missing)})"
    # NEW-11: Judge pernah mencocokkan angka latar di catatan (TLT 2 Des), bukan angka di kutipan bukti (18 Des)
    hit = next(h for h in indep if h["url"] == url)
    confirmed = quoted_amount_confirmed(str(data.get("evidence_quote") or ""), f"{hit.get('title')}. {hit.get('snippet')}")
    if confirmed is None:
        return "nominal di kutipan tidak bisa dibaca otomatis"
    return None if confirmed else "nominal di kutipan tidak disebut sumber pembanding"


def run_layer_c_crosscheck(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    quarantine_items: List[Dict[str, Any]],
    max_items: int = 16,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """
    Lapisan C: Autonomous Auto-Triage & Cross-Check Verifier.
    1. Auto-drop (REJECT) item dengan pelanggaran integritas atau double-doubt (Rule QUARANTINE + Critic QUARANTINE).
    2. Untuk zona abu-abu (Rule QUARANTINE + Critic PASS), jalankan pencarian verifikasi silang ke domain TIER_1/TIER_2 independen.
    3. Judge LLM memverifikasi kecocokan angka & arah terhadap sumber independen -> PROMOTE_PASS / REJECT / KEEP_QUARANTINE.
    """
    if not quarantine_items:
        return [], [], [], {"checked": 0, "promoted": 0, "auto_rejected": 0, "remaining": 0}

    promoted: List[Dict[str, Any]] = []
    remaining: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []

    # Step 1: Deterministic Auto-Triage (0 API calls)
    for rec in quarantine_items:
        val = dict(rec.get("validation") or {})
        data = rec.get("data") or {}
        src_url = data.get("source_url")
        # Re-evaluasi tier dengan whitelist terbaru (mis. euronext.com -> TIER_2)
        fresh_tier = classify_source_tier(src_url, str(data.get("provider") or data.get("note") or ""))
        if fresh_tier in ("TIER_1", "TIER_2"):
            val["source_tier"] = fresh_tier
        rec["validation"] = val

        hard_err = _has_hard_integrity_error(rec)
        det_st = str(val.get("deterministic_status", "QUARANTINE")).upper()
        crit_dec = str(val.get("critic_decision", "QUARANTINE")).upper()

        if hard_err:
            val["final_decision"] = "REJECT"
            val["layer_c_decision"] = "AUTO_REJECT_INTEGRITY"
            val["layer_c_reason"] = f"Lapisan C Auto-Reject: {hard_err}"
            rejected.append(rec)
            continue

        if det_st != "PASS" and crit_dec != "PASS":
            val["final_decision"] = "REJECT"
            val["layer_c_decision"] = "AUTO_REJECT_DOUBLE_DOUBT"
            val["layer_c_reason"] = (
                "Lapisan C Auto-Reject: Rule Guard dan AI Critic sama-sama tidak meloloskan item ini."
            )
            rejected.append(rec)
            continue

        if crit_dec == "PASS" and len(candidates) < max_items:
            candidates.append(rec)
        else:
            remaining.append(rec)

    if not candidates:
        return (
            promoted,
            remaining,
            rejected,
            {
                "checked": 0,
                "promoted": 0,
                "auto_rejected": len(rejected),
                "remaining": len(remaining),
            },
        )

    # Step 2: Deduplicated parallel web search for independent TIER_1/TIER_2 corroboration
    query_by_id: Dict[str, str] = {str(c.get("id")): _build_crosscheck_query(c) for c in candidates}
    unique_queries = list(dict.fromkeys(query_by_id.values()))[:6]

    def _run_search(q: str) -> Tuple[str, List[Dict[str, Any]]]:
        hits: List[Dict[str, Any]] = []
        if provider == "deepseek" and api_key:
            for r in _deepseek_tools_search(api_key, q, count=5):
                url = str(r.get("url") or "").strip()
                if not url:
                    continue
                auth = int(r.get("authority", -1)) if r.get("authority") is not None else -1
                tier = classify_source_tier(url, str(r.get("site_name") or r.get("title") or ""), authority=auth)
                if tier in ("TIER_1", "TIER_2"):
                    hits.append(
                        {
                            "title": str(r.get("title") or "")[:160],
                            "url": url,
                            "domain": source_origin(url, str(r.get("title") or "")),
                            "tier": tier,
                            "date": str(r.get("date") or ""),
                            "snippet": str(r.get("content") or r.get("summary") or "")[:550],
                        }
                    )
        else:
            for r in fetch_public_news_feed(query=q, limit_per_feed=5):
                url = str(r.get("link") or "").strip()
                if not url:
                    continue
                tier = classify_source_tier(url, str(r.get("title") or ""))
                if tier in ("TIER_1", "TIER_2"):
                    hits.append(
                        {
                            "title": str(r.get("title") or "")[:160],
                            "url": url,
                            "domain": source_origin(url, str(r.get("title") or "")),
                            "tier": tier,
                            "date": str(r.get("published") or ""),
                            "snippet": str(r.get("snippet") or r.get("title") or "")[:400],
                        }
                    )
        return q, hits

    search_results: Dict[str, List[Dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for q, hits in pool.map(_run_search, unique_queries):
            search_results[q] = hits

    # Siapkan payload Judge per kandidat dengan daftar sumber INDEPENDEN (domain berbeda)
    judge_items: List[Dict[str, Any]] = []
    indep_hits_by_id: Dict[str, List[Dict[str, Any]]] = {}
    for c in candidates:
        cid = str(c.get("id"))
        data = c.get("data") or {}
        orig_dom = _record_origin(c)
        q = query_by_id[cid]
        all_hits = search_results.get(q) or []
        # Tanpa identitas penerbit asal, independensi tidak bisa dibuktikan -> tidak ada kandidat pembanding
        indep = [
            h
            for h in all_hits
            if orig_dom
            and h["domain"]
            and h["domain"] != orig_dom
            and not is_syndicated_copy(orig_dom, str(data.get("evidence_quote") or ""), f"{h['title']}. {h['snippet']}")
        ][:4]
        indep_hits_by_id[cid] = indep
        judge_items.append(
            {
                "id": cid,
                "kind": c.get("kind"),
                "source_tier": (c.get("validation") or {}).get("source_tier"),
                "original_domain": orig_dom,
                "data": data,
                "independent_credible_sources": indep,
            }
        )

    # Step 3: Batched Layer C Cross-Check Judge LLM call
    system_prompt = (
        "Kamu adalah Layer C Cross-Check Verifier (Hakim Independen) untuk sistem Global Money Flow Radar.\n"
        "Setiap kandidat di bawah ini sudah lolos AI Critic (isi kutipan awal valid), tetapi masih tertahan di Quarantine "
        "karena berasal dari sumber tunggal (TIER_2 tunggal) atau sumber belum di-whitelist (TIER_3).\n"
        "Tugasmu memeriksa `independent_credible_sources` (media TIER_1/TIER_2 dari domain berbeda yang baru dicari):\n"
        "1. Putuskan `PROMOTE_PASS` HANYA JIKA satu sumber independen yang sama mengonfirmasi KEENAM hal berikut, dan isi masing-masing sebagai boolean di `checklist`:\n"
        "   - instrument_match: ticker/kelas aset & wilayah sama; - direction_match: arah inflow/outflow sama;\n"
        "   - amount_currency_match: nominal DAN mata uang sama; - period_match: periode pelaporan sama (harian/mingguan/YTD tidak tertukar);\n"
        "   - metric_match: definisi metrik sama (FLOW vs STOCK); - independent_origin: bukan sindikasi, kutipan, atau rilis pers yang sama dengan sumber awal.\n"
        "   Yang dicocokkan adalah nominal di `evidence_quote`, BUKAN angka lain di `note`.\n"
        "   Isi false jika tidak disebut di title/snippet. `corroborating_url` WAJIB disalin persis dari `independent_credible_sources`.\n"
        "2. Putuskan `REJECT` JIKA: sumber independen membantah angka/arahnya, ATAU ternyata data hanya 1 hari (1D) / kumulatif YTD / proksi agregat yang tidak spesifik untuk ticker.\n"
        "3. Putuskan `KEEP_QUARANTINE` JIKA: belum ada sumber independen yang mengonfirmasi maupun membantah, namun data tampak wajar untuk dicek manual.\n"
        "Balas HANYA dalam JSON valid:\n"
        "{\n"
        '  "verdicts": [\n'
        '    {"id": "...", "decision": "PROMOTE_PASS | REJECT | KEEP_QUARANTINE", "corroborating_url": "https://... atau null", "checklist": {"instrument_match": false, "direction_match": false, "amount_currency_match": false, "period_match": false, "metric_match": false, "independent_origin": false}, "reason": "Alasan singkat 1 kalimat Bahasa Indonesia"}\n'
        "  ]\n"
        "}"
    )

    verdict_map: Dict[str, Dict[str, Any]] = {}
    try:
        res = _call_llm_provider(
            provider=provider,
            api_key=api_key,
            model=model,
            system_prompt=system_prompt,
            user_prompt=json.dumps(judge_items, ensure_ascii=False),
            enable_web_search=False,
            expect_json=True,
        )
        parsed = _extract_json_block(res["content"])
        for v in parsed.get("verdicts") or []:
            if isinstance(v, dict) and v.get("id"):
                dec = str(v.get("decision", "KEEP_QUARANTINE")).upper().strip()
                if dec not in ("PROMOTE_PASS", "REJECT", "KEEP_QUARANTINE"):
                    dec = "KEEP_QUARANTINE"
                verdict_map[str(v["id"])] = {
                    "decision": dec,
                    "corroborating_url": v.get("corroborating_url"),
                    "checklist": v.get("checklist") if isinstance(v.get("checklist"), dict) else {},
                    "reason": str(v.get("reason") or "Verifikasi silang Lapisan C selesai.")[:240],
                }
    except Exception as exc:
        # Fail-safe: jangan promosikan jika Judge gagal
        for c in candidates:
            val = c.get("validation") or {}
            val["layer_c_decision"] = "KEEP_QUARANTINE"
            val["layer_c_reason"] = f"Lapisan C dilewati ({str(exc)[:80]})."
            remaining.append(c)
        return (
            promoted,
            remaining,
            rejected,
            {
                "checked": len(candidates),
                "promoted": 0,
                "auto_rejected": len(rejected),
                "remaining": len(remaining),
            },
        )

    # Step 4: Apply Layer C verdicts with deterministic safety guard
    for c in candidates:
        cid = str(c.get("id"))
        val = c.get("validation") or {}
        indep = indep_hits_by_id.get(cid) or []
        v = verdict_map.get(
            cid,
            {"decision": "KEEP_QUARANTINE", "corroborating_url": None, "reason": "Tidak ada putusan Lapisan C."},
        )
        dec = v["decision"]
        block_reason = _verify_promotion(v, indep, c.get("data") or {}) if dec == "PROMOTE_PASS" else None
        val["layer_c_checklist"] = {k: (v.get("checklist") or {}).get(k) is True for k in LAYER_C_CHECKLIST}

        if dec == "PROMOTE_PASS" and block_reason is None:
            val["final_decision"] = "PASS"
            val["layer_c_decision"] = "PROMOTE_PASS"
            val["layer_c_reason"] = v["reason"]
            val["layer_c_corroborating_url"] = v["corroborating_url"]
            # Sumber asal + satu sumber yang terverifikasi; hit pencarian lain belum tentu mengonfirmasi
            val["corroborating_sources"] = max(int(val.get("corroborating_sources") or 0), 2)
            promoted.append(c)
        elif dec == "REJECT":
            val["final_decision"] = "REJECT"
            val["layer_c_decision"] = "REJECT"
            val["layer_c_reason"] = v["reason"]
            rejected.append(c)
        else:
            val["final_decision"] = "QUARANTINE"
            val["layer_c_decision"] = "KEEP_QUARANTINE"
            val["layer_c_reason"] = (
                v["reason"]
                if dec != "PROMOTE_PASS"
                else f"Promosi otomatis ditahan: {block_reason} — tetap di karantina."
            )
            remaining.append(c)

    return (
        promoted,
        remaining,
        rejected,
        {
            "checked": len(candidates),
            "promoted": len(promoted),
            "auto_rejected": len(rejected),
            "remaining": len(remaining),
        },
    )


_BEI_TICKER_RE = re.compile(r"^[A-Z]{4}\.JK$")
_CRYPTO_TICKER_RE = re.compile(r"^[A-Z0-9]{2,10}-USD$")
_GLOBAL_TICKER_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z]{1,2})?$")


def normalize_asset_ticker(raw: str, category_hint: str = "AUTO") -> str:
    tk = str(raw or "").upper().strip().lstrip("$")
    hint = str(category_hint or "AUTO").upper().strip()
    if hint == "INDONESIA" and re.fullmatch(r"[A-Z]{4}", tk):
        return f"{tk}.JK"
    if hint == "CRYPTO" and re.fullmatch(r"[A-Z0-9]{2,10}", tk):
        return f"{tk}-USD"
    return tk


def normalize_bei_ticker(raw: str) -> str:
    tk = str(raw or "").upper().strip().lstrip("$")
    if re.fullmatch(r"[A-Z]{4}", tk):
        tk = f"{tk}.JK"
    return tk


def _infer_asset_category(ticker: str, category_hint: str = "AUTO") -> str:
    hint = str(category_hint or "AUTO").upper().strip()
    if ticker.endswith(".JK"):
        return "INDONESIA"
    if ticker.endswith("-USD"):
        return "CRYPTO"
    if hint in ("GLOBAL", "COMMODITIES"):
        return hint
    return "GLOBAL"


def validate_asset_ticker_candidate(
    cand: Dict[str, Any],
    existing_tickers: Optional[set] = None,
    dismissed_tickers: Optional[set] = None,
    verify_live_price: bool = True,
    min_history_days: int = 60,
    min_daily_turnover_idr: float = 5_000_000_000.0,
    min_daily_turnover_usd_global: float = 10_000_000.0,
    min_daily_turnover_usd_crypto: float = 20_000_000.0,
) -> Dict[str, Any]:
    """
    Validasi kandidat Aset Baru Lintas Kategori (BEI .JK, Global/Komoditas US ETF/Saham, Kripto -USD):
    1. Format ticker Yahoo Finance valid (XXXX.JK, XXX-USD, atau saham/ETF global).
    2. Blokir otomatis 14 HSC Blacklist BEI.
    3. Tidak duplikat dengan 31 universe inti, custom universe aktif, atau daftar dismissed.
    4. Cek harga & likuiditas live di Yahoo Finance (>=60 hari perdagangan + batas likuiditas per kelas aset).
    """
    hint = str(cand.get("category") or "AUTO").upper().strip()
    ticker = normalize_asset_ticker(cand.get("ticker", ""), category_hint=hint)
    if not ticker:
        return {"valid": False, "ticker": "", "reason": "Kode ticker wajib diisi."}

    # Cek blokir HSC Blacklist baik dengan atau tanpa akhiran .JK
    if ticker in HSC_BLACKLIST_SET or (re.fullmatch(r"[A-Z]{4}", ticker) and f"{ticker}.JK" in HSC_BLACKLIST_SET):
        blk = ticker if ticker.endswith(".JK") else f"{ticker}.JK"
        return {"valid": False, "ticker": blk, "reason": f"{blk} masuk daftar 14 HSC Blacklist — diblokir otomatis."}

    if not (_BEI_TICKER_RE.match(ticker) or _CRYPTO_TICKER_RE.match(ticker) or _GLOBAL_TICKER_RE.match(ticker)):
        return {
            "valid": False,
            "ticker": ticker,
            "reason": f"Format '{ticker}' tidak dikenali (gunakan contoh: TLKM.JK, NVDA, GDX, atau AVAX-USD).",
        }

    # Jika AUTO dan input 4 huruf polos, cek apakah sudah ada di universe sebagai .JK atau polos
    if existing_tickers and (ticker in existing_tickers or (hint == "AUTO" and f"{ticker}.JK" in existing_tickers)):
        return {"valid": False, "ticker": ticker, "reason": f"{ticker} sudah ada di universe Radar."}
    if dismissed_tickers and ticker in dismissed_tickers:
        return {"valid": False, "ticker": ticker, "reason": f"{ticker} sudah pernah di-dismiss."}

    last_price: Optional[float] = None
    ret_20d_pct: Optional[float] = None
    median_turnover_idr_b: Optional[float] = None
    median_turnover_usd_m: Optional[float] = None
    history_days: int = 0
    resolved_ticker = ticker

    if verify_live_price:
        try:
            import yfinance as yf  # local import agar tetap jalan di offline unit test

            df = yf.Ticker(resolved_ticker).history(period="6mo", auto_adjust=True)
            # Auto-fallback untuk input 4 huruf BEI tanpa .JK (mis. "TLKM" -> "TLKM.JK")
            if (df is None or df.empty or len(df.dropna(subset=["Close", "Volume"])) < min_history_days) and hint == "AUTO" and re.fullmatch(r"[A-Z]{4}", resolved_ticker):
                alt_tk = f"{resolved_ticker}.JK"
                if alt_tk in HSC_BLACKLIST_SET:
                    return {"valid": False, "ticker": alt_tk, "reason": f"{alt_tk} masuk daftar 14 HSC Blacklist — diblokir otomatis."}
                if existing_tickers and alt_tk in existing_tickers:
                    return {"valid": False, "ticker": alt_tk, "reason": f"{alt_tk} sudah ada di universe Radar."}
                alt_df = yf.Ticker(alt_tk).history(period="6mo", auto_adjust=True)
                if alt_df is not None and not alt_df.empty:
                    resolved_ticker = alt_tk
                    df = alt_df

            if df is None or df.empty:
                return {"valid": False, "ticker": resolved_ticker, "reason": f"{resolved_ticker} tidak memiliki data harga aktif di Yahoo Finance."}
            df = df.dropna(subset=["Close", "Volume"])
            history_days = int(len(df))
            if history_days < min_history_days:
                return {
                    "valid": False,
                    "ticker": resolved_ticker,
                    "reason": f"Riwayat harga {resolved_ticker} terlalu pendek ({history_days} hari < minimal {min_history_days} hari).",
                }
            last_price = round(float(df["Close"].iloc[-1]), 4 if float(df["Close"].iloc[-1]) < 10 else 2)
            if len(df) >= 21:
                p20 = float(df["Close"].iloc[-21])
                if p20 > 0:
                    ret_20d_pct = round(((float(df["Close"].iloc[-1]) / p20) - 1.0) * 100.0, 2)

            turnover_series = (df["Close"] * df["Volume"]).tail(20)
            med_turnover = float(turnover_series.median()) if len(turnover_series) > 0 else 0.0
            cat_check = _infer_asset_category(resolved_ticker, hint)
            if cat_check == "INDONESIA":
                median_turnover_idr_b = round(med_turnover / 1e9, 2)
                if med_turnover < min_daily_turnover_idr:
                    return {
                        "valid": False,
                        "ticker": resolved_ticker,
                        "reason": f"Likuiditas {resolved_ticker} terlalu tipis (median Rp {median_turnover_idr_b}M/hari < batas Rp {round(min_daily_turnover_idr / 1e9, 1)}M/hari).",
                    }
            elif cat_check == "CRYPTO":
                median_turnover_usd_m = round(med_turnover / 1e6, 2)
                if med_turnover < min_daily_turnover_usd_crypto:
                    return {
                        "valid": False,
                        "ticker": resolved_ticker,
                        "reason": f"Likuiditas kripto {resolved_ticker} terlalu tipis (median ${median_turnover_usd_m}M/hari < batas ${round(min_daily_turnover_usd_crypto / 1e6, 0):.0f}M/hari).",
                    }
            else:
                median_turnover_usd_m = round(med_turnover / 1e6, 2)
                if med_turnover < min_daily_turnover_usd_global:
                    return {
                        "valid": False,
                        "ticker": resolved_ticker,
                        "reason": f"Likuiditas {resolved_ticker} terlalu tipis (median ${median_turnover_usd_m}M/hari < batas ${round(min_daily_turnover_usd_global / 1e6, 0):.0f}M/hari).",
                    }
        except Exception as exc:
            return {"valid": False, "ticker": resolved_ticker, "reason": f"Gagal memverifikasi data pasar {resolved_ticker}: {str(exc)[:100]}"}

    category = _infer_asset_category(resolved_ticker, hint)
    currency = "IDR" if category == "INDONESIA" else "USD"
    src_url = cand.get("source_url")
    tier = classify_source_tier(src_url, str(cand.get("reason") or ""))
    default_name = (
        f"Emiten BEI {resolved_ticker.replace('.JK', '')}"
        if category == "INDONESIA"
        else resolved_ticker
    )
    return {
        "valid": True,
        "ticker": resolved_ticker,
        "name": str(cand.get("name") or default_name)[:80],
        "category": category,
        "currency": currency,
        "signal_direction": str(cand.get("signal_direction") or "INFLOW").upper(),
        "reason": str(cand.get("reason") or "Terdeteksi arus dana / katalis kuat dari berita pasar")[:220],
        "evidence_quote": str(cand.get("evidence_quote") or "")[:240],
        "source_url": str(src_url)[:300] if src_url else None,
        "source_tier": tier,
        "last_price": last_price,
        "last_price_idr": last_price if currency == "IDR" else None,
        "ret_20d_pct": ret_20d_pct,
        "median_turnover_idr_b": median_turnover_idr_b,
        "median_turnover_usd_m": median_turnover_usd_m,
        "history_days": history_days,
        "discovered_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# Backward-compatible alias
validate_bei_ticker_candidate = validate_asset_ticker_candidate


def validate_indonesia_macro_update(
    macro_obj: Optional[Dict[str, Any]],
    citations: List[Dict[str, Any]],
    max_age_days: int = 10,
    stored: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Validasi deterministik ketat untuk update agregat Makro Indonesia (BEI Net Foreign 1D/YTD, BI-Rate, SBN 10Y, Cadeva):
    - Wajib ada evidence_quote berangka & sumber kredibel (TIER_1/TIER_2 atau sitasi terkonfirmasi)
    - Batas kewajaran satuan (mencegah salah baca Miliar vs Triliun)
    - Tanggal observasi valid & tidak basi (> max_age_days hari).
    - Arus asing 1D & YTD hanya diterima bila basisnya seluruh pasar (bukan pasar reguler saja).
    """
    if not isinstance(macro_obj, dict):
        return {"valid": False, "patch": {}, "reason": "Kosong"}

    quote = str(macro_obj.get("evidence_quote") or "").strip()
    if len(quote) < 12 or not _evidence_has_number(quote):
        return {"valid": False, "patch": {}, "reason": "Kutipan bukti angka terlalu pendek atau tanpa nominal."}

    today = datetime.now(timezone.utc).date()
    as_of_raw = str(macro_obj.get("as_of_date") or "").strip()[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of_raw):
        as_of_raw = today.strftime("%Y-%m-%d")
    try:
        obs_dt = datetime.strptime(as_of_raw, "%Y-%m-%d").date()
        age = (today - obs_dt).days
        if age > max_age_days or age < -1:
            return {"valid": False, "patch": {}, "reason": f"Tanggal data makro RI di luar rentang wajar ({as_of_raw})."}
    except ValueError:
        return {"valid": False, "patch": {}, "reason": "Format tanggal as_of_date tidak valid."}

    src_url = str(macro_obj.get("source_url") or "").strip()
    tier = classify_source_tier(src_url, quote)
    corroborating = sum(
        1 for c in (citations or []) if classify_source_tier(c.get("url"), str(c.get("title") or "")) in ("TIER_1", "TIER_2")
    )
    if tier not in ("TIER_1", "TIER_2") and corroborating < 2:
        return {
            "valid": False,
            "patch": {},
            "reason": f"Sumber makro RI belum termasuk whitelist Tier-1/Tier-2 ({tier}, {corroborating} sitasi).",
        }

    bounds = {
        "net_foreign_1d_idr_b": (-15000.0, 15000.0),
        "net_foreign_ytd_idr_t": (-500.0, 500.0),
        "bi_rate_pct": (2.0, 15.0),
        "sbn_10y_yield_pct": (3.0, 15.0),
        "fx_reserves_usd_b": (50.0, 350.0),
    }
    patch: Dict[str, Any] = {}
    for field, (lo, hi) in bounds.items():
        val = macro_obj.get(field)
        if val is None or val == "":
            continue
        try:
            fval = float(val)
        except Exception:
            continue
        if lo <= fval <= hi:
            patch[field] = round(fval, 2)

    notes: List[str] = []
    prev = resolve_foreign_flow(stored)
    if "net_foreign_1d_idr_b" in patch:
        basis = market_basis(quote, patch["net_foreign_1d_idr_b"] * 1e9)
        if basis != ALL_MARKET or as_of_raw < prev["net_foreign_obs_date"]:
            notes.append(f"Arus asing 1D diabaikan (basis {basis}, tanggal {as_of_raw}).")
            del patch["net_foreign_1d_idr_b"]
        else:
            patch["net_foreign_1d_market"] = ALL_MARKET
            patch["net_foreign_1d_as_of"] = as_of_raw
    if "net_foreign_ytd_idr_t" in patch:
        ytd_quote = str(macro_obj.get("net_foreign_ytd_quote") or quote).strip()
        ytd_date = str(macro_obj.get("net_foreign_ytd_as_of") or "").strip()[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ytd_date) or ytd_date > as_of_raw:
            ytd_date = as_of_raw
        prev_ytd = (prev["net_foreign_ytd_idr_t"], prev["net_foreign_ytd_obs_date"])
        if ytd_date < prev_ytd[1] or not ytd_basis_ok(patch["net_foreign_ytd_idr_t"], ytd_quote, ytd_date, prev_ytd):
            notes.append(f"Arus asing YTD {patch['net_foreign_ytd_idr_t']}T diabaikan (bukan/belum terbukti seluruh pasar, atau lebih lama).")
            del patch["net_foreign_ytd_idr_t"]
        else:
            patch["net_foreign_ytd_market"] = ALL_MARKET
            patch["net_foreign_ytd_as_of"] = ytd_date
            patch["net_foreign_ytd_quote"] = ytd_quote[:400]

    metric_count = sum(1 for field in bounds if field in patch)
    if not metric_count:
        return {"valid": False, "patch": {}, "reason": " ".join(notes) or "Tidak ada angka makro RI dalam batas kewajaran."}

    patch["as_of_date"] = as_of_raw
    patch["source_url"] = src_url[:300] if src_url else (citations[0]["url"][:300] if citations else "")
    patch["evidence_quote"] = quote[:400]
    patch["source_tier"] = tier
    return {"valid": True, "patch": patch, "reason": " ".join([f"Terverifikasi ({tier}, {metric_count} metrik).", *notes])}


def _provider_key(item: Dict[str, Any]) -> str:
    """Kata pertama nama penyedia; "SoSoValue (via KuCoin)" dan "SoSoValue (via PANews)" dianggap sama."""
    return next(iter(re.findall(r"[a-z0-9]+", str(item.get("provider") or "").lower())), "")


def _recent_applied_flows(records: List[Dict[str, Any]], max_age_days: int = 7) -> List[Dict[str, Any]]:
    """Arus dana yang sudah diterapkan dalam sepekan terakhir, untuk menangkap laporan dobel dari penyedia lain."""
    out = []
    for rec in records:
        age = _parse_age_days(str(rec.get("created_at_utc") or ""))
        if rec.get("kind") == "fund_flow" and age is not None and age <= max_age_days:
            out.append(rec.get("data") or {})
    return out


def run_validated_auto_pipeline(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    base_currency: Literal["IDR", "USD"],
    snapshot_builder,
    apply_override_fn,
    apply_fund_flow_fn,
    apply_indonesia_macro_fn=None,
    mode: Literal["daily", "weekly", "full"] = "full",
    enable_web_search: bool = True,
    extra_universe_tickers: Optional[List[str]] = None,
    dismissed_tickers: Optional[List[str]] = None,
    stored_indonesia_macro: Optional[Dict[str, Any]] = None,
    applied_records: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Menjalankan pipeline otomatis 3 lapis (jadwal pagi 07:53 WIB):
    1. Collector + AI Extractor (BEI Foreign Flow & Agregat Makro RI, Global/Commodity/Crypto Pulse, &/atau Weekly EPFR/Lipper/ICI + Saran Aset Baru)
    2. Multi-Layer Validator (Lapisan A Deterministic Rule Guard + Lapisan B AI Critic)
    3. Lapisan C Autonomous Cross-Check Verifier (auto-triage + verifikasi silang domain independen)
    4. Routing (PASS -> Auto-Apply, QUARANTINE -> Pending Queue, REJECT -> Audit Log) + Auto Executive Brief.
    """
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    month_id, month_en = _current_month_stamps()
    tasks: List[Tuple[str, Literal["flow_override", "fund_flow"], str]] = []
    if mode in ("daily", "full"):
        tasks.append(
            (
                "BEI Foreign Flow & Indonesia Macro",
                "flow_override",
                f'("IHSG" OR "BBCA" OR "BMRI" OR "BBRI" OR "ADRO" OR "INCO") ("net buy" OR "net sell" OR "asing" OR "seluruh pasar") "{month_id}"',
            )
        )
        tasks.append(
            (
                "Global, Commodity & Crypto Flow Pulse",
                "flow_override",
                f'("gold ETF" OR "silver ETF" OR "copper" OR "QQQ" OR "TLT" OR "Bitcoin ETF" OR "Solana ETF") ("inflow" OR "outflow" OR "flows") "{month_en}"',
            )
        )
    if mode in ("weekly", "full"):
        tasks.append(
            (
                "Global Fund Flows (EPFR / Lipper / ICI)",
                "fund_flow",
                f'("Lipper" OR "EPFR" OR "BofA" OR "ICI") ("fund flows" OR "equity funds" OR "money market") "{month_en}"',
            )
        )

    auto_applied: List[Dict[str, Any]] = []
    quarantine_items: List[Dict[str, Any]] = []
    rejected_items: List[Dict[str, Any]] = []
    task_summaries: List[Dict[str, Any]] = []
    raw_asset_suggestions: List[Dict[str, Any]] = []
    applied_indonesia_macro: Optional[Dict[str, Any]] = None
    stored_flows = _recent_applied_flows(applied_records or [])
    batch_flows: List[Dict[str, Any]] = []
    skipped_duplicates = 0

    active_valid_tickers = set(VALID_UNIVERSE_SET) | {str(t).upper().strip() for t in (extra_universe_tickers or []) if t}
    dismissed_set = {str(t).upper().strip() for t in (dismissed_tickers or []) if t}

    # Pre-filter deterministik (0 token AI): berita berangka dari Berita Pasar (RSS) agar tidak terlewat
    curated_numeric_rss = select_numeric_rss_for_extractor(limit=10, topic="all")
    id_curated_rss = [x for x in curated_numeric_rss if x.get("topic") == "indonesia"][:5]
    global_curated_rss = [x for x in curated_numeric_rss if x.get("topic") != "indonesia"][:5]

    for label, target_type, query in tasks:
        task_rss = id_curated_rss if "BEI" in label or "Indonesia" in label else global_curated_rss
        try:
            ext = run_ai_extract(
                provider=provider,
                api_key=api_key,
                model=model,
                target_type=target_type,
                query=query,
                enable_web_search=enable_web_search,
                extra_universe_tickers=extra_universe_tickers,
                extra_rss_items=task_rss,
            )
        except Exception as exc:
            task_summaries.append({"task": label, "status": "ERROR", "summary": str(exc)})
            continue

        citations = ext.get("citations") or []
        ovs = ext.get("flow_overrides") or []
        ffs = ext.get("fund_flows") or []
        for sg in ext.get("suggested_bei_tickers") or []:
            raw_asset_suggestions.append(sg)

        if ext.get("indonesia_macro") and apply_indonesia_macro_fn is not None:
            id_check = validate_indonesia_macro_update(
                ext.get("indonesia_macro"), citations, stored=stored_indonesia_macro
            )
            if id_check.get("valid") and id_check.get("patch"):
                apply_indonesia_macro_fn(id_check["patch"])
                applied_indonesia_macro = id_check["patch"]

        # NEW-03: sumber dari pencarian bawaan model belum punya tanggal, jadi halamannya dibuka & dicek dulu
        citations = verify_sources(
            ovs + ffs, citations, _parse_age_days, api_key=api_key if provider == "deepseek" else ""
        )

        critic_map = run_ai_critic_audit(
            provider=provider,
            api_key=api_key,
            model=model,
            flow_overrides=ovs,
            fund_flows=ffs,
            citations=citations,
        )

        # Evaluate Flow Overrides
        for idx, ov in enumerate(ovs):
            det = validate_flow_override_deterministic(
                ov,
                citations,
                max_age_days=5,
                extra_valid_tickers=extra_universe_tickers,
            )
            crit = critic_map.get(f"ov_{idx}", {"decision": "QUARANTINE", "reason": "Tidak ada putusan AI Critic."})
            source_check = ov.pop("source_check", None)
            final_dec = _combine_decisions(det["status"], crit["decision"])
            record = {
                "id": f"ov-{run_id}-{uuid.uuid4().hex[:6]}",
                "kind": "flow_override",
                "task": label,
                "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "data": ov,
                "validation": {
                    "final_decision": final_dec,
                    "deterministic_status": det["status"],
                    "source_tier": det.get("source_tier", "UNKNOWN"),
                    "corroborating_sources": det.get("corroborating_sources", 0),
                    "unique_root_domains": det.get("unique_root_domains", 0),
                    "source_origin": det.get("source_origin", ""),
                    "best_corroboration": det.get("best_corroboration"),
                    "deterministic_reasons": det.get("reasons", []),
                    "source_check": source_check,
                    "critic_decision": crit["decision"],
                    "critic_reason": crit["reason"],
                },
            }
            if final_dec == "PASS":
                apply_override_fn(ov)
                auto_applied.append(record)
            elif final_dec == "QUARANTINE":
                quarantine_items.append(record)
            else:
                rejected_items.append(record)

        # Evaluate Global Fund Flows
        for idx, ff in enumerate(ffs):
            det = validate_fund_flow_deterministic(ff, citations, max_age_days=10)
            twin = next((f for f in batch_flows if is_duplicate_fund_flow(ff, f)), None) or next(
                (f for f in stored_flows if _provider_key(f) != _provider_key(ff) and is_duplicate_fund_flow(ff, f)), None
            )
            if twin is not None and det["status"] != "REJECT":
                det = {**det, "status": "REJECT", "reasons": [f"Duplikat: arus yang sama sudah tercatat dari {twin.get('provider')}."]}
            # NEW-08: penyedia yang sama mengulang angka tersimpan, walau nama kelas asetnya sedikit berbeda
            repeat = next(
                (f for f in stored_flows if _provider_key(f) == _provider_key(ff) and is_duplicate_fund_flow(ff, f)), None
            )
            if repeat is not None and det["status"] != "REJECT":
                if same_period(ff.get("period"), repeat.get("period")):
                    skipped_duplicates += 1
                    continue
                det = {**det, "status": "QUARANTINE", "reasons": [
                    f"Angkanya sama persis dengan data tersimpan untuk periode lain ({repeat.get('period')}) — cek dulu periodenya.",
                    *det["reasons"],
                ]}
            crit = critic_map.get(f"ff_{idx}", {"decision": "QUARANTINE", "reason": "Tidak ada putusan AI Critic."})
            source_check = ff.pop("source_check", None)
            final_dec = _combine_decisions(det["status"], crit["decision"])
            record = {
                "id": f"ff-{run_id}-{uuid.uuid4().hex[:6]}",
                "kind": "fund_flow",
                "task": label,
                "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "data": ff,
                "validation": {
                    "final_decision": final_dec,
                    "deterministic_status": det["status"],
                    "source_tier": det.get("source_tier", "UNKNOWN"),
                    "corroborating_sources": det.get("corroborating_sources", 0),
                    "unique_root_domains": det.get("unique_root_domains", 0),
                    "source_origin": det.get("source_origin", ""),
                    "best_corroboration": det.get("best_corroboration"),
                    "deterministic_reasons": det.get("reasons", []),
                    "source_check": source_check,
                    "critic_decision": crit["decision"],
                    "critic_reason": crit["reason"],
                },
            }
            if final_dec == "PASS":
                apply_fund_flow_fn(ff)
                auto_applied.append(record)
                batch_flows.append(ff)
            elif final_dec == "QUARANTINE":
                quarantine_items.append(record)
                batch_flows.append(ff)
            else:
                rejected_items.append(record)

        task_summaries.append(
            {
                "task": label,
                "status": "OK",
                "summary": ext.get("summary", ""),
                "extracted_overrides": len(ovs),
                "extracted_fund_flows": len(ffs),
                "citations_count": len(citations),
            }
        )

    # Validasi live lintas kategori (HSC Blacklist + yfinance >=60d + likuiditas per kelas aset; maks 3 saran/run)
    verified_asset_suggestions: List[Dict[str, Any]] = []
    seen_sg = set()
    for sg in raw_asset_suggestions:
        tk = normalize_asset_ticker(sg.get("ticker", ""), str(sg.get("category") or "AUTO"))
        if not tk or tk in seen_sg:
            continue
        seen_sg.add(tk)
        if not _evidence_has_number(str(sg.get("evidence_quote") or "")):
            continue
        check = validate_asset_ticker_candidate(
            sg,
            existing_tickers=active_valid_tickers,
            dismissed_tickers=dismissed_set,
            verify_live_price=True,
        )
        if check.get("valid"):
            verified_asset_suggestions.append(check)
        if len(verified_asset_suggestions) >= 3:
            break

    # Lapisan C: Autonomous Cross-Check Verifier untuk zona abu-abu (Rule QUARANTINE + Critic PASS)
    layer_c_stats = {"checked": 0, "promoted": 0, "auto_rejected": 0, "remaining": len(quarantine_items)}
    if quarantine_items:
        lc_promoted, lc_remaining, lc_rejected, layer_c_stats = run_layer_c_crosscheck(
            provider=provider,
            api_key=api_key,
            model=model,
            quarantine_items=quarantine_items,
            max_items=12,
        )
        for rec in lc_promoted:
            if rec.get("kind") == "flow_override":
                apply_override_fn(rec.get("data") or {})
            elif rec.get("kind") == "fund_flow":
                apply_fund_flow_fn(rec.get("data") or {})
            auto_applied.append(rec)
        quarantine_items = lc_remaining
        rejected_items.extend(lc_rejected)

    # Tahap 4: Rebuild snapshot deterministik terbaru (termasuk yang PASS + Layer C Promoted) & buat Executive Brief
    fresh_snapshot = snapshot_builder(base_currency=base_currency)
    brief_rss_ctx = select_rss_context_for_brief(per_topic=3, max_total=12)
    brief = run_ai_executive_brief(
        provider=provider,
        api_key=api_key,
        model=model,
        snapshot=fresh_snapshot,
        focus_note="Ringkas regime global & Indonesia hari ini, soroti perubahan dari auto-pipeline tervalidasi, sentimen/katalis berita RSS terbaru, serta poin waspada di checklist, dan prioritaskan disiplin risiko.",
        rss_headlines=brief_rss_ctx,
    )

    return {
        "run_id": run_id,
        "ran_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "provider": provider,
        "model": model,
        "base_currency": base_currency,
        "stats": {
            "auto_applied_count": len(auto_applied),
            "quarantined_count": len(quarantine_items),
            "rejected_count": len(rejected_items),
            "layer_c_checked": layer_c_stats.get("checked", 0),
            "layer_c_promoted": layer_c_stats.get("promoted", 0),
            "layer_c_rejected": layer_c_stats.get("auto_rejected", 0),
            "suggested_bei_count": len(verified_asset_suggestions),
            "skipped_duplicates": skipped_duplicates,
        },
        "task_summaries": task_summaries,
        "auto_applied": auto_applied,
        "quarantine_items": quarantine_items,
        "rejected_items": rejected_items,
        "suggested_bei_tickers": verified_asset_suggestions,
        "indonesia_macro_updated": applied_indonesia_macro,
        "latest_brief": brief,
        "fresh_snapshot": fresh_snapshot,
    }
