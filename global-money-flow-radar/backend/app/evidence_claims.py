"""
P2 (AI-02 / AI-03) — Verifikasi klaim bukti secara deterministik, tanpa LLM & tanpa network.

Membandingkan kandidat ekstraksi terhadap `evidence_quote` (AI-02) dan terhadap teks sitasi lain (AI-03)
pada 6 dimensi: instrumen, arah, nominal/mata uang, periode, definisi metrik, dan independensi sumber.
Setiap dimensi bernilai MATCH, MISMATCH, atau UNVERIFIED. UNVERIFIED tidak pernah dianggap MATCH.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple
from urllib.parse import urlparse

MATCH = "MATCH"
MISMATCH = "MISMATCH"
UNVERIFIED = "UNVERIFIED"

CLAIM_DIMENSIONS = ("instrument", "direction", "amount_currency", "period", "metric", "independent_origin")


# ------------------------------------------------------------------------------
# Nominal & mata uang
# ------------------------------------------------------------------------------
class MoneyAmount(NamedTuple):
    value: float  # nilai absolut dalam satuan mata uang penuh
    currency: str  # USD | IDR | EUR | ... | UNKNOWN
    negative: bool  # ada tanda minus eksplisit
    start: int
    end: int


_CURRENCY_TOKENS = (
    (r"us\s?\$|usd|\$|dolar\s+as|dollars?|美元", "USD"),
    (r"rp\.?|idr|rupiah", "IDR"),
    (r"€|eur|euros?", "EUR"),
    (r"£|gbp|pounds?", "GBP"),
    (r"¥|jpy|yen|cny|rmb|yuan|人民币|日元", "CNY_JPY"),
)
# Dolar non-AS harus dikenali sebelum "$" polos agar tidak dibaca sebagai USD
_OTHER_DOLLAR = r"(?:a|c|s|hk|nz|nt|au|ca|sg)\$"
_CUR_PREFIX = rf"(?P<cur>{_OTHER_DOLLAR}|us\s?\$|usd|\$|rp\.?|idr|€|eur|£|gbp|¥|jpy|cny|rmb)"
_CUR_SUFFIX = r"(?P<cur2>dolar\s+as|us\s+dollars?|dollars?|usd|rupiah|idr|euros?|eur|pounds?|gbp|yen|jpy|yuan|cny|rmb|美元|人民币|日元)"
_UNIT = (
    r"(?P<unit>trillion|triliun|trn|tn|billion|miliar|milyar|bln|bn|million|juta|mln|mn|"
    r"[tbm](?![a-z])|万亿|亿|万)"
)
_MONEY_RE = re.compile(
    rf"(?:(?<![a-z]){_CUR_PREFIX}\s*)?(?P<sign2>[-−–+]\s?)?(?P<num>\d[\d.,]*\d|\d)\s*-?{_UNIT}(?![a-z])(?:\s*{_CUR_SUFFIX}(?![a-z]))?",
    re.IGNORECASE,
)
_ID_UNITS = {"triliun", "miliar", "milyar", "juta"}
_UNIT_SCALE = {
    "trillion": 1e12, "triliun": 1e12, "trn": 1e12, "tn": 1e12, "t": 1e12, "万亿": 1e12,
    "billion": 1e9, "miliar": 1e9, "milyar": 1e9, "bln": 1e9, "bn": 1e9, "b": 1e9,
    "million": 1e6, "juta": 1e6, "mln": 1e6, "mn": 1e6, "m": 1e6,
    "亿": 1e8, "万": 1e4,
}


def _parse_number(raw: str, indonesian: bool) -> Optional[float]:
    """Parse angka gaya EN (1,234.5) maupun ID (1.234,5)."""
    s = raw.strip()
    if "." in s and "," in s:
        dec = max(s.rfind("."), s.rfind(","))
        s = re.sub(r"[.,]", "", s[:dec]) + "." + s[dec + 1:]
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        head, _, tail = s.rpartition(sep)
        thousands_sep = "." if indonesian else ","
        grouped = s.count(sep) > 1 or (len(tail) == 3 and sep == thousands_sep and head.lstrip("0") != "")
        s = s.replace(sep, "") if grouped else f"{head}.{tail}"
    try:
        return float(s)
    except ValueError:
        return None


def _currency_code(token: Optional[str]) -> str:
    tok = (token or "").strip().lower()
    if not tok:
        return "UNKNOWN"
    if re.fullmatch(_OTHER_DOLLAR, tok):
        return "OTHER_DOLLAR"
    if tok == "us dollars" or tok == "us dollar":
        return "USD"
    for pattern, code in _CURRENCY_TOKENS:
        if re.fullmatch(pattern, tok):
            return code
    return "UNKNOWN"


def extract_money_amounts(text: str) -> List[MoneyAmount]:
    """Ekstrak nominal berskala (juta/miliar/triliun, M/B/T, 亿) beserta mata uangnya. Angka tanpa skala diabaikan."""
    out: List[MoneyAmount] = []
    src = text or ""
    for m in _MONEY_RE.finditer(src):
        unit = m.group("unit").lower()
        currency = _currency_code(m.group("cur") or m.group("cur2"))
        indonesian = unit in _ID_UNITS or currency == "IDR"
        num = _parse_number(m.group("num"), indonesian)
        if num is None:
            continue
        scale = _UNIT_SCALE[unit]
        # Konvensi media Indonesia: "Rp125M" = miliar, bukan million
        if currency == "IDR" and unit == "m":
            scale = 1e9
        before = src[: m.start()].rstrip()
        lead = before[-1:] if src[: m.start()] == before else ""
        # Minus hanya dihitung bila berdiri sendiri; "$3-5 billion" adalah rentang, bukan angka negatif
        lead_is_sign = lead in ("-", "−") and (len(before) < 2 or before[-2] in " (:")
        negative = lead_is_sign or ((m.group("sign2") or "").strip() in ("-", "−") and not lead.isdigit())
        out.append(MoneyAmount(num * scale, currency, negative, m.start(), m.end()))
    return out


def _close(a: float, b: float, abs_tol: float) -> bool:
    return abs(a - b) <= max(abs_tol, 0.005 * max(abs(a), abs(b)))


# ------------------------------------------------------------------------------
# Arah & metrik
# ------------------------------------------------------------------------------
_OUT_RE = re.compile(
    r"\b(outflows?|withdrew|withdrawn|withdrawals?|pulled(?!\s+in)|shed|lost|redemptions?|redeemed|net\s+(?:foreign\s+)?sell(?:ing)?|"
    r"net\s+sales|sold|(?:(?:di)?jual|penjualan)\s+bersih|keluar|dilepas|melepas)\b|流出",
    re.IGNORECASE,
)
_IN_RE = re.compile(
    r"\b(inflows?|drew|drawn|attracted|added|gained|took\s+in|pulled\s+in|poured|net\s+(?:foreign\s+)?buy(?:ing)?|"
    r"net\s+purchases?|(?:(?:di)?beli|pembelian)\s+bersih|masuk|memborong|diborong)\b|流入",
    re.IGNORECASE,
)
# Istilah yang memang berarti arus dana, bukan pergerakan harga
_STRONG_FLOW_RE = re.compile(
    r"\b(inflows?|outflows?|fund\s+flows?|flows?|net\s+(?:foreign\s+)?(?:buy|sell)(?:ing)?|net\s+(?:purchases?|sales)|"
    r"redemptions?|withdrew|withdrawals?|(?:(?:di)?beli|(?:di)?jual|pembelian|penjualan)\s+bersih|arus\s+(?:dana|modal|asing)|dana\s+(?:asing|masuk|keluar)|"
    r"asing|foreign(?:ers)?|creations?)\b|资金|流入|流出",
    re.IGNORECASE,
)
# Kata yang bisa berarti arus ATAU harga; hanya dihitung bila disertai nominal uang
_WEAK_FLOW_RE = re.compile(
    r"\b(drew|attracted|added|took\s+in|pulled|poured|shed|lost|redeemed)\b", re.IGNORECASE
)
_STOCK_RE = re.compile(
    r"\b(aum|assets?\s+under\s+management|total\s+(?:net\s+)?assets|net\s+assets|assets|holdings?|outstanding|"
    r"dana\s+kelolaan|kepemilikan|saldo)\b|规模",
    re.IGNORECASE,
)
_CLAUSE_SPLIT_RE = re.compile(
    r";|\n|(?<=[a-z0-9)%]{2})\.\s+|,\s+(?=[a-z])|\b(?:while|whereas|but|sementara|sedangkan|namun|tetapi)\b", re.IGNORECASE
)


def has_flow_context(text: str) -> bool:
    """AI-02: True bila teks membahas arus dana/asing, bukan sekadar harga saham."""
    if _STRONG_FLOW_RE.search(text or ""):
        return True
    return bool(_WEAK_FLOW_RE.search(text or "")) and bool(extract_money_amounts(text))


def _direction_of(text: str) -> Optional[str]:
    has_out, has_in = bool(_OUT_RE.search(text)), bool(_IN_RE.search(text))
    if has_out == has_in:
        return None
    return "OUT" if has_out else "IN"


def mentions_direction(text: str) -> bool:
    return bool(_OUT_RE.search(text or "") or _IN_RE.search(text or ""))


def _clause_around(text: str, amt: MoneyAmount) -> str:
    start, end = 0, len(text)
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        if m.end() <= amt.start:
            start = m.end()
        elif m.start() >= amt.end:
            end = m.start()
            break
    return text[start:end]


def _direction_near(text: str, amounts: List[MoneyAmount]) -> Optional[str]:
    """Arah pada klausa yang memuat nominal; jatuh ke seluruh teks bila klausanya tidak menyebut arah."""
    found: Set[str] = set()
    for a in amounts:
        d = _direction_of(_clause_around(text, a)) or ("OUT" if a.negative else None)
        if d:
            found.add(d)
    if len(found) == 1:
        return found.pop()
    return None if found else _direction_of(text)


# ------------------------------------------------------------------------------
# Identitas instrumen & horizon
# ------------------------------------------------------------------------------
_TICKER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "BTC-USD": ("bitcoin",), "ETH-USD": ("ethereum", "ether"), "SOL-USD": ("solana",), "ALGO-USD": ("algorand",),
    "NEAR-USD": ("near protocol",),
    "GLD": ("spdr gold",), "SLV": ("ishares silver",), "COPX": ("copper miners etf",), "QQQ": ("invesco qqq",),
    "MU": ("micron",), "VGK": ("vanguard ftse europe",), "MCHI": ("msci china etf",),
    "ADRO.JK": ("alamtri",), "AADI.JK": ("adaro andalan",), "INCO.JK": ("vale indonesia",),
    "ANTM.JK": ("antam", "aneka tambang"), "PTBA.JK": ("bukit asam",), "TINS.JK": ("pt timah",),
    "MDKA.JK": ("merdeka copper",), "MEDC.JK": ("medco",), "BMRI.JK": ("bank mandiri",),
    "BBCA.JK": ("bank central asia",), "BBRI.JK": ("bank rakyat indonesia",), "BBNI.JK": ("bank negara indonesia",),
}

_ASSET_CLASS_RES = {
    "MONEY_MARKET": r"money[\s-]?market|pasar\s+uang|\bmmfs?\b|cash\s+funds?",
    "BOND": r"\bbonds?\b|fixed[\s-]income|treasur(?:y|ies)|obligasi|\bsbn\b",
    "EQUITY": r"\bequit(?:y|ies)\b|\bstocks?\b|\bsaham\b|\bihsg\b",
    "GOLD": r"\bgold\b|\bemas\b|precious\s+metals?",
    "CRYPTO": r"\bcrypto\w*|\bbitcoin\b|\bethereum\b|digital\s+assets?|\bkripto\b",
}
_REGION_RES = {
    "US": r"\bU\.?S\.?(?![\w$])|\bUnited\s+States\b|\bAmerican?\b|(?<![Dd]olar )\bAS\b",
    "EUROPE": r"\b[Ee]urope(?:an)?\b|\b[Ee]ropa\b",
    "ASIA": r"\b[Aa]sian?\b",
    "CHINA": r"\b[Cc]hin(?:a|ese)\b",
    "JAPAN": r"\b[Jj]apan(?:ese)?\b",
    "INDIA": r"\b[Ii]ndian?\b",
    "INDONESIA": r"\b[Ii]ndonesian?\b|\bIHSG\b|\bBEI\b",
    "EM": r"\b[Ee]merging\b|\bEM\b",
    "GLOBAL": r"\b[Gg]lobal(?:ly)?\b|\b[Ww]orldwide\b",
}
_HORIZON_RES = {
    "YTD": r"\bytd\b|year[\s-]to[\s-]date|sejak\s+awal\s+tahun|so\s+far\s+this\s+year",
    "MONTH": r"\bmonthly\b|(?:this|last|past)\s+month|\bbulanan\b|sebulan|bulan\s+(?:ini|lalu)|20\s+hari",
    "WEEK": r"\bweekly\b|\b(?:in|for|over)\s+the\s+week\b|(?:this|last|past|latest)\s+week|week\s+(?:ending|ended|to)|\bmingguan\b|sepekan|seminggu|\bpekan\b",
    "DAY": r"\bdaily\b|\btoday\b|\byesterday\b|hari\s+ini|\bkemarin\b|\bharian\b|single[\s-]day",
}


def _tags(text: str, table: Dict[str, str], flags: int = re.IGNORECASE) -> Set[str]:
    return {k for k, pat in table.items() if re.search(pat, text or "", flags)}


def _mentions_ticker(ticker: str, text: str) -> bool:
    base = re.split(r"[.-]", ticker)[0]  # dicocokkan huruf kapital persis: MU/NEAR/SOL juga kata umum
    if not base:
        return False
    if re.search(rf"(?<![A-Za-z0-9]){re.escape(base)}(?![A-Za-z0-9])", text):
        return True
    return any(re.search(rf"\b{re.escape(a)}\b", text, re.IGNORECASE) for a in _TICKER_ALIASES.get(ticker, ()))


def _compare_sets(claim: Set[str], other: Set[str], subset_ok: bool = False) -> str:
    if not claim or not other:
        return UNVERIFIED
    if claim == other or (subset_ok and claim & other):
        return MATCH
    return UNVERIFIED if claim & other else MISMATCH


# ------------------------------------------------------------------------------
# Asal sumber
# ------------------------------------------------------------------------------
_PUBLISHER_ALIASES = {
    "yahoofinance": "yahoo", "thewallstreetjournal": "wsj", "wallstreetjournal": "wsj", "financialtimes": "ft",
    "theeconomist": "economist", "nikkeiasia": "nikkei", "southchinamorningpost": "scmp", "associatedpress": "apnews",
}
_GENERIC_FEEDS = {"webnewssearch", "beritaid"}
_AGGREGATOR_HOSTS = {"news.google.com"}
_SECOND_LEVEL = ("co", "go", "or", "ac", "com", "net", "org")
_PRESS_RELEASE_RE = re.compile(
    r"\b(press\s+release|siaran\s+pers|pr\s?newswire|business\s?wire|globe\s?newswire|accesswire)\b", re.IGNORECASE
)


def root_domain(url: Optional[str]) -> str:
    if not url:
        return ""
    try:
        host = (urlparse(str(url)).hostname or "").lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    parts = [p for p in host.split(".") if p]
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def source_origin(url: Optional[str], title: str = "") -> str:
    """
    Identitas penerbit untuk hitungan independensi. Untuk URL redirect Google News, penerbit diambil dari
    akhiran judul (" - Reuters") agar Reuters langsung dan Reuters via Google tidak dihitung dua sumber.
    Mengembalikan "" bila penerbit tidak bisa dipastikan.
    """
    try:
        host = (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""
    if host and host not in _AGGREGATOR_HOSTS:
        return root_domain(url).split(".")[0]
    publisher = title.rsplit(" - ", 1)[1].strip().lower() if " - " in title else ""
    if re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", publisher):
        return root_domain(f"https://{publisher}").split(".")[0]
    key = re.sub(r"[^a-z0-9]", "", publisher)
    return "" if key in _GENERIC_FEEDS else _PUBLISHER_ALIASES.get(key, key)


def citation_origin(cit: Dict[str, Any]) -> str:
    return source_origin(cit.get("url"), str(cit.get("title") or ""))


def citation_text(cit: Dict[str, Any]) -> str:
    """Judul (tanpa akhiran nama penerbit) + kutipan isi sitasi."""
    title = str(cit.get("title") or "")
    if " - " in title:
        title = title.rsplit(" - ", 1)[0]
    body = str(cit.get("excerpt") or cit.get("snippet") or "")
    return f"{title}. {body}".strip()


def is_syndicated_copy(primary_origin: str, primary_text: str, other_text: str) -> bool:
    """Deteksi sindikasi: atribusi ke penerbit utama, sama-sama rilis pers, atau teks nyaris identik."""
    if len(primary_origin) >= 3:
        name = re.escape(primary_origin)
        attribution = (
            rf"\({name}\)|\b(?:according\s+to|reported\s+by|via|source:|sumber:|mengutip|dikutip(?:\s+dari)?|"
            rf"dilansir(?:\s+dari)?|melansir)\s+{name}\b|\b{name}\s+(?:reported|melaporkan)\b"
        )
        if re.search(attribution, other_text, re.IGNORECASE):
            return True
    if _PRESS_RELEASE_RE.search(primary_text) and _PRESS_RELEASE_RE.search(other_text):
        return True
    a, b = (re.sub(r"\W+", " ", t.lower()).strip() for t in (primary_text, other_text))
    if min(len(a), len(b)) < 40:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.9


# ------------------------------------------------------------------------------
# AI-02: klaim vs evidence_quote
# ------------------------------------------------------------------------------
def _fund_target_usd(item: Dict[str, Any]) -> Tuple[Optional[float], float]:
    """(nilai USD penuh yang diklaim, toleransi absolut akibat pembulatan ekstraktor)."""
    if str(item.get("dimension", "FLOW")).upper().strip() == "STOCK":
        stock = item.get("stock_usd_t")
        return (float(stock) * 1e12 if stock is not None else None), 0.51e9
    return abs(float(item.get("net_flow_usd_b") or 0.0)) * 1e9, 0.0051e9


def _matching_amounts(item: Dict[str, Any], amounts: List[MoneyAmount]) -> List[MoneyAmount]:
    target, tol = _fund_target_usd(item)
    if target is None:
        return []
    return [a for a in amounts if a.currency == "USD" and _close(a.value, target, tol)]


def check_fund_amount(item: Dict[str, Any]) -> Tuple[str, str]:
    """
    Cocokkan nominal yang diekstrak dengan nominal di evidence_quote.
    MISMATCH hanya bila kutipan punya nominal USD berskala tetapi tidak ada yang cocok; mata uang lain atau
    tanpa satuan menjadi UNVERIFIED karena tidak bisa dibandingkan tanpa asumsi.
    """
    target, _tol = _fund_target_usd(item)
    amounts = extract_money_amounts(str(item.get("evidence_quote") or ""))
    if target is None:
        return UNVERIFIED, "nilai klaim tidak tersedia"
    if _matching_amounts(item, amounts):
        return MATCH, ""
    usd = [a for a in amounts if a.currency == "USD"]
    if usd:
        quoted = ", ".join(f"${a.value / 1e9:g}B" for a in usd[:3])
        return MISMATCH, f"ekstraksi ${target / 1e9:g}B vs kutipan {quoted}"
    return UNVERIFIED, "kutipan tidak memuat nominal USD berskala"


def check_fund_direction(item: Dict[str, Any]) -> str:
    """Arah pada klausa yang memuat nominal klaim, dibandingkan dengan tanda net_flow_usd_b."""
    if str(item.get("dimension", "FLOW")).upper().strip() == "STOCK":
        return MATCH  # saldo tidak punya arah
    quote = str(item.get("evidence_quote") or "")
    found = _direction_near(quote, _matching_amounts(item, extract_money_amounts(quote)))
    if found is None:
        return UNVERIFIED
    return MATCH if found == ("IN" if float(item.get("net_flow_usd_b") or 0.0) > 0 else "OUT") else MISMATCH


def check_override_direction(item: Dict[str, Any], context: Optional[str] = None) -> str:
    """
    Arah kutipan vs flow_20d_status. NEGATIVE dengan kutipan net buy hanya UNVERIFIED (bukan MISMATCH), karena
    net buy 1 hari di tengah tren 20D negatif memang kasus yang sah pada aturan ekstraktor.
    `context` ("IN"/"OUT") adalah arah dari halaman sumber, dipakai hanya bila kutipannya sendiri tidak menyebut arah.
    """
    status = str(item.get("flow_20d_status", "NEUTRAL")).upper().strip()
    if status == "NEUTRAL":
        return MATCH
    quote = str(item.get("evidence_quote") or "")
    amounts = extract_money_amounts(quote)
    found = _direction_near(quote, amounts)
    if found is None and not (_OUT_RE.search(quote) or _IN_RE.search(quote)):
        found = context
    if found is None:
        return UNVERIFIED
    if found == ("IN" if status == "POSITIVE" else "OUT"):
        return MATCH
    return MISMATCH if status == "POSITIVE" else UNVERIFIED


# ------------------------------------------------------------------------------
# NEW-03: angka kategori, klaim dobel, & nominal Rupiah
# ------------------------------------------------------------------------------
_INDEX_NAME = r"(?:nasdaq[\s-]?100|s&p\s*500|russell\s*[12]000|dow\s+jones(?:\s+industrial\s+average)?)"
_CATEGORY_RE = re.compile(
    rf"\b{_INDEX_NAME}\s+(?:index\s+)?(?:funds|etfs)\b|"
    r"\b(?:stock|equity|bond|treasury|gold|sector|tech(?:nology)?|commodity|large-cap|small-cap)\s+(?:etfs|funds)\b",
    re.IGNORECASE,
)


def is_category_figure(ticker: str, quote: str) -> bool:
    """
    True bila nominal di kutipan adalah total satu kategori/indeks, bukan arus ETF `ticker` itu sendiri, mis.
    "The Nasdaq-100 (QQQ) added $40B" atau "U.S. stock ETFs lost $9.98B ... IVV, QQQ lost the most".
    Tidak berlaku untuk BEI dan kripto: arus kripto memang diukur dari total ETF spot.
    """
    tk = (ticker or "").upper().strip()
    if not tk or tk.endswith((".JK", "-USD")):
        return False
    if re.search(rf"\b{_INDEX_NAME}\s*(?:index\s*)?\(\s*{re.escape(tk)}\s*\)", quote, re.IGNORECASE):
        return True
    clauses = [_clause_around(quote, a) for a in extract_money_amounts(quote)]
    if not clauses or any(_mentions_ticker(tk, c) for c in clauses):
        return False
    return any(_CATEGORY_RE.search(c) for c in clauses)


_COIN_RES = {
    "BITCOIN": r"\bbitcoin\b|\bbtc\b", "ETHEREUM": r"\bethereum\b|\bether\b|\beth\b", "SOLANA": r"\bsolana\b|\bsol\b",
}


def _asset_identity(asset_class: str) -> frozenset:
    coins = _tags(asset_class, _COIN_RES)
    if coins:
        return frozenset(coins)
    detail = set(re.findall(r"[a-z]{4,}", asset_class.lower())) & {
        "technology", "tech", "healthcare", "financials", "financial", "energy", "sector", "yield", "treasury", "long",
    }
    # NEW-08: "Global Bonds" = "Bond Funds"; tanpa wilayah berarti global
    regions = _tags(asset_class, _REGION_RES, 0) - {"GLOBAL"}
    return frozenset(_tags(asset_class, _ASSET_CLASS_RES) | regions | detail)


def is_duplicate_fund_flow(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Arus yang sama dilaporkan lewat penyedia berbeda (mis. SoSoValue & Farside untuk ETF Bitcoin)."""
    if str(a.get("dimension", "FLOW")).upper() != "FLOW" or str(b.get("dimension", "FLOW")).upper() != "FLOW":
        return False
    x, y = float(a.get("net_flow_usd_b") or 0.0), float(b.get("net_flow_usd_b") or 0.0)
    if x * y <= 0 or not _close(x, y, 0.0051):
        return False
    # Di bawah $0,1 miliar, pembulatan 2 desimal membuat dua angka berbeda tampak sama: periodenya juga harus sama
    if min(abs(x), abs(y)) < 0.1 and not same_period(a.get("period"), b.get("period")):
        return False
    ident = _asset_identity(str(a.get("asset_class") or ""))
    return bool(ident) and ident == _asset_identity(str(b.get("asset_class") or ""))


