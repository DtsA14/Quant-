from __future__ import annotations

import ipaddress
import json
import re
import socket
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import quote_plus, urlparse

from app.radar_engine import IDX_HSC_BLACKLIST, INSTRUMENT_UNIVERSE

try:
    import requests
except ImportError:
    requests = None

UNIVERSE_TICKERS = [m["ticker"] for m in INSTRUMENT_UNIVERSE]

PUBLIC_RSS_FEEDS: List[Dict[str, str]] = [
    # GLOBAL: Fed, UST/TLT, EPFR/Lipper, Europe(VGK), Korea(EWY), Taiwan(EWT), China(MCHI), Nasdaq/Semis(QQQ/MU)
    {
        "topic": "global",
        "source": "Federal Reserve",
        "url": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    },
    {
        "topic": "global",
        "source": "Global Flows & Bonds",
        "url": "https://news.google.com/rss/search?q=EPFR+OR+Lipper+%22fund+flows%22+OR+%22Treasury+yield%22+OR+TLT+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
    {
        "topic": "global",
        "source": "Global Equity & Tech",
        "url": "https://news.google.com/rss/search?q=QQQ+OR+Micron+OR+VGK+OR+%22Europe+stocks%22+OR+%22Korea+stocks%22+OR+%22Taiwan+stocks%22+OR+%22China+ETF%22+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
    # INDONESIA: IHSG, BI Rate, MSCI, SBN/FR0103, Big 4 Banks, & IDX Commodities (ADRO/AADI/INCO/ANTM/PTBA/TINS/MDKA/MEDC)
    {
        "topic": "indonesia",
        "source": "BEI, BI & SBN",
        "url": "https://news.google.com/rss/search?q=IHSG+%22net+buy%22+OR+%22net+sell%22+OR+%22MSCI+Indonesia%22+OR+%22BI+Rate%22+OR+SBN+OR+FR0103+when:5d&hl=id&gl=ID&ceid=ID:id",
    },
    {
        "topic": "indonesia",
        "source": "Emiten BEI Radar",
        "url": "https://news.google.com/rss/search?q=BBCA+OR+BMRI+OR+BBRI+OR+BBNI+OR+ADRO+OR+AADI+OR+INCO+OR+ANTM+OR+PTBA+OR+TINS+OR+MDKA+OR+MEDC+saham+when:5d&hl=id&gl=ID&ceid=ID:id",
    },
    # COMMODITIES: Gold(GLD), Silver(SLV), Copper(COPX), Oil/Energy(XLE), Nickel/Coal/Tin, CFTC
    {
        "topic": "commodities",
        "source": "Gold, Silver & Copper",
        "url": "https://news.google.com/rss/search?q=%22gold+ETF%22+OR+%22silver+price%22+OR+SLV+OR+%22copper+inventory%22+OR+%22CFTC+positioning%22+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
    {
        "topic": "commodities",
        "source": "Oil, Nickel & Coal",
        "url": "https://news.google.com/rss/search?q=%22crude+oil%22+OR+%22XLE%22+OR+%22nickel+price%22+OR+%22thermal+coal%22+OR+%22tin+price%22+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
    # CRYPTO: BTC, ETH, SOL, ALGO, NEAR, ETF Flows, Stablecoin supply
    {
        "topic": "crypto",
        "source": "Crypto ETF & Stablecoins",
        "url": "https://news.google.com/rss/search?q=%22bitcoin+ETF+flows%22+OR+%22ethereum+ETF%22+OR+%22stablecoin+supply%22+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
    {
        "topic": "crypto",
        "source": "Altcoins & SOL/NEAR/ALGO",
        "url": "https://news.google.com/rss/search?q=Solana+OR+Ethereum+OR+Algorand+OR+%22NEAR+Protocol%22+crypto+market+when:5d&hl=en-US&gl=US&ceid=US:en",
    },
]

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"\s+")


def _strip_html(raw: str, max_chars: int = 5000) -> str:
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw or "")
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = unescape(cleaned)
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned[:max_chars]


def _parse_pub_timestamp(raw_pub: str) -> float:
    """Mengubah pubDate RSS (RFC 2822) atau Atom ISO-8601 menjadi epoch UTC untuk sorting terbaru-dulu."""
    if not raw_pub:
        return 0.0
    try:
        dt = parsedate_to_datetime(raw_pub)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(raw_pub.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _is_safe_public_url(url: str) -> bool:
    """SSRF guard: hanya izinkan URL publik http/https yang tidak mengarah ke IP privat/loopback/metadata."""
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".internal") or host.endswith(".local"):
            return False
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False
        return True
    except Exception:
        return False


def _parse_rss_xml(xml_text: str, source: str, topic: str, limit: int = 6) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
        # RSS 2.0 <item> or Atom <entry>
        nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        for node in nodes[: max(limit * 2, 12)]:
            title = (
                node.findtext("title")
                or node.findtext("{http://www.w3.org/2005/Atom}title")
                or ""
            ).strip()
            link = (node.findtext("link") or "").strip()
            if not link:
                link_el = node.find("{http://www.w3.org/2005/Atom}link")
                if link_el is not None:
                    link = (link_el.attrib.get("href") or "").strip()
            pub = (
                node.findtext("pubDate")
                or node.findtext("{http://www.w3.org/2005/Atom}updated")
                or node.findtext("{http://www.w3.org/2005/Atom}published")
                or ""
            ).strip()
            desc = (
                node.findtext("description")
                or node.findtext("{http://www.w3.org/2005/Atom}summary")
                or ""
            )
            src_el = node.find("source")
            src_name = (src_el.text.strip() if (src_el is not None and src_el.text) else source)
            if title and link:
                items.append(
                    {
                        "title": unescape(title),
                        "link": link,
                        "published": pub[:32],
                        "_ts": _parse_pub_timestamp(pub),
                        "source": src_name,
                        "topic": topic,
                        "snippet": _strip_html(desc, max_chars=260),
                    }
                )
        items.sort(key=lambda x: x.get("_ts", 0.0), reverse=True)
    except Exception:
        return items[:limit]
    return items[:limit]


def fetch_public_news_feed(topic: str = "all", query: Optional[str] = None, limit_per_feed: int = 5) -> List[Dict[str, str]]:
    """Menarik feed berita makro, arus dana global, komoditas, kripto, & BEI dari RSS publik gratis, urut terbaru dulu."""
    if requests is None:
        return []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.3)"}

    if query and query.strip():
        q_enc = quote_plus(f"{query.strip()} when:14d")
        feeds = [
            {
                "topic": "search",
                "source": "Web News Search",
                "url": f"https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en",
            },
            {
                "topic": "search",
                "source": "Berita ID",
                "url": f"https://news.google.com/rss/search?q={q_enc}&hl=id&gl=ID&ceid=ID:id",
            },
        ]
    else:
        t = (topic or "all").lower()
        feeds = PUBLIC_RSS_FEEDS if t == "all" else [f for f in PUBLIC_RSS_FEEDS if f["topic"] == t]

    def _pull(feed: Dict[str, str]) -> List[Dict[str, Any]]:
        try:
            resp = requests.get(feed["url"], headers=headers, timeout=8)
            if not resp.ok:
                return []
            return _parse_rss_xml(resp.text, feed["source"], feed["topic"], limit=limit_per_feed)
        except Exception:
            return []

    raw_out: List[Dict[str, Any]] = []
    seen_titles = set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for batch in pool.map(_pull, feeds):
            for it in batch:
                key = it["title"].lower()[:70]
                if key not in seen_titles:
                    seen_titles.add(key)
                    raw_out.append(it)

    # Urutkan ketat berdasarkan waktu terbit terbaru (newest-first)
    raw_out.sort(key=lambda x: x.get("_ts", 0.0), reverse=True)
    out: List[Dict[str, str]] = []
    for it in raw_out:
        out.append(
            {
                "title": str(it["title"]),
                "link": str(it["link"]),
                "published": str(it["published"]),
                "source": str(it["source"]),
                "topic": str(it["topic"]),
                "snippet": str(it["snippet"]),
            }
        )
    return out


_RSS_NUMERIC_RE = re.compile(r"\d")
_RSS_FLOW_KEYWORDS = (
    "net buy",
    "net sell",
    "inflow",
    "outflow",
    "fund flow",
    "flows",
    "asing",
    "etf",
    "epfr",
    "lipper",
    "ici",
    "cftc",
    "sbn",
    "fr0103",
    "yield",
    "treasury",
    "bi rate",
    "bi-rate",
    "federal reserve",
    "fomc",
    "triliun",
    "miliar",
    "billion",
    "million",
    "ihsg",
    "bbca",
    "bmri",
    "bbri",
    "bbni",
    "adro",
    "inco",
    "antm",
    "ptba",
    "tins",
    "mdka",
    "medc",
    "gold",
    "silver",
    "copper",
    "oil",
    "nickel",
    "coal",
    "bitcoin",
    "ethereum",
    "solana",
    "stablecoin",
)


def select_numeric_rss_for_extractor(limit: int = 10, topic: str = "all") -> List[Dict[str, str]]:
    """
    Pre-filter deterministik (0 token AI) untuk menyaring berita dari Berita Pasar (RSS)
    yang memuat angka + kata kunci arus dana / katalis terukur agar pasti ikut diproses Extractor 08:00 WIB.
    """
    try:
        items = fetch_public_news_feed(topic=topic, limit_per_feed=5)
    except Exception:
        return []
    picked: List[Dict[str, str]] = []
    for it in items:
        blob = f"{it.get('title', '')} {it.get('snippet', '')}"
        low = blob.lower()
        if not _RSS_NUMERIC_RE.search(blob):
            continue
        if any(kw in low for kw in _RSS_FLOW_KEYWORDS):
            picked.append(it)
            if len(picked) >= limit:
                break
    return picked


def select_rss_context_for_brief(per_topic: int = 3, max_total: int = 12) -> List[Dict[str, str]]:
    """
    Pre-filter deterministik (0 token AI) untuk AI Executive Brief:
    mengambil maks. 3 headline terbaru per kategori (Global, Indonesia, Komoditas, Kripto; maks 12 total)
    sebagai konteks sentimen, isu makro, & katalis pasar (~750 token).
    """
    try:
        items = fetch_public_news_feed(topic="all", limit_per_feed=4)
    except Exception:
        return []
    counts: Dict[str, int] = {}
    selected: List[Dict[str, str]] = []
    for it in items:
        t = str(it.get("topic") or "global").lower()
        if counts.get(t, 0) >= per_topic:
            continue
        counts[t] = counts.get(t, 0) + 1
        selected.append(
            {
                "topic": t,
                "source": str(it.get("source") or "RSS")[:40],
                "published": str(it.get("published") or "")[:28],
                "title": str(it.get("title") or "")[:140],
                "snippet": str(it.get("snippet") or "")[:140],
            }
        )
        if len(selected) >= max_total:
            break
    return selected


def fetch_public_url_text(url: str, max_chars: int = 6000) -> Dict[str, str]:
    """Mengambil konten teks bersih dari URL publik (dilengkapi SSRF guard)."""
    if requests is None:
        return {"url": url, "error": "requests tidak tersedia", "text": ""}
    if not _is_safe_public_url(url):
        return {"url": url, "error": "URL ditolak (harus http/https publik, non-privat).", "text": ""}
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.2)"},
            timeout=10,
        )
        resp.raise_for_status()
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text" not in ctype and "json" not in ctype and "xml" not in ctype:
            return {"url": url, "error": f"Tipe konten tidak didukung ({ctype})", "text": ""}
        return {"url": url, "text": _strip_html(resp.text, max_chars=max_chars)}
    except Exception as exc:
        return {"url": url, "error": str(exc), "text": ""}


