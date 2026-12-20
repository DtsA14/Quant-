from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import urlparse

from app.ai_assistant import (
    UNIVERSE_TICKERS,
    _call_llm_provider,
    _extract_json_block,
    run_ai_executive_brief,
    run_ai_extract,
)
from app.radar_engine import IDX_HSC_BLACKLIST

HSC_BLACKLIST_SET = {x["ticker"].upper() for x in IDX_HSC_BLACKLIST}
VALID_UNIVERSE_SET = set(UNIVERSE_TICKERS)

# Sumber Primer Resmi (Tier 1) & Media Finansial Kredibel (Tier 2)
TIER_1_DOMAINS = (
    "federalreserve.gov",
    "home.treasury.gov",
    "newyorkfed.org",
    "financialresearch.gov",
    "cftc.gov",
    "ici.org",
    "bi.go.id",
    "djppr.kemenkeu.go.id",
    "kemenkeu.go.id",
    "idx.co.id",
    "ksei.co.id",
    "gold.org",
    "msci.com",
    "ftserussell.com",
    "bis.org",
    "imf.org",
)

TIER_2_DOMAINS = (
    "reuters.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "cnbc.com",
    "cnbcindonesia.com",
    "kontan.co.id",
    "bisnis.com",
    "investor.id",
    "bloombergtechnoz.com",
    "finance.yahoo.com",
    "yahoo.com",
    "kitco.com",
    "investing.com",
    "marketwatch.com",
    "barrons.com",
    "coindesk.com",
    "theblock.co",
    "katadata.co.id",
    "idnfinancials.com",
    "bareksa.com",
    "liputan6.com",
    "detik.com",
    "kompas.com",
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
    "kitco",
    "investing.com",
    "marketwatch",
    "coindesk",
    "katadata",
    "idnfinancials",
    "bank indonesia",
    "federal reserve",
    "ici",
    "bofa",
    "lipper",
    "lseg",
    "epfr",
)

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def classify_source_tier(url: Optional[str], title_or_source: str = "") -> str:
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
    src_title = next((c.get("title", "") for c in citations if c.get("url") == src_url), "")
    src_pub = next((c.get("published", "") for c in citations if c.get("url") == src_url), "")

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

    # 2. Source Trust Tier
    tier = classify_source_tier(src_url, f"{src_title} {item.get('note', '')}")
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

    # 4. Sign & Score Consistency Guard
    if status == "POSITIVE" and score < 55.0:
        reasons.append(f"Inkonsistensi: status POSITIVE tapi flow_score {score} (<55).")
    elif status == "NEGATIVE" and score > 45.0:
        reasons.append(f"Inkonsistensi: status NEGATIVE tapi flow_score {score} (>45).")

    # 5. Evidence Quote Guard (wajib ada kutipan angka nyata)
    if not quote or not _evidence_has_number(quote):
        reasons.append("Kutipan bukti (evidence_quote) tidak memuat angka eksplisit.")

    # 6. Cross-source corroboration count (berapa sitasi yang menyebut ticker / kata kunci)
    base_sym = ticker.split(".")[0].split("-")[0].lower()
    corroborating = sum(
        1 for c in citations if base_sym in (c.get("title", "").lower() + " " + c.get("url", "").lower())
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
    citations: List[Dict[str, str]],
    max_age_days: int = 10,
) -> Dict[str, Any]:
    """Lapisan A: Deterministic Rule Guard untuk kandidat Global Fund Flow (EPFR/Lipper/ICI)."""
    reasons: List[str] = []
    net_b = float(item.get("net_flow_usd_b", 0.0))
    stock_t = item.get("stock_usd_t")
    quote = str(item.get("evidence_quote") or "").strip()
    src_url = item.get("source_url") or (citations[0]["url"] if citations else None)
    src_title = next((c.get("title", "") for c in citations if c.get("url") == src_url), "")
    src_pub = next((c.get("published", "") for c in citations if c.get("url") == src_url), "")

    # 1. Magnitude Sanity Guard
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

    # 2. Source Tier & Freshness
    tier = classify_source_tier(src_url, f"{src_title} {item.get('provider', '')}")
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
            kw in (c.get("title", "").lower())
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
        "reasons": [f"Lolos rule guard ({tier}, {corroborating} sitasi terkonfirmasi, skala nominal valid)."],
    }


def run_ai_critic_audit(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    flow_overrides: List[Dict[str, Any]],
    fund_flows: List[Dict[str, Any]],
    citations: List[Dict[str, str]],
) -> Dict[str, Dict[str, Any]]:
    """
    Lapisan B: AI Skeptical Critic (Second-Pass Auditor).
    Mengecek kesalahan umum ekstraksi LLM: salah Stock vs Flow, salah 1D vs YTD, salah satuan Miliar vs Triliun.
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
        "Tugasmu memeriksa kandidat ekstraksi data pasar berikut dan mencegah data palsu/salah tafsir masuk ke sistem.\n"
        "Cek 4 hal ketat:\n"
        "1. Apakah evidence_quote benar-benar mendukung angka & arah (POSITIVE/NEGATIVE) yang diekstrak?\n"
        "2. Apakah tidak tertukar antara STOCK (saldo kumulatif) vs FLOW (arus harian/mingguan)?\n"
        "3. Apakah tidak tertukar antara horizon 1D/5D/20D vs YTD (misal net buy 1 hari tidak otomatis membuat 20D POSITIVE jika tren masih outflow)?\n"
        "4. Apakah satuan akurat (USD Billion vs Million; IDR Miliar vs Triliun)?\n"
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
    """Gabungan konservatif: keduanya harus PASS untuk Auto-Apply; salah satu REJECT -> REJECT; sisanya QUARANTINE."""
    if det_status == "REJECT" or critic_decision == "REJECT":
        return "REJECT"
    if det_status == "PASS" and critic_decision == "PASS":
        return "PASS"
    return "QUARANTINE"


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
    Menjalankan pipeline otomatis 3 tahap:
    1. Collector + AI Extractor (BEI Foreign Flow &/atau Global EPFR/Lipper/ICI)
    2. Multi-Layer Validator (Lapisan A Deterministic Rule Guard + Lapisan B AI Critic)
    3. Routing (PASS -> Auto-Apply, QUARANTINE -> Pending Queue, REJECT -> Audit Log) + Auto Executive Brief.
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

    # Tahap 3: Rebuild snapshot deterministik terbaru (termasuk yang PASS auto-apply) & buat Executive Brief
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
        },
        "task_summaries": task_summaries,
        "auto_applied": auto_applied,
        "quarantine_items": quarantine_items,
        "rejected_items": rejected_items,
        "latest_brief": brief,
    }
