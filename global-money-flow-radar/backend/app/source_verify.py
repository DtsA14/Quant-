"""
NEW-03 — Verifikasi halaman sumber untuk kandidat AI Extractor, tanpa LLM.

AI Extractor sering menemukan artikel lewat pencarian bawaan model, sehingga URL-nya tidak ada di daftar sitasi dan
tanggal terbitnya kosong. Modul ini membuka halaman itu sendiri, membaca tanggal terbit & judulnya, lalu mengecek
apakah kutipan memang ada di sana. Yang gagal dibaca tetap berstatus belum terverifikasi, tidak pernah dianggap valid.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from html import unescape
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urljoin, urlparse

from app.ai_assistant import _deepseek_tools_fetch, _is_safe_public_url, _strip_html, requests
from app.evidence_claims import _direction_of, extract_money_amounts, has_flow_context, mentions_direction

QUOTE_FOUND = "FOUND"
QUOTE_NUMBERS_FOUND = "NUMBERS_FOUND"
QUOTE_NOT_FOUND = "NOT_FOUND"
QUOTE_UNCHECKED = "UNCHECKED"

_MAX_BYTES = 2_000_000
_MAX_TEXT = 60_000
_MAX_REDIRECTS = 4
_UA = {"User-Agent": "Mozilla/5.0 (compatible; GlobalMoneyFlowRadar/1.4)"}
# Halaman redirect Google News tidak memuat artikelnya; tanggalnya sudah datang dari RSS
_SKIP_HOSTS = {"news.google.com"}

_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"([a-zA-Z:_-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_DATE_META = {
    "article:published_time", "og:published_time", "article:published", "datepublished", "publishdate", "publish_date",
    "publish-date", "pubdate", "content_publisheddate", "dtk:publishdate", "parsely-pub-date", "dc.date",
    "dc.date.issued", "sailthru.date", "cxenseparse:recs:publishtime",
}
_JSONLD_DATE_RE = re.compile(r"\"datePublished\"\s*:\s*\"([^\"]{8,40})\"")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_URL_DATE_RES = (
    re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})(?=/|$)"),
    re.compile(r"/(20\d{2})-(\d{2})-(\d{2})(?=[-/]|$)"),
    re.compile(r"/(20\d{2})(\d{2})(\d{2})(?:\d{6})?(?=[-/]|$)"),
)


def _valid_date(y: Any, m: Any, d: Any) -> Optional[str]:
    try:
        dt = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
    except ValueError:
        return None
    # Toleransi 1 hari untuk selisih zona waktu; tanggal masa depan bukan tanggal terbit
    return dt.strftime("%Y-%m-%d") if dt <= datetime.now(timezone.utc) + timedelta(days=1) else None


def _iso_date(raw: str) -> Optional[str]:
    m = re.match(r"\s*(20\d{2})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", raw or "")
    return _valid_date(*m.groups()) if m else None


def published_from_url(url: str) -> Optional[str]:
    """Tanggal terbit yang tertulis di URL artikel, mis. /2026/12/20/ atau /20261223064842-17-796560/."""
    path = urlparse(url or "").path
    for rx in _URL_DATE_RES:
        m = rx.search(path)
        if m:
            return _valid_date(*m.groups())
    return None


def published_from_html(html: str) -> Optional[str]:
    for tag in _META_TAG_RE.findall(html or ""):
        attrs = {k.lower(): (a or b) for k, a, b in _ATTR_RE.findall(tag)}
        name = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").strip().lower()
        if name in _DATE_META:
            found = _iso_date(attrs.get("content", ""))
            if found:
                return found
    m = _JSONLD_DATE_RE.search(html or "")
    return _iso_date(m.group(1)) if m else None


def is_homepage(url: Optional[str]) -> bool:
    """Halaman depan situs isinya berganti terus, jadi tidak bisa menjadi bukti sebuah angka."""
    try:
        p = urlparse(str(url or ""))
    except ValueError:
        return False
    return bool(p.hostname) and p.path.strip("/") == "" and not p.query


def fetch_source_page(url: str) -> Dict[str, Any]:
    """Ambil judul, tanggal terbit, & teks halaman publik. Setiap hop redirect melewati SSRF guard."""
    out: Dict[str, Any] = {"title": "", "published": published_from_url(url), "text": ""}
    current = url
    try:
        for _ in range(_MAX_REDIRECTS):
            if requests is None or not _is_safe_public_url(current):
                return out
            with requests.get(current, headers=_UA, timeout=(4, 7), allow_redirects=False, stream=True) as resp:
                location = resp.headers.get("Location")
                if resp.is_redirect and location:
                    current = urljoin(current, location)
                    continue
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if not resp.ok or "html" not in ctype:
                    return out
                raw = b""
                for chunk in resp.iter_content(65536):
                    raw += chunk
                    if len(raw) >= _MAX_BYTES:
                        break
                # Tanpa charset eksplisit requests memakai latin-1; hampir semua situs berita kini UTF-8
                encoding = (resp.encoding if "charset" in ctype else None) or "utf-8"
            html = raw.decode(encoding, errors="replace")
            title = _TITLE_RE.search(html)
            out["title"] = _strip_html(title.group(1), 200) if title else ""
            out["published"] = published_from_html(html) or out["published"]
            out["text"] = _strip_html(html, _MAX_TEXT)
            return out
    except Exception:
        return out
    return out


def _norm(text: str) -> str:
    return re.sub(r"[^\w.,%$]+", " ", unescape(text or "").lower()).strip()


def _quote_fragments(quote: str) -> List[str]:
    return [f for f in (_norm(p).strip(" .,") for p in re.split(r"\.{3,}|…", quote or "")) if len(f) >= 6]


def quote_status(quote: str, page_text: str) -> str:
    """Apakah kutipan (atau minimal semua nominalnya) benar-benar ada di halaman?"""
    if not page_text or not quote:
        return QUOTE_UNCHECKED
    page = _norm(page_text)
    frags = _quote_fragments(quote)
    if frags and all(f in page for f in frags):
        return QUOTE_FOUND
    # Angka 1 digit terlalu umum untuk membuktikan apa pun
    numbers = [n for n in re.findall(r"\d[\d.,]*\d", quote)]
    on_page = set(re.findall(r"\d[\d.,]*\d", page_text))
    return QUOTE_NUMBERS_FOUND if numbers and all(n in on_page for n in numbers) else QUOTE_NOT_FOUND


# Judul berita bursa memakai kata yang terlalu umum untuk isi artikel, jadi hanya dinilai bila subjeknya asing
_FOREIGN_RE = re.compile(r"\b(?:asing|foreign(?:ers)?)\b", re.IGNORECASE)
_HEAD_IN_RE = re.compile(r"\b(?:borong|memborong|diborong|serok|akumulasi|koleksi|net\s+buy|beli\s+bersih)\b", re.IGNORECASE)
_HEAD_OUT_RE = re.compile(
    r"\b(?:lepas|melepas|dilepas|lego|dilego|obral|buang|jual|net\s+sell|jual\s+bersih)\b", re.IGNORECASE
)
_SECTION_RE = re.compile(
    r"net\s+(?:foreign\s+)?(?:buy|sell)|(?:beli|jual)\s+bersih|(?:pembelian|penjualan)\s+bersih|net\s+(?:in|out)flows?",
    re.IGNORECASE,
)


def headline_direction(title: str) -> Optional[str]:
    if not _FOREIGN_RE.search(title or ""):
        return None
    has_in, has_out = bool(_HEAD_IN_RE.search(title)), bool(_HEAD_OUT_RE.search(title))
    return None if has_in == has_out else ("IN" if has_in else "OUT")


def context_direction(quote: str, title: str, page_text: str) -> Optional[str]:
    """
    Arah arus untuk kutipan baris tabel ("(BBCA) - Rp97,69 miliar"), dari istilah net buy/net sell terdekat
    sebelum baris itu dan dari judul. Bila keduanya bertentangan, arahnya dianggap tidak diketahui.
    Kutipan yang menyebut arahnya sendiri selalu menang: judul bisa membahas seluruh pasar atau saham lain (NEW-07).
    """
    if mentions_direction(quote):
        return _direction_of(quote)
    head = headline_direction(title)
    near: Optional[str] = None
    page = re.sub(r"\s+", " ", page_text or "")
    frag = re.sub(r"\s+", " ", re.split(r"\.{3,}|…", quote or "")[0]).strip()
    pos = page.lower().find(frag.lower()) if len(frag) >= 6 else -1
    if pos >= 0:
        marks = list(_SECTION_RE.finditer(page[max(0, pos - 1500):pos]))
        if marks:
            near = _direction_of(marks[-1].group(0))
    if head and near and head != near:
        return None
    return near or head


def find_citation(url: Optional[str], citations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Sitasi untuk `url`. URL kandidat dipotong 300 karakter, jadi URL panjang dicocokkan dari awalannya."""
    if not url:
        return {}
    for c in citations:
        if c.get("url") == url:
            return c

    def key(u: Any) -> str:
        return re.sub(r"^https?://(?:www\.)?", "", str(u or "").split("#")[0]).rstrip("/")

    target = key(url)
    for c in citations:
        other = key(c.get("url"))
        if other == target or (len(url) >= 300 and other.startswith(target)):
            return c
    return {}