_PERIOD_END_RE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*")
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7, "agu": 8, "aug": 8,
    "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12,
}


def same_period(a: Any, b: Any) -> bool:
    """True bila tanggal akhir kedua periode sama. Periode yang tidak terbaca dianggap berbeda."""
    ends = []
    for text in (a, b):
        found = [(int(d), _MONTHS[m.lower()]) for d, m in _PERIOD_END_RE.findall(str(text or "")) if m.lower() in _MONTHS]
        ends.append(found[-1] if found else None)
    return ends[0] is not None and ends[0] == ends[1]


# Rentang kurs yang masih masuk akal untuk mencocokkan nominal Rp di kutipan dengan klaim dalam USD
_IDR_PER_USD = (12_000.0, 25_000.0)


def matching_idr_amounts(item: Dict[str, Any]) -> List[MoneyAmount]:
    """Nominal Rupiah di kutipan yang sepadan dengan net_flow_usd_b (yang dibulatkan 2 desimal)."""
    target, tol = _fund_target_usd(item)
    if not target:
        return []
    lo, hi = max(target - tol, 0.0) * _IDR_PER_USD[0], (target + tol) * _IDR_PER_USD[1]
    amounts = extract_money_amounts(str(item.get("evidence_quote") or ""))
    return [a for a in amounts if a.currency == "IDR" and lo <= a.value <= hi]


