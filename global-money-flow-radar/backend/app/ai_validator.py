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
)
from app.radar_engine import IDX_HSC_BLACKLIST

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


def _parse_age_days(published_str: str) -> Optional[int]:
    if not published_str or published_str == "fetched":
        return 0
    s = published_str.strip()
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, (datetime.now(timezone.utc) - dt).days)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s[:10]).replace(tzinfo=timezone.utc)
        return max(0, (datetime.now(timezone.utc) - dt).days)
    except Exception:
        return None


def _evidence_has_number(quote: str) -> bool:
    return bool(_NUM_RE.search(quote or ""))


def validate_flow_override_deterministic(
    item: Dict[str, Any],
    citations: List[Dict[str, str]],
    max_age_days: int = 5,
) -> Dict[str, Any]:
    """Lapisan A: Deterministic Rule Guard untuk kandidat Flow Override ticker."""
    reasons: List[str] = []
    ticker = str(item.get("ticker", "")).upper().strip()
    status = str(item.get("flow_20d_status", "NEUTRAL")).upper().strip()
    score = float(item.get("flow_score", 50.0))
    quote = str(item.get("evidence_quote") or "").strip()
    src_url = item.get("source_url") or (citations[0]["url"] if citations else None)
    matched_cit = next((c for c in citations if c.get("url") == src_url), {})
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
    if ticker not in VALID_UNIVERSE_SET:
        return {
            "status": "REJECT",
            "source_tier": "UNKNOWN",
            "reasons": [f"{ticker} tidak berada di 24 instrumen universe utama."],
        }

    # 2. Source Trust Tier (termasuk DeepSeek Search authority >= 3)
    tier = classify_source_tier(src_url, f"{src_title} {item.get('note', '')}", authority=src_auth)
    if tier == "TIER_3":
        reasons.append("Sumber belum termasuk whitelist resmi/media finansial Tier-1/Tier-2.")

    # 3. Freshness Guard
    age_days = _parse_age_days(src_pub)
    if age_days is not None and age_days > max_age_days:
        return {
            "status": "REJECT",
            "source_tier": tier,
            "reasons": [f"Artikel terlalu lama ({age_days} hari > batas {max_age_days} hari)."],
        }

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

    # 6. Cross-source corroboration count (berapa sitasi yang menyebut ticker / kata kunci)
    base_sym = ticker.split(".")[0].split("-")[0].lower()
    corroborating = sum(
        1 for c in citations if base_sym in (str(c.get("title", "")).lower() + " " + str(c.get("url", "")).lower())
    )

    if len(reasons) >= 2:
        return {"status": "REJECT", "source_tier": tier, "corroborating_sources": corroborating, "reasons": reasons}
    if reasons or (tier != "TIER_1" and corroborating < 2):
        if not reasons:
            reasons.append(f"Sumber {tier} tunggal ({corroborating} sitasi) — perlu konfirmasi/review.")
        return {
            "status": "QUARANTINE",
            "source_tier": tier,
            "corroborating_sources": corroborating,
            "reasons": reasons,
        }
    return {
        "status": "PASS",
        "source_tier": tier,
        "corroborating_sources": corroborating,
        "reasons": [f"Lolos rule guard ({tier}, {corroborating} sitasi terkonfirmasi, angka & tanda konsisten)."],
    }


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
    matched_cit = next((c for c in citations if c.get("url") == src_url), {})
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

    # 3. Source Tier & Freshness (termasuk DeepSeek Search authority >= 3)
    tier = classify_source_tier(src_url, f"{src_title} {item.get('provider', '')}", authority=src_auth)
    if tier == "TIER_3":
        reasons.append("Sumber belum termasuk whitelist Tier-1/Tier-2.")

    age_days = _parse_age_days(src_pub)
    if age_days is not None and age_days > max_age_days:
        return {
            "status": "REJECT",
            "source_tier": tier,
            "reasons": [f"Laporan fund flow terlalu lama ({age_days} hari > batas {max_age_days} hari)."],
        }

    if not quote or not _evidence_has_number(quote):
        reasons.append("Kutipan bukti (evidence_quote) tidak memuat angka eksplisit.")

    corroborating = sum(
        1
        for c in citations
        if any(
            kw in (str(c.get("title", "")).lower())
            for kw in ("flow", "inflow", "outflow", "epfr", "lipper", "ici", "bofa", "fund")
        )
    )

    if len(reasons) >= 2:
        return {"status": "REJECT", "source_tier": tier, "corroborating_sources": corroborating, "reasons": reasons}
    if reasons or (tier != "TIER_1" and corroborating < 2):
        if not reasons:
            reasons.append(f"Sumber {tier} tunggal — masuk antrean review sebelum auto-apply.")
        return {
            "status": "QUARANTINE",
            "source_tier": tier,
            "corroborating_sources": corroborating,
            "reasons": reasons,
        }
    return {
        "status": "PASS",
        "source_tier": tier,
        "corroborating_sources": corroborating,
        "reasons": [f"Lolos rule guard ({tier}, {corroborating} sitasi terkonfirmasi, skala & tanda valid)."],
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


_OFFICIAL_EXCHANGE_WIRE_DOMAINS = (
    "euronext.com",
    "londonstockexchange.com",
    "nasdaq.com",
    "nyse.com",
    "sgx.com",
    "hkex.com.hk",
    "jpx.co.jp",
    "deutsche-boerse.com",
    "asx.com.au",
    "tmx.com",
)


def _root_domain(url: Optional[str]) -> str:
    if not url:
        return ""
    try:
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        parts = [p for p in host.split(".") if p]
        if len(parts) >= 3 and parts[-2] in ("co", "go", "or", "ac", "com", "net", "org"):
            return ".".join(parts[-3:])
        return ".".join(parts[-2:]) if len(parts) >= 2 else host
    except Exception:
        return ""


def _has_hard_integrity_error(record: Dict[str, Any]) -> Optional[str]:
    """Cek ulang pelanggaran integritas keras (HSC blacklist, skor-status bentrok, tanda +/- terbalik)."""
    kind = str(record.get("kind", "")).lower()
    data = record.get("data") or {}
    val = record.get("validation") or {}
    det_reasons = " ".join(str(r) for r in (val.get("deterministic_reasons") or [])).lower()
    for kw in ("blacklist", "inkonsistensi", "tidak memuat angka", "terlalu lama", "tidak wajar", "kosong"):
        if kw in det_reasons:
            return f"Pelanggaran integritas deterministik ({kw})."

    if kind == "flow_override":
        ticker = str(data.get("ticker", "")).upper().strip()
        if ticker in HSC_BLACKLIST_SET:
            return f"{ticker} masuk 14 HSC Blacklist."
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
    return None


def _build_crosscheck_query(record: Dict[str, Any]) -> str:
    """Bangun query pencarian pembanding yang ringkas & bisa dishare antar item serumpun."""
    kind = str(record.get("kind", "")).lower()
    data = record.get("data") or {}
    if kind == "flow_override":
        ticker = str(data.get("ticker", "")).upper().strip()
        base = ticker.split(".")[0].split("-")[0]
        if ticker.endswith(".JK"):
            return f"{base} net buy OR net sell asing BEI terbaru"
        return f"{base} ETF OR fund flows weekly inflows outflows"
    prov = str(data.get("provider", "")).lower()
    if "lseg" in prov or "lipper" in prov:
        return "LSEG Lipper global equity money market bond fund flows weekly"
    if "bofa" in prov or "epfr" in prov or "bank of america" in prov:
        return "BofA EPFR Flow Show equity money market bond gold crypto flows weekly"
    if "ici" in prov:
        return "ICI mutual fund ETF weekly flows money market"
    if "bei" in prov or "idx" in prov:
        return "BEI IHSG net foreign buy sell mingguan terbaru"
    asset = str(data.get("asset_class", "fund flows"))[:40]
    return f"{data.get('provider', '')} {asset} fund flows weekly".strip()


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
                            "domain": _root_domain(url),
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
                            "domain": _root_domain(url),
                            "tier": tier,
                            "date": str(r.get("published") or ""),
                            "snippet": str(r.get("summary") or r.get("title") or "")[:400],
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
        orig_dom = _root_domain(data.get("source_url"))
        q = query_by_id[cid]
        all_hits = search_results.get(q) or []
        indep = [h for h in all_hits if h["domain"] and h["domain"] != orig_dom][:4]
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
        "1. Putuskan `PROMOTE_PASS` JIKA: minimal 1 sumber independen TIER_1/TIER_2 mengonfirmasi angka, arah (+/-), dan periode terbaru yang sejalan "
        "(ATAU untuk fund_flow yang berasal dari wire bursa resmi seperti euronext.com/nasdaq.com/londonstockexchange.com dan tidak bertentangan dengan sumber independen).\n"
        "2. Putuskan `REJECT` JIKA: sumber independen membantah angka/arahnya, ATAU ternyata data hanya 1 hari (1D) / kumulatif YTD / proksi agregat yang tidak spesifik untuk ticker.\n"
        "3. Putuskan `KEEP_QUARANTINE` JIKA: belum ada sumber independen yang mengonfirmasi maupun membantah, namun data tampak wajar untuk dicek manual.\n"
        "Balas HANYA dalam JSON valid:\n"
        "{\n"
        '  "verdicts": [\n'
        '    {"id": "...", "decision": "PROMOTE_PASS | REJECT | KEEP_QUARANTINE", "corroborating_url": "https://... atau null", "reason": "Alasan singkat 1 kalimat Bahasa Indonesia"}\n'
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
        data = c.get("data") or {}
        orig_dom = _root_domain(data.get("source_url"))
        indep = indep_hits_by_id.get(cid) or []
        v = verdict_map.get(
            cid,
            {"decision": "KEEP_QUARANTINE", "corroborating_url": None, "reason": "Tidak ada putusan Lapisan C."},
        )
        dec = v["decision"]
        is_official_exchange_wire = c.get("kind") == "fund_flow" and any(
            orig_dom == d or orig_dom.endswith("." + d) for d in _OFFICIAL_EXCHANGE_WIRE_DOMAINS
        )

        # Safety Guard: PROMOTE_PASS wajib punya bukti sumber independen TIER_1/TIER_2 (atau official exchange wire untuk fund_flow)
        if dec == "PROMOTE_PASS" and (len(indep) >= 1 or is_official_exchange_wire):
            corrob_url = v.get("corroborating_url") or (indep[0]["url"] if indep else data.get("source_url"))
            val["final_decision"] = "PASS"
            val["layer_c_decision"] = "PROMOTE_PASS"
            val["layer_c_reason"] = v["reason"]
            val["layer_c_corroborating_url"] = corrob_url
            val["corroborating_sources"] = max(int(val.get("corroborating_sources") or 0), len(indep) + 1)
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
                else "Belum ditemukan sumber independen TIER_1/TIER_2 untuk promosi otomatis — tetap di karantina."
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


def run_validated_auto_pipeline(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    base_currency: Literal["IDR", "USD"],
    snapshot_builder,
    apply_override_fn,
    apply_fund_flow_fn,
    mode: Literal["daily", "weekly", "full"] = "full",
    enable_web_search: bool = True,
) -> Dict[str, Any]:
    """
    Menjalankan pipeline otomatis 3 lapis:
    1. Collector + AI Extractor (BEI Foreign Flow &/atau Global EPFR/Lipper/ICI)
    2. Multi-Layer Validator (Lapisan A Deterministic Rule Guard + Lapisan B AI Critic)
    3. Lapisan C Autonomous Cross-Check Verifier (auto-triage + verifikasi silang domain independen)
    4. Routing (PASS -> Auto-Apply, QUARANTINE -> Pending Queue, REJECT -> Audit Log) + Auto Executive Brief.
    """
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tasks: List[Tuple[str, Literal["flow_override", "fund_flow"], str]] = []
    if mode in ("daily", "full"):
        tasks.append(
            (
                "BEI Foreign Flow & Indonesia Macro",
                "flow_override",
                '("BBCA" OR "BMRI" OR "BBRI" OR "ADRO" OR "INCO") ("net buy" OR "net sell" OR "asing")',
            )
        )
    if mode in ("weekly", "full"):
        tasks.append(
            (
                "Global Fund Flows (EPFR / Lipper / ICI)",
                "fund_flow",
                '("Lipper" OR "EPFR" OR "BofA" OR "ICI") ("fund flows" OR "equity funds" OR "money market")',
            )
        )

    auto_applied: List[Dict[str, Any]] = []
    quarantine_items: List[Dict[str, Any]] = []
    rejected_items: List[Dict[str, Any]] = []
    task_summaries: List[Dict[str, Any]] = []

    for label, target_type, query in tasks:
        try:
            ext = run_ai_extract(
                provider=provider,
                api_key=api_key,
                model=model,
                target_type=target_type,
                query=query,
                enable_web_search=enable_web_search,
            )
        except Exception as exc:
            task_summaries.append({"task": label, "status": "ERROR", "summary": str(exc)})
            continue

        citations = ext.get("citations") or []
        ovs = ext.get("flow_overrides") or []
        ffs = ext.get("fund_flows") or []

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
            det = validate_flow_override_deterministic(ov, citations, max_age_days=5)
            crit = critic_map.get(f"ov_{idx}", {"decision": "QUARANTINE", "reason": "Tidak ada putusan AI Critic."})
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
                    "deterministic_reasons": det.get("reasons", []),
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
            crit = critic_map.get(f"ff_{idx}", {"decision": "QUARANTINE", "reason": "Tidak ada putusan AI Critic."})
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
                    "deterministic_reasons": det.get("reasons", []),
                    "critic_decision": crit["decision"],
                    "critic_reason": crit["reason"],
                },
            }
            if final_dec == "PASS":
                apply_fund_flow_fn(ff)
                auto_applied.append(record)
            elif final_dec == "QUARANTINE":
                quarantine_items.append(record)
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
    brief = run_ai_executive_brief(
        provider=provider,
        api_key=api_key,
        model=model,
        snapshot=fresh_snapshot,
        focus_note="Ringkas regime global & Indonesia hari ini, soroti perubahan dari auto-pipeline tervalidasi, dan prioritaskan disiplin risiko.",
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
        },
        "task_summaries": task_summaries,
        "auto_applied": auto_applied,
        "quarantine_items": quarantine_items,
        "rejected_items": rejected_items,
        "latest_brief": brief,
    }