def _has_date(cit: Dict[str, Any], age_fn: Callable[[str], Optional[int]]) -> bool:
    return age_fn(str(cit.get("published") or "")) is not None


def verify_sources(
    items: List[Dict[str, Any]],
    citations: List[Dict[str, Any]],
    age_fn: Callable[[str], Optional[int]],
    api_key: str = "",
    fetcher: Callable[[str], Dict[str, Any]] = fetch_source_page,
    max_pages: int = 12,
    deadline_s: float = 14.0,
) -> List[Dict[str, Any]]:
    """
    Buka halaman sumber tiap kandidat, lalu kembalikan daftar sitasi yang sudah dilengkapi (yang dipakai kandidat di
    depan). Hasil cek per kandidat ditulis ke item["source_check"]. Total waktu dibatasi `deadline_s`.
    """
    urls = [u for u in dict.fromkeys(str(it.get("source_url") or "") for it in items) if u and not is_homepage(u)]
    targets = [u for u in urls if (urlparse(u).hostname or "") not in _SKIP_HOSTS][:max_pages]

    def load(url: str) -> Dict[str, Any]:
        page = fetcher(url)
        if not page.get("text") and api_key:
            alt = _deepseek_tools_fetch(api_key, url) or {}
            page = {**page, "title": page.get("title") or alt.get("title", ""), "text": alt.get("text", "")}
        return page

    pages: Dict[str, Dict[str, Any]] = {u: {"title": "", "published": published_from_url(u), "text": ""} for u in targets}
    if targets:
        pool = ThreadPoolExecutor(max_workers=6)
        futures = {pool.submit(load, u): u for u in targets}
        done, _ = wait(futures, timeout=deadline_s)
        for fut in done:
            if fut.exception() is None:
                pages[futures[fut]] = fut.result()
        pool.shutdown(wait=False, cancel_futures=True)

    out = [dict(c) for c in citations]
    front: List[Dict[str, Any]] = []
    for u in urls:
        page = pages.get(u) or {}
        cit = find_citation(u, out)
        if not cit:
            cit = {"title": page.get("title") or u, "url": u, "published": "", "authority": -1, "excerpt": ""}
            out.append(cit)
        if not _has_date(cit, age_fn) and page.get("published"):
            cit["published"] = page["published"]
        if not cit.get("excerpt") and page.get("text"):
            cit["excerpt"] = page["text"][:600]
        if not any(cit is f for f in front):
            front.append(cit)

    for it in items:
        u = str(it.get("source_url") or "")
        page = pages.get(u) or {}
        quote = str(it.get("evidence_quote") or "")
        title = str(page.get("title") or find_citation(u, out).get("title") or "")
        status = quote_status(quote, str(page.get("text") or ""))
        # Judul hanya boleh memberi konteks bila kutipannya terbukti berasal dari halaman itu
        proven = status in (QUOTE_FOUND, QUOTE_NUMBERS_FOUND) and bool(extract_money_amounts(quote))
        direction = context_direction(quote, title, str(page.get("text") or "")) if proven else None
        it["source_check"] = {
            "quote_status": status,
            "homepage": is_homepage(u),
            "flow_context": proven and (direction is not None or has_flow_context(title)),
            "context_direction": direction,
        }
    return front + [c for c in out if not any(c is f for f in front)]