def _extract_json_block(content: str) -> Dict[str, Any]:
    raw = (content or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except Exception:
                pass
    return {"raw_text": raw}


def _deepseek_tools_search(api_key: str, query: str, count: int = 6) -> List[Dict[str, Any]]:
    """Memanggil DeepSeek Search API resmi (/v1/tools/search) dengan need_content=True."""
    if requests is None or not api_key or not query.strip():
        return []
    try:
        resp = requests.post(
            "https://api.deepseek.com/v1/tools/search",
            headers={"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"},
            json={"query": query.strip()[:400], "count": count, "need_content": True},
            timeout=25,
        )
        if not resp.ok:
            return []
        return resp.json().get("results") or []
    except Exception:
        return []


def _deepseek_tools_fetch(api_key: str, url: str) -> Optional[Dict[str, str]]:
    """Memanggil DeepSeek Fetch API resmi (/v1/tools/fetch) untuk mengambil halaman publik dalam Markdown bersih."""
    if requests is None or not api_key or not _is_safe_public_url(url):
        return None
    try:
        resp = requests.post(
            "https://api.deepseek.com/v1/tools/fetch",
            headers={"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"},
            json={"url": url.strip()},
            timeout=25,
        )
        if not resp.ok:
            return None
        data = resp.json()
        content = (data.get("content") or "").strip()
        if not content:
            return None
        return {"url": url, "title": str(data.get("title") or url), "text": content[:7000]}
    except Exception:
        return None


def _call_llm_provider(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    enable_web_search: bool = False,
    expect_json: bool = True,
) -> Dict[str, Any]:
    """
    Memanggil DeepSeek Direct API atau OpenRouter secara stateless (key hanya dipakai di request ini,
    tidak pernah disimpan di disk, log, atau env server).
    """
    if requests is None:
        raise RuntimeError("Library requests tidak tersedia di server.")
    if not api_key or len(api_key.strip()) < 8:
        raise ValueError("API key tidak valid atau kosong. Masukkan API key di panel AI (BYOK).")

    key = api_key.strip()

    if provider == "deepseek":
        chosen_model = (model or "deepseek-flash").strip()
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        # Resmi DeepSeek Docs: deepseek-flash menggunakan tool `deepseek_web_search` & `deepseek_read_url`
        # pada endpoint https://api.deepseek.com/responses (server-side, tanpa biaya per-call!).
        web_research_notes = ""
        used_responses_web = False
        if enable_web_search:
            try:
                tools = (
                    [{"type": "web_search"}]
                    if "v4-pro" in chosen_model
                    else [{"type": "deepseek_web_search"}, {"type": "deepseek_read_url"}]
                )
                r_resp = requests.post(
                    "https://api.deepseek.com/responses",
                    headers=headers,
                    json={
                        "model": chosen_model,
                        "instructions": system_prompt,
                        "input": user_prompt,
                        "tools": tools,
                    },
                    timeout=75,
                )
                if r_resp.ok:
                    data = r_resp.json()
                    used_responses_web = True
                    msg_parts: List[str] = []
                    all_parts: List[str] = []
                    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
                        msg_parts.append(data["output_text"].strip())
                    for item in data.get("output") or []:
                        item_type = str(item.get("type") or "").lower()
                        for c in item.get("content") or []:
                            if isinstance(c, dict) and c.get("text"):
                                txt = str(c["text"]).strip()
                                if not txt:
                                    continue
                                all_parts.append(txt)
                                if item_type == "message" or item_type == "":
                                    msg_parts.append(txt)
                    candidate = "\n".join(msg_parts).strip() or "\n".join(all_parts).strip()
                    if candidate:
                        if not expect_json:
                            return {
                                "provider": "deepseek",
                                "model": chosen_model,
                                "used_native_web_search": True,
                                "content": candidate,
                                "usage": data.get("usage"),
                            }
                        parsed_check = _extract_json_block(candidate)
                        if isinstance(parsed_check, dict) and "raw_text" not in parsed_check:
                            return {
                                "provider": "deepseek",
                                "model": chosen_model,
                                "used_native_web_search": True,
                                "content": candidate,
                                "usage": data.get("usage"),
                            }
                        # Tool loop stopped early (e.g. narration/thinking without JSON):
                        # preserve all gathered notes for guaranteed 1-turn JSON finalization below!
                        web_research_notes = ("\n".join(all_parts).strip() or candidate)[:7500]
            except Exception:
                pass

        final_user_prompt = user_prompt
        if web_research_notes:
            final_user_prompt = (
                f"{user_prompt}\n\n"
                "[CATATAN RISET WEB YANG SUDAH TERKUMPUL — JANGAN MELAKUKAN PENCARIAN LAGI; "
                "LANGSUNG RANGKUM FAKTA BERANGKA DI ATAS DAN DI BAWAH KE JSON FINAL YANG VALID]\n"
                f"{web_research_notes}"
            )

        payload: Dict[str, Any] = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": final_user_prompt},
            ],
            "temperature": 0.15,
        }
        if expect_json:
            payload["response_format"] = {"type": "json_object"}

        resp = requests.post(
            "https://api.deepseek.com/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=55,
        )
        if not resp.ok:
            err_body = resp.text[:400]
            raise RuntimeError(f"DeepSeek API error ({resp.status_code}): {err_body}")
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return {
            "provider": "deepseek",
            "model": data.get("model", chosen_model),
            "used_native_web_search": used_responses_web,
            "content": content,
            "usage": data.get("usage"),
        }

    # OpenRouter
    chosen_model = (model or "deepseek/deepseek-chat-v3-0324").strip()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://money-flow-radar.cloud.run",
        "X-Title": "Global Money Flow Radar",
    }
    payload = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.15,
    }
    if enable_web_search:
        payload["plugins"] = [{"id": "web", "max_results": 5}]
    if expect_json:
        payload["response_format"] = {"type": "json_object"}

    resp = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=55,
    )
    if not resp.ok and expect_json and resp.status_code == 400:
        payload.pop("response_format", None)
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=55,
        )
    if not resp.ok:
        raise RuntimeError(f"OpenRouter API error ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return {
        "provider": "openrouter",
        "model": data.get("model", chosen_model),
        "used_native_web_search": enable_web_search,
        "content": content,
        "usage": data.get("usage"),
    }