def quoted_amount_confirmed(quote: str, other_text: str) -> Optional[bool]:
    """NEW-11: apakah nominal di kutipan juga disebut sumber pembanding. None bila kutipan tidak punya nominal terbaca."""
    claimed = [a for a in extract_money_amounts(quote) if a.currency != "UNKNOWN"]
    if not claimed:
        return None
    others = extract_money_amounts(other_text)
    return any(a.currency == b.currency and _close(a.value, b.value, 0.01 * a.value) for a in claimed for b in others)


# ------------------------------------------------------------------------------
# AI-03: klaim vs sitasi pembanding
# ------------------------------------------------------------------------------
def evaluate_citation(
    kind: str,
    item: Dict[str, Any],
    primary: Dict[str, Any],
    other: Dict[str, Any],
    primary_age_days: Optional[int],
    other_age_days: Optional[int],
    max_gap_days: int,
) -> Dict[str, str]:
    """Nilai satu sitasi pembanding pada 6 dimensi klaim. Hanya teks sitasi yang dinilai, bukan reputasinya."""
    quote = str(item.get("evidence_quote") or "")
    text = citation_text(other)
    quote_amounts = extract_money_amounts(quote)
    text_amounts = extract_money_amounts(text)
    is_stock = kind == "fund_flow" and str(item.get("dimension", "FLOW")).upper().strip() == "STOCK"

    if kind == "fund_flow":
        label = str(item.get("asset_class") or "")
        # Label generik ("Global Market") tidak menyebut kelas aset, jadi pakai kutipannya
        subject = label if _tags(label, _ASSET_CLASS_RES) else quote
        matched = _matching_amounts(item, text_amounts)
        scope = " ".join(_clause_around(text, a) for a in matched) or text
        instrument = _compare_sets(_tags(subject, _ASSET_CLASS_RES), _tags(scope, _ASSET_CLASS_RES), subset_ok=True)
        if instrument == MATCH:
            region = _compare_sets(_tags(subject, _REGION_RES, 0), _tags(scope, _REGION_RES, 0), subset_ok=True)
            instrument = MISMATCH if region == MISMATCH else instrument
        comparable = [a for a in text_amounts if a.currency == "USD"]
        claim_dir: Optional[str] = "IN" if float(item.get("net_flow_usd_b") or 0.0) > 0 else "OUT"
    else:
        instrument = MATCH if _mentions_ticker(str(item.get("ticker", "")).upper().strip(), text) else UNVERIFIED
        known = [q for q in quote_amounts if q.currency != "UNKNOWN"]
        comparable = [a for a in text_amounts if any(a.currency == q.currency for q in known)]
        matched = [a for a in comparable if any(a.currency == q.currency and _close(a.value, q.value, 0.0) for q in known)]
        claim_dir = _direction_near(quote, quote_amounts)

    amount = MATCH if matched else (MISMATCH if comparable else UNVERIFIED)

    if is_stock:
        direction = MATCH
        metric = MATCH if _STOCK_RE.search(text) else UNVERIFIED
    else:
        found = _direction_near(text, matched)
        direction = UNVERIFIED if (found is None or claim_dir is None) else (MATCH if found == claim_dir else MISMATCH)
        metric = MATCH if has_flow_context(text) else (MISMATCH if _STOCK_RE.search(text) else UNVERIFIED)

    if primary_age_days is None or other_age_days is None:
        period = UNVERIFIED
    elif abs(primary_age_days - other_age_days) > max_gap_days:
        period = MISMATCH
    else:
        horizon = _compare_sets(
            _tags(f"{quote} {item.get('period') or ''}", _HORIZON_RES), _tags(text, _HORIZON_RES), subset_ok=True
        )
        period = MISMATCH if horizon == MISMATCH else MATCH

    origin_a, origin_b = citation_origin(primary), citation_origin(other)
    if not origin_a or not origin_b:
        independent = UNVERIFIED
    elif origin_a == origin_b or is_syndicated_copy(origin_a, citation_text(primary), text):
        independent = MISMATCH
    else:
        independent = MATCH

    return {
        "instrument": instrument,
        "direction": direction,
        "amount_currency": amount,
        "period": period,
        "metric": metric,
        "independent_origin": independent,
    }