def run_ai_extract(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    target_type: Literal["both", "flow_override", "fund_flow"] = "both",
    text: Optional[str] = None,
    query: Optional[str] = None,
    urls: Optional[List[str]] = None,
    enable_web_search: bool = False,
    extra_universe_tickers: Optional[List[str]] = None,
    extra_rss_items: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    AI News & Research Extractor:
    Mengumpulkan konteks dari teks/URL/RSS search/curated numeric RSS/native web search, lalu mengekstrak angka arus dana
    terstruktur dengan kutipan bukti (evidence_quote) + saran aset baru lintas kategori.
    """
    active_universe_tickers = list(dict.fromkeys(list(UNIVERSE_TICKERS) + [str(t).upper().strip() for t in (extra_universe_tickers or []) if t]))
    hsc_blacklist_tickers = {x["ticker"].upper() for x in IDX_HSC_BLACKLIST}
    gathered_blocks: List[str] = []
    citations: List[Dict[str, str]] = []

    if text and text.strip():
        gathered_blocks.append(f"[USER PROVIDED TEXT]\n{text.strip()[:12000]}")

    for raw_url in (urls or [])[:3]:
        u = raw_url.strip()
        if not u:
            continue
        fetched = _deepseek_tools_fetch(api_key, u) if provider == "deepseek" else None
        if not fetched:
            fetched = fetch_public_url_text(u, max_chars=5000)
        if fetched.get("text"):
            gathered_blocks.append(f"[FETCHED URL: {u}]\n{fetched['text']}")
            citations.append({"title": fetched.get("title") or u, "url": u, "published": "fetched", "excerpt": str(fetched["text"])[:600]})
        elif fetched.get("error"):
            gathered_blocks.append(f"[URL FETCH WARNING: {u}] {fetched['error']}")

    if query and query.strip():
        # 1. DeepSeek Search API resmi (/v1/tools/search dengan need_content=True) — langsung dapat teks penuh & authority score!
        if provider == "deepseek" and enable_web_search:
            ds_hits = _deepseek_tools_search(api_key, query.strip(), count=6)
            if ds_hits:
                blocks = []
                for h in ds_hits[:6]:
                    title = str(h.get("title") or "")
                    url = str(h.get("url") or "")
                    pub = str(h.get("date") or "recent")[:32]
                    site = str(h.get("site_name") or "")
                    auth = int(h.get("authority", -1)) if h.get("authority") is not None else -1
                    body = str(h.get("content") or h.get("summary") or h.get("snippet") or "")[:2400]
                    if title and url:
                        blocks.append(
                            f"- ({pub}) [{site or 'Web'} | authority:{auth}] {title}\n  URL: {url}\n  EXCERPT: {body}"
                        )
                        citations.append(
                            {
                                "title": f"{title} - {site}" if site else title,
                                "url": url,
                                "published": pub,
                                "authority": auth,
                                "excerpt": body[:600],
                            }
                        )
                if blocks:
                    gathered_blocks.append(f"[DEEPSEEK LIVE SEARCH RESULTS FOR: {query.strip()}]\n" + "\n\n".join(blocks))

        # 2. Backup/corroboration dari Google News RSS publik gratis
        rss_hits = fetch_public_news_feed(query=query.strip(), limit_per_feed=5)
        if rss_hits:
            lines = []
            seen_urls = {c["url"] for c in citations}
            for h in rss_hits[:8]:
                lines.append(f"- ({h['published']}) [{h['source']}] {h['title']} | {h['snippet']} | URL: {h['link']}")
                if h["link"] not in seen_urls:
                    citations.append({"title": h["title"], "url": h["link"], "published": h["published"], "authority": -1, "excerpt": h["snippet"]})
                    seen_urls.add(h["link"])
            gathered_blocks.append(f"[LIVE PUBLIC NEWS RSS FOR: {query.strip()}]\n" + "\n".join(lines))

    # 3. Berita RSS berangka pilihan dari menu Berita Pasar (RSS) agar berita penting tidak terlewat
    if extra_rss_items:
        curated_lines = []
        seen_urls = {c["url"] for c in citations}
        for h in extra_rss_items[:8]:
            link = str(h.get("link") or "")
            title = str(h.get("title") or "")
            if not title or not link:
                continue
            curated_lines.append(
                f"- ({h.get('published', '')}) [{h.get('source', 'RSS')}] {title} | {h.get('snippet', '')} | URL: {link}"
            )
            if link not in seen_urls:
                citations.append({"title": title, "url": link, "published": str(h.get("published", "")), "authority": -1, "excerpt": str(h.get("snippet") or "")})
                seen_urls.add(link)
        if curated_lines:
            gathered_blocks.append("[CURATED NUMERIC RSS FEED FROM MARKET NEWS]\n" + "\n".join(curated_lines))

    if not gathered_blocks and not enable_web_search:
        raise ValueError("Masukkan teks berita/riset, URL publik, atau topik pencarian terlebih dahulu.")

    system_prompt = (
        "Kamu adalah analis ekstraksi data kuantitatif pasar modal yang sangat disiplin (Zero Hallucination).\n"
        "ATURAN KETAT:\n"
        "1. HANYA ekstrak angka arus dana / kepemilikan / katalis yang benar-benar ada di sumber/web.\n"
        "2. DILARANG mengarang angka. Jika tidak ada data valid untuk flow_overrides atau fund_flows, kembalikan array kosong [].\n"
        "3. Pisahkan tegas dimensi FLOW (arus mingguan/harian) vs STOCK (saldo/kepemilikan kumulatif).\n"
        "4. HANYA EKSTRAK PERIODE TERBARU: DILARANG mengekstrak angka pembanding pekan sebelumnya atau bulan sebelumnya (mis. jika artikel 18 Des membahas pekan 16 Des lalu menyebut pekan 9 Des / 2 Des / November sebagai perbandingan, ekstrak HANYA periode 16 Des!).\n"
        "5. HORIZON BEI (1D vs 20D/YTD): Untuk flow_overrides, JANGAN menandai flow_20d_status=POSITIVE hanya dari net buy 1 hari jika tren 20D/YTD masih negatif berat (gunakan NEUTRAL atau NEGATIVE sesuai tren 20D/YTD).\n"
        "6. Ticker untuk flow_overrides WAJIB dipilih dari daftar universe aktif ini saja: "
        + ", ".join(active_universe_tickers)
        + ".\n"
        "7. SARAN ASET BARU LINTAS KATEGORI (suggested_bei_tickers): Jika berita memuat bukti kuat arus masuk/akumulasi/katalis pada aset likuid yang BELUM ada di daftar universe aktif di atas (maksimal 3 aset terkuat per run), masukkan ke `suggested_bei_tickers` dengan format ticker Yahoo Finance: "
        "BEI = `XXXX.JK` (mis. `TLKM.JK`), Global/Komoditas AS = simbol ETF/saham AS (mis. `NVDA`, `GDX`, `USO`, `EWJ`), atau Kripto Spot = `XXX-USD` (mis. `AVAX-USD`, `LINK-USD`, `XRP-USD`). "
        "Sertakan field `category` (`INDONESIA`, `GLOBAL`, `COMMODITIES`, atau `CRYPTO`). DILARANG KERAS menyarankan 14 saham HSC Blacklist: "
        + ", ".join(sorted(hsc_blacklist_tickers))
        + ".\n"
        "   SUMBER: `source_url` WAJIB URL lengkap artikel/halaman tempat angka itu tertulis, DILARANG halaman depan situs (mis. https://www.etf.com/). "
        "`evidence_quote` WAJIB disalin persis dari halaman itu dan memuat arah arusnya (net buy/net sell/inflow/outflow); untuk baris tabel, sertakan judul tabelnya dipisah ' ... '. "
        "Angka total kategori/indeks (mis. 'Nasdaq-100 funds +$40B') DILARANG dipakai untuk satu ticker ETF.\n"
        "8. EFISIENSI RISET: Jika data pada konteks di bawah sudah cukup, langsung ekstrak tanpa membuka terlalu banyak halaman. Jika butuh pencarian web tambahan, batasi maksimal 2-3 pencarian/baca URL lalu segera tutup dengan JSON final tanpa narasi pembuka atau kalimat rencana.\n"
        "9. Balas HANYA dalam JSON valid sesuai skema berikut:\n"
        "{\n"
        '  "summary": "Ringkasan faktual 2-3 kalimat bahasa Indonesia",\n'
        '  "flow_overrides": [\n'
        "    {\n"
        '      "ticker": "ADRO.JK",\n'
        '      "flow_score": 78,\n'
        '      "flow_20d_status": "POSITIVE",\n'
        '      "fundamental_score": 75,\n'
        '      "note": "Ringkasan bukti arus + periode (maks 160 karakter)",\n'
        '      "source_url": "https://...",\n'
        '      "evidence_quote": "Kutipan singkat angka dari sumber"\n'
        "    }\n"
        "  ],\n"
        '  "fund_flows": [\n'
        "    {\n"
        '      "provider": "BofA (EPFR) / LSEG (Lipper) / ICI / BEI",\n'
        '      "asset_class": "Global Equities",\n'
        '      "period": "Pekan 18 Des 2026",\n'
        '      "dimension": "FLOW",\n'
        '      "net_flow_usd_b": 12.5,\n'
        '      "stock_usd_t": null,\n'
        '      "universe_note": "Cakupan dana/metodologi",\n'
        '      "interpretation": "Interpretasi singkat",\n'
        '      "confidence": "MEDIUM",\n'
        '      "source_url": "https://...",\n'
        '      "evidence_quote": "Kutipan singkat angka dari sumber"\n'
        "    }\n"
        "  ],\n"
        '  "suggested_bei_tickers": [\n'
        "    {\n"
        '      "ticker": "TLKM.JK",\n'
        '      "name": "Telkom Indonesia Tbk",\n'
        '      "category": "INDONESIA",\n'
        '      "signal_direction": "INFLOW",\n'
        '      "reason": "Alasan singkat + nominal arus / katalis (maks 180 karakter)",\n'
        '      "source_url": "https://...",\n'
        '      "evidence_quote": "Kutipan singkat angka dari sumber"\n'
        "    }\n"
        "  ],\n"
        '  "indonesia_macro": {\n'
        '    "net_foreign_1d_idr_b": null,\n'
        '    "net_foreign_ytd_idr_t": null,\n'
        '    "net_foreign_ytd_as_of": "YYYY-MM-DD (tanggal data YTD, isi hanya jika berbeda dari as_of_date)",\n'
        '    "net_foreign_ytd_quote": "Kutipan persis angka arus asing YTD beserta keterangan pasarnya",\n'
        '    "bi_rate_pct": null,\n'
        '    "sbn_10y_yield_pct": null,\n'
        '    "fx_reserves_usd_b": null,\n'
        '    "as_of_date": "YYYY-MM-DD (tanggal sesi/rilis terbaru, isi hanya jika ada angka di sumber)",\n'
        '    "source_url": "https://...",\n'
        '    "evidence_quote": "Kutipan persis angka arus asing harian BEI (beserta keterangan pasarnya) / BI / SBN dari sumber"\n'
        "  },\n"
        '  "warnings": ["Catatan keterbatasan data jika ada"]\n'
        "}\n"
        "CATATAN `indonesia_macro`: Isi HANYA field yang benar-benar disebut eksplisit dengan angka terbaru di berita BEI/BI/Kemenkeu (isi null jika tidak disebut). Satuan WAJIB tepat: `net_foreign_1d_idr_b` dalam Miliar Rp (negatif jika net sell, mis. -238.13), `net_foreign_ytd_idr_t` dalam Triliun Rp (mis. -105.97). KEDUA angka arus asing WAJIB berbasis SELURUH PASAR (all market = reguler + negosiasi + tunai): jika sumber hanya memberi angka pasar reguler, isi null; jika sumber merinci reguler serta nego/tunai, kutip totalnya beserta rinciannya. Kutipan WAJIB memuat kata penanda pasarnya (mis. 'di seluruh pasar'). Lalu `bi_rate_pct` & `sbn_10y_yield_pct` dalam %, `fx_reserves_usd_b` dalam Miliar USD."
    )

    user_prompt = (
        f"Target ekstraksi: {target_type}\n"
        f"Topik/Fokus: {query or 'Sesuai konteks di bawah'}\n"
        f"Tanggal hari ini (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n\n"
        + ("\n\n".join(gathered_blocks) if gathered_blocks else "Gunakan web search/fetch untuk mencari data terbaru terkait topik di atas.")
    )

    llm_res = _call_llm_provider(
        provider=provider,
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        enable_web_search=enable_web_search,
        expect_json=True,
    )
    parsed = _extract_json_block(llm_res["content"])

    # Sanitasi output agar sesuai schema endpoint simpan kita
    valid_tickers = set(active_universe_tickers)
    clean_overrides: List[Dict[str, Any]] = []
    for ov in parsed.get("flow_overrides") or []:
        if not isinstance(ov, dict):
            continue
        tk = str(ov.get("ticker", "")).upper().strip()
        if tk not in valid_tickers:
            continue
        status = str(ov.get("flow_20d_status", "NEUTRAL")).upper().strip()
        if status not in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
            status = "NEUTRAL"
        try:
            fscore = max(0.0, min(100.0, float(ov.get("flow_score", 50.0))))
        except Exception:
            fscore = 50.0
        fund_raw = ov.get("fundamental_score")
        try:
            fund_val = max(0.0, min(100.0, float(fund_raw))) if fund_raw is not None else None
        except Exception:
            fund_val = None
        clean_overrides.append(
            {
                "ticker": tk,
                "flow_score": round(fscore, 1),
                "flow_20d_status": status,
                "fundamental_score": round(fund_val, 1) if fund_val is not None else None,
                "note": str(ov.get("note") or "Diekstrak via AI News Extractor")[:240],
                "source_url": str(ov.get("source_url") or (citations[0]["url"] if citations else ""))[:300] or None,
                "evidence_quote": str(ov.get("evidence_quote") or "")[:240],
            }
        )

    clean_funds: List[Dict[str, Any]] = []
    for ff in parsed.get("fund_flows") or []:
        if not isinstance(ff, dict):
            continue
        try:
            net_val = float(ff.get("net_flow_usd_b"))
        except Exception:
            continue
        dim = str(ff.get("dimension", "FLOW")).upper().strip()
        if dim not in ("FLOW", "STOCK"):
            dim = "FLOW"
        conf = str(ff.get("confidence", "MEDIUM")).upper().strip()
        if conf not in ("HIGH", "MEDIUM", "LOW"):
            conf = "MEDIUM"
        stock_raw = ff.get("stock_usd_t")
        try:
            stock_val = float(stock_raw) if stock_raw is not None else None
        except Exception:
            stock_val = None
        raw_prov = str(ff.get("provider") or "External Research")[:80]
        low_p = raw_prov.lower()
        if "bofa" in low_p or "epfr" in low_p or "bank of america" in low_p:
            norm_prov = "BofA (EPFR)"
        elif "lseg" in low_p or "lipper" in low_p:
            norm_prov = "LSEG (Lipper)"
        elif "ici" in low_p:
            norm_prov = "ICI"
        elif "bei" in low_p or "idx" in low_p:
            norm_prov = "BEI"
        else:
            norm_prov = raw_prov
        clean_funds.append(
            {
                "provider": norm_prov,
                "asset_class": str(ff.get("asset_class") or "Global Market")[:100],
                "period": str(ff.get("period") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:60],
                "dimension": dim,
                "net_flow_usd_b": round(net_val, 2),
                "stock_usd_t": round(stock_val, 3) if stock_val is not None else None,
                "universe_note": str(ff.get("universe_note") or "Diekstrak dari sumber berita/riset")[:200],
                "interpretation": str(ff.get("interpretation") or "Menunggu verifikasi analis")[:200],
                "confidence": conf,
                "source_url": str(ff.get("source_url") or (citations[0]["url"] if citations else ""))[:300] or None,
                "evidence_quote": str(ff.get("evidence_quote") or "")[:240],
            }
        )

    # Sanitasi Saran Aset Baru Lintas Kategori (BEI .JK, Global/Commodity US ETF/Stock, Crypto -USD; non-universe, non-HSC Blacklist)
    clean_suggestions: List[Dict[str, Any]] = []
    seen_sugg = set()
    for sg in parsed.get("suggested_bei_tickers") or parsed.get("suggested_tickers") or []:
        if not isinstance(sg, dict):
            continue
        raw_tk = str(sg.get("ticker", "")).upper().strip().lstrip("$")
        raw_cat = str(sg.get("category", "")).upper().strip()
        if raw_tk.endswith(".JK") and re.fullmatch(r"[A-Z]{4}\.JK", raw_tk):
            cat = "INDONESIA"
        elif raw_tk.endswith("-USD") and re.fullmatch(r"[A-Z0-9]{2,10}-USD", raw_tk):
            cat = "CRYPTO"
        elif raw_cat == "INDONESIA" and re.fullmatch(r"[A-Z]{4}", raw_tk):
            raw_tk = f"{raw_tk}.JK"
            cat = "INDONESIA"
        elif raw_cat == "CRYPTO" and re.fullmatch(r"[A-Z0-9]{2,10}", raw_tk):
            raw_tk = f"{raw_tk}-USD"
            cat = "CRYPTO"
        elif re.fullmatch(r"[A-Z]{1,5}(\.[A-Z]{1,2})?", raw_tk):
            cat = raw_cat if raw_cat in ("GLOBAL", "COMMODITIES") else "GLOBAL"
        else:
            continue
        if raw_tk in valid_tickers or raw_tk in hsc_blacklist_tickers or raw_tk in seen_sugg:
            continue
        seen_sugg.add(raw_tk)
        sig_dir = str(sg.get("signal_direction", "INFLOW")).upper().strip()
        if sig_dir not in ("INFLOW", "ACCUMULATION", "CATALYST", "OUTFLOW"):
            sig_dir = "INFLOW"
        clean_suggestions.append(
            {
                "ticker": raw_tk,
                "name": str(sg.get("name") or raw_tk)[:80],
                "category": cat,
                "signal_direction": sig_dir,
                "reason": str(sg.get("reason") or "Terdeteksi arus dana / katalis kuat dari berita pasar")[:220],
                "source_url": str(sg.get("source_url") or (citations[0]["url"] if citations else ""))[:300] or None,
                "evidence_quote": str(sg.get("evidence_quote") or "")[:240],
            }
        )
        if len(clean_suggestions) >= 3:
            break

    raw_id_macro = parsed.get("indonesia_macro")
    clean_id_macro: Optional[Dict[str, Any]] = None
    if isinstance(raw_id_macro, dict):
        has_any_metric = any(
            raw_id_macro.get(k) is not None and raw_id_macro.get(k) != ""
            for k in ("net_foreign_1d_idr_b", "net_foreign_ytd_idr_t", "bi_rate_pct", "sbn_10y_yield_pct", "fx_reserves_usd_b")
        )
        if has_any_metric:
            clean_id_macro = {
                "net_foreign_1d_idr_b": raw_id_macro.get("net_foreign_1d_idr_b"),
                "net_foreign_ytd_idr_t": raw_id_macro.get("net_foreign_ytd_idr_t"),
                "net_foreign_ytd_as_of": str(raw_id_macro.get("net_foreign_ytd_as_of") or "")[:10],
                "net_foreign_ytd_quote": str(raw_id_macro.get("net_foreign_ytd_quote") or "")[:400],
                "bi_rate_pct": raw_id_macro.get("bi_rate_pct"),
                "sbn_10y_yield_pct": raw_id_macro.get("sbn_10y_yield_pct"),
                "fx_reserves_usd_b": raw_id_macro.get("fx_reserves_usd_b"),
                "as_of_date": str(raw_id_macro.get("as_of_date") or "")[:10],
                "source_url": str(raw_id_macro.get("source_url") or (citations[0]["url"] if citations else ""))[:300] or None,
                "evidence_quote": str(raw_id_macro.get("evidence_quote") or "")[:400],
            }

    return {
        "provider": llm_res["provider"],
        "model": llm_res["model"],
        "used_native_web_search": llm_res["used_native_web_search"],
        "summary": str(parsed.get("summary") or parsed.get("raw_text") or "Ekstraksi selesai."),
        "flow_overrides": clean_overrides,
        "fund_flows": clean_funds,
        "suggested_bei_tickers": clean_suggestions,
        "indonesia_macro": clean_id_macro,
        "warnings": parsed.get("warnings") if isinstance(parsed.get("warnings"), list) else [],
        "citations": citations[:10],
        "usage": llm_res.get("usage"),
    }


def _compact_snapshot_for_brief(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Menyaring payload snapshot deterministik agar padat token & 100% akurat untuk Executive Brief."""
    macro = {}
    for k, m in (snapshot.get("macro_plumbing") or {}).items():
        if isinstance(m, dict) and m.get("value") is not None:
            macro[k] = {
                "val": m.get("value"),
                "unit": m.get("unit"),
                "wk_chg": m.get("weekly_flow"),
                "date": m.get("observation_date"),
                "stale": bool(m.get("is_stale")),
                "src": m.get("provider"),
            }

    instruments = []
    for inst in snapshot.get("instruments") or []:
        instruments.append(
            {
                "ticker": inst["ticker"],
                "bucket": inst["bucket"],
                "ccy": inst["currency"],
                "close": inst.get("price_action", {}).get("last_close"),
                "obs": inst.get("price_action", {}).get("observation_date"),
                "stale": inst.get("price_action", {}).get("is_stale"),
                "opp": inst.get("scores", {}).get("opportunity_score"),
                "mom": inst.get("scores", {}).get("momentum_score"),
                "risk": inst.get("scores", {}).get("risk_score"),
                "conf": inst.get("scores", {}).get("evidence_confidence"),
                "flow_20d": inst.get("flow_and_positioning", {}).get("flow_20d_status"),
                "rr_cur": inst.get("execution_levels", {}).get("rr_current"),
                "rr_pb": inst.get("execution_levels", {}).get("rr_pullback"),
                "pb_entry": inst.get("execution_levels", {}).get("pullback_entry"),
                "stop": inst.get("execution_levels", {}).get("stop_loss"),
                "verdict": inst["verdict"],
            }
        )

    id_div = snapshot.get("indonesia_deep_dive") or {}
    checklist_alerts = [
        {"id": c["id"], "status": c["status"], "summary": c["summary"]}
        for c in (snapshot.get("checklist_auto") or [])
        if c.get("status") in ("WATCH", "ACTION")
    ]
    fresh_cot = {
        k: v for k, v in (snapshot.get("cftc_cot") or {}).items()
        if isinstance(v, dict) and not v.get("is_stale") and "error" not in v
    }
    fresh_tff = {
        k: v for k, v in (snapshot.get("cftc_tff") or {}).items()
        if isinstance(v, dict) and not v.get("is_stale") and "error" not in v
    }
    data_health_warnings = [
        str(w.get("message") or "")
        for w in ((snapshot.get("data_health") or {}).get("warnings") or [])
        if isinstance(w, dict) and w.get("message")
    ]
    return {
        "meta": snapshot.get("meta"),
        "data_health_warnings": data_health_warnings,
        "macro_plumbing": macro,
        "cftc_cot": fresh_cot,
        "cftc_tff": fresh_tff,
        "indonesia_macro": id_div.get("macro_kpis"),
        "hsc_blacklist_tickers": [x["ticker"] for x in IDX_HSC_BLACKLIST],
        "alert_triggers": snapshot.get("alert_triggers"),
        "checklist_watch_items": checklist_alerts[:8],
        "sbn_fr": [
            {
                "ticker": b["ticker"],
                "ytm": b["bond_specs"]["ytm_gross_pct"],
                "mod_dur": b["bond_specs"]["modified_duration_yrs"],
                "rr": b["scenario_math"]["risk_reward_ratio"],
                "verdict": b["verdict"],
            }
            for b in (snapshot.get("fixed_income_sbn") or [])
        ],
        "instruments": instruments,
    }


_IHSG_PCT_RE = re.compile(
    r"\bIHSG\s*(?:\(?\s*(?:YTD|1D|1H)\s*\)?\s*)?(?:(?:naik|turun|menguat|melemah|anjlok|melonjak)\s+(?:tipis\s+)?)?([+\-−–]?\s?\d+(?:[.,]\d+)?)\s*%",
    re.IGNORECASE,
)


def _drop_unmatched_ihsg_claims(lines: Any, kpis: Dict[str, Any]) -> List[str]:
    """
    NEW-09: persentase IHSG di brief harus sama dengan snapshot (1 hari atau YTD). Angka lain berasal dari judul berita
    tanpa periode: keterangan dalam kurungnya dibuang, atau seluruh barisnya bila angkanya di luar kurung.
    """
    known = [abs(float(kpis[k])) for k in ("ihsg_1d_pct", "ihsg_ytd_pct") if kpis.get(k) is not None]

    def bad(text: str) -> bool:
        for m in _IHSG_PCT_RE.finditer(text):
            val = abs(float(re.sub(r"[^\d.]", "", m.group(1).replace(",", "."))))
            if not any(abs(val - k) <= 0.051 for k in known):
                return True
        return False

    out: List[str] = []
    for line in lines if isinstance(lines, list) else []:
        text = str(line or "").strip()
        if bad(text):
            text = re.sub(r"\s*\([^()]*\)", lambda m: "" if bad(m.group(0)) else m.group(0), text)
        if text and not bad(text):
            out.append(text)
    return out


_ORDER_RE = re.compile(r"\border\b|\bbeli\b|\bakumulasi\b|\bcicil\b|\bentry\b|\blimit\b|\bstaging\b", re.IGNORECASE)
_NEGATED_RE = re.compile(r"\b(?:jangan|hindari|tidak|belum|tunda|tahan|dilarang|tanpa)\b", re.IGNORECASE)
_CURVE_RE = re.compile(r"(?:\b(?:bear|bull)[\s-]+)?\b(steepening|flattening)\b", re.IGNORECASE)


def _verdict_by_ticker(snapshot: Dict[str, Any]) -> Dict[str, str]:
    rows = [*(snapshot.get("instruments") or []), *(snapshot.get("fixed_income_sbn") or [])]
    return {str(r["ticker"]).upper(): str(r.get("verdict") or "") for r in rows if r.get("ticker")}


def _only_buy_setups(setups: Any, verdicts: Dict[str, str]) -> List[Dict[str, Any]]:
    """NEW-12: setup hanya untuk ticker yang verdict-nya BUY; teks verdict diambil dari snapshot, bukan dari AI."""
    out = []
    for s in setups if isinstance(setups, list) else []:
        if not isinstance(s, dict):
            continue
        actual = verdicts.get(str(s.get("ticker") or "").upper().strip())
        if actual is None:
            out.append(s)
        elif actual.startswith("BUY"):
            out.append({**s, "verdict": actual})
    return out


def _drop_non_buy_orders(lines: Any, verdicts: Dict[str, str]) -> List[str]:
    """NEW-12: buang ticker WATCH/WAIT dari ajakan order di checklist harian."""
    blocked = [t for t, v in verdicts.items() if not v.startswith("BUY")]

    def named(text: str) -> List[str]:
        return [
            t for t in blocked
            if re.search(rf"(?<![\w.]){re.escape(t.removesuffix('.JK'))}(?:\.JK)?(?![\w-])", text)
        ]

    out: List[str] = []
    for line in lines if isinstance(lines, list) else []:
        text = str(line or "").strip()
        if text and _ORDER_RE.search(text) and not _NEGATED_RE.search(text) and named(text):
            head, sep, body = text.partition(": ")
            if not sep or named(head):
                head, sep, body = "", "", text
            kept = [p for p in body.split(";") if not named(p)]
            if not kept:
                continue
            text = f"{head}{sep}{';'.join(kept).strip()}"
        if text:
            out.append(text)
    return out


def _curve_move(macro: Dict[str, Any]) -> Optional[str]:
    """Bentuk pergerakan kurva 10Y-2Y sepekan; None bila datanya tidak ada atau tidak bergerak."""
    spread = (macro.get("curve_10y_2y") or {}).get("weekly_flow")
    ten = (macro.get("ust_10y") or {}).get("weekly_flow")
    if not spread or not ten:
        return None
    return f"{'bear' if ten > 0 else 'bull'}-{'steepening' if spread > 0 else 'flattening'}"


def _fix_curve_term(text: str, move: Optional[str]) -> str:
    if not move:
        return text
    return _CURVE_RE.sub(lambda m: m.group(0) if move.endswith(m.group(1).lower()) else move, text)


def run_ai_executive_brief(
    provider: Literal["deepseek", "openrouter"],
    api_key: str,
    model: str,
    snapshot: Dict[str, Any],
    focus_note: Optional[str] = None,
    rss_headlines: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    AI Executive Brief:
    Membaca seluruh snapshot deterministik radar + headline sentimen/katalis terbaru dari Berita Pasar (RSS),
    lalu menyusun memo keputusan harian terstruktur.
    Guardrail PRD v1.1: AI DILARANG mengubah Gatekeeper Verdict atau mengarang angka baru.
    """
    compact = _compact_snapshot_for_brief(snapshot)
    curve_move = _curve_move(snapshot.get("macro_plumbing") or {})
    compact["curve_10y_2y_move"] = curve_move
    verdicts = _verdict_by_ticker(snapshot)
    rss_ctx = rss_headlines if rss_headlines is not None else select_rss_context_for_brief(per_topic=3, max_total=12)
    system_prompt = (
        "Kamu adalah Chief Investment Strategist untuk Global Money Flow & Capital Rotation Radar (berbasis Indonesia).\n"
        "ATURAN WAJIB (ZERO BLACK-BOX MATH):\n"
        "1. Gunakan HANYA angka dan Gatekeeper Verdict dari JSON snapshot deterministik yang diberikan.\n"
        "2. DILARANG mengubah verdict: jika instrumen berstatus WAIT, jangan pernah rekomendasikan BUY.\n"
        "3. Jelaskan implikasi praktis untuk investor berbasis IDR/USD (perhatikan FX carry, durasi SBN, & daftar 14 HSC Blacklist).\n"
        "4. KONTEKS SENTIMEN & KATALIS BERITA (RSS): Jika diberikan daftar headline RSS terbaru, pilih HANYA 3-5 berita yang paling relevan dengan aset Radar / makro RI-Global dan rangkum sentimen/katalisnya di field `news_sentiment_catalysts` sambil menyebut sumber singkatnya (mis. `[Kontan]`, `[CoinDesk]`, `[Federal Reserve]`). "
        "Berita RSS HANYA boleh dipakai sebagai konteks sentimen/katalis — DILARANG dipakai untuk mengubah Gatekeeper Verdict atau mengarang angka yang tidak ada di snapshot maupun kutipan RSS. "
        "Persentase kinerja dari headline HANYA boleh dikutip bila headline itu menyebut periodenya; bila tidak, jangan tulis angkanya.\n"
        "5. AUDIT KUALITAS DATA: Jika field `data_health_warnings` tidak kosong, WAJIB cantumkan ringkas di `risks_and_red_flags` dengan awalan `Kualitas Data:` agar investor langsung tahu bila ada feed/indeks/ETF yang tertinggal, basi, atau anomalik. Jika `data_health_warnings` kosong (`[]`), JANGAN membuat peringatan kualitas data buatan.\n"
        "6. ARAH KURS untuk investor IDR: USD/IDR naik (rupiah melemah) = nilai aset USD dalam rupiah NAIK; USD/IDR turun (rupiah menguat) = nilainya TURUN. "
        "Risiko kurs aset USD adalah rupiah MENGUAT setelah beli. DILARANG menulis bahwa rupiah melemah merugikan pemegang aset USD.\n"
        "7. Verdict `BUY CANDIDATE (PULLBACK/CONDITIONAL)` berarti layak beli bersyarat di zona `pb_entry`. Jangan menyebut seluruh ekuitas RI 'belum valid entry' bila ada saham .JK berstatus ini; tulis 'tunggu zona pullback'.\n"
        "8. Ajakan order/beli/entry di `daily_action_checklist` dan isi `top_actionable_setups` HANYA untuk ticker ber-verdict BUY CANDIDATE. Ticker WATCH cukup dipantau, jangan diberi level order.\n"
        "9. Untuk bentuk kurva imbal hasil, pakai istilah di `curve_10y_2y_move` apa adanya; bila null, jangan sebut steepening/flattening.\n"
        "10. Balas HANYA dalam JSON valid dengan struktur:\n"
        "{\n"
        '  "regime_label": "RISK-ON | MIXED / ROTATIONAL | DEFENSIVE / RISK-OFF",\n'
        '  "headline": "Judul singkat 1 kalimat tajam dalam Bahasa Indonesia",\n'
        '  "macro_pulse": ["Poin makro 1 dengan angka eksak", "Poin makro 2", "Poin makro 3"],\n'
        '  "news_sentiment_catalysts": ["[Sumber] Ringkasan isu/sentimen terbaru & kaitannya ke aset Radar (1 kalimat)"],\n'
        '  "top_actionable_setups": [\n'
        '    {"ticker": "SGOV", "verdict": "BUY CANDIDATE...", "rationale": "Alasan singkat berbasis skor & level"}\n'
        "  ],\n"
        '  "risks_and_red_flags": ["Risiko 1", "Risiko 2", "Risiko 3"],\n'
        '  "daily_action_checklist": ["Aksi konkret 1 hari ini", "Aksi 2", "Aksi 3"]\n'
        "}"
    )

    rss_block = (
        f"\n\nSENTIMEN & KATALIS BERITA PASAR TERBARU (RSS — konteks saja, bukan pengubah verdict):\n{json.dumps(rss_ctx, ensure_ascii=False)}"
        if rss_ctx
        else ""
    )
    user_prompt = (
        f"Fokus tambahan dari user: {focus_note or 'Ringkas regime global, peluang rotasi terbaik, sentimen berita terbaru, dan risiko utama Indonesia hari ini.'}\n\n"
        f"SNAPSHOT RADAR DETERMINISTIK:\n{json.dumps(compact, ensure_ascii=False)}"
        + rss_block
    )

    llm_res = _call_llm_provider(
        provider=provider,
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        enable_web_search=False,
        expect_json=True,
    )
    parsed = _extract_json_block(llm_res["content"])
    kpis = (snapshot.get("indonesia_deep_dive") or {}).get("macro_kpis") or {}

    def clean(field: str) -> List[str]:
        return [_fix_curve_term(t, curve_move) for t in _drop_unmatched_ihsg_claims(parsed.get(field), kpis)]

    return {
        "provider": llm_res["provider"],
        "model": llm_res["model"],
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshot_generated_at": snapshot.get("meta", {}).get("generated_at_utc"),
        "regime_label": str(parsed.get("regime_label") or "MIXED / ROTATIONAL"),
        "headline": _fix_curve_term(str(parsed.get("headline") or parsed.get("raw_text") or "Executive Brief selesai dibuat."), curve_move),
        "macro_pulse": clean("macro_pulse"),
        "news_sentiment_catalysts": clean("news_sentiment_catalysts"),
        "rss_headlines_used": len(rss_ctx),
        "top_actionable_setups": _only_buy_setups(parsed.get("top_actionable_setups"), verdicts),
        "risks_and_red_flags": clean("risks_and_red_flags"),
        "daily_action_checklist": _drop_non_buy_orders(parsed.get("daily_action_checklist"), verdicts),
        "usage": llm_res.get("usage"),
    }