def assess_corroboration(
    kind: str,
    item: Dict[str, Any],
    citations: List[Dict[str, Any]],
    primary: Dict[str, Any],
    age_fn,
    max_gap_days: int,
) -> Dict[str, Any]:
    """
    Hitung sumber yang benar-benar mengonfirmasi klaim. Sumber utama dihitung 1; sitasi lain hanya dihitung bila
    ke-6 dimensinya MATCH, dan paling banyak satu per penerbit.
    """
    primary_age = age_fn(str(primary.get("published") or ""))
    primary_origin = citation_origin(primary)
    confirmed: Set[str] = set()
    origins: Set[str] = {primary_origin} if primary_origin else set()
    best: Optional[Dict[str, Any]] = None
    best_score = -1

    for cit in citations:
        if cit is primary or (cit.get("url") and cit.get("url") == primary.get("url")):
            continue
        origin = citation_origin(cit)
        checks = evaluate_citation(
            kind, item, primary, cit, primary_age, age_fn(str(cit.get("published") or "")), max_gap_days
        )
        if checks["instrument"] == MATCH and origin:
            origins.add(origin)
        score = sum(1 for v in checks.values() if v == MATCH)
        if score > best_score:
            best_score, best = score, {"url": cit.get("url"), "checks": checks}
        if score == len(CLAIM_DIMENSIONS) and origin not in confirmed:
            confirmed.add(origin)

    return {
        "corroborating_sources": (1 if primary else 0) + len(confirmed),
        "unique_root_domains": len(origins),
        "source_origin": primary_origin,
        "best_corroboration": best,
    }
