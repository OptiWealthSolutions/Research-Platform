"""Sorted sheets per article for macro analysis (tables `article_briefs`,
`brief_items`).

The analysis LLMs used to read headlines and stack facts. This module reads
the article itself (full text when it can be read, `fulltext.fetch_with_access`),
has a local LLM file what it says, keeps only what the text really says, and
groups the articles that report the same thing. The read side
(`aggregate`, served at `/mcp/article_briefs` and `/api/briefs`) gives, for a
window and a zone / asset, the groups sorted by importance then date, the
facts, the desks' opinions per institution and the gap between the desks and
the text tone.

Rules (each one is enforced in code, not asked of the LLM):

* **Nothing from a text not read.** The LLM sees the text that was read and
  nothing else; `text_access` (full | paywall | abstract) travels with every
  item. A paywalled article only gives its title and feed abstract.
* **Every item is an exact excerpt.** `quote` must be found in the text read
  (whitespace and typographic quotes normalised); a near miss is replaced by
  the real sentence of the text, otherwise the item is dropped.
* **Numbers are written.** A `fact` needs a number written in its quote;
  `value`, `consensus` and `previous` are kept only if written in the quote
  (same check as `macrofacts.quote_contains_value`, with the k / m / bn
  scaling of the quote). Nothing is derived; `surprise` = value - consensus
  when both are in the quote.
* **Direction only when written.** An item's direction on an asset, and a
  stance, are kept only if the quote mentions the asset (code, currency,
  country, commodity or index word) and carries a directional word of that
  sign (rise / fall, bullish / bearish, support / weigh...). Otherwise the
  asset stays, without direction.
* **An opinion is signed.** `who` is the bank, analyst or official named in
  the text, or the article's own institution when it says "we". An opinion
  with no holder is dropped. The text tone (EmbeddingProp, the engine that
  replaced FinBERT here) is a tone, never an opinion.

Importance 1..3 (documented in `IMPORTANCE_METHOD`, computed in code):
points = source rank (official 2, major press / desk research 1, aggregator 0)
       + surprise vs consensus (large 2, small 1)
       + link with a market driver (rates, inflation, growth, labour, risk,
         energy, metals, liquidity, fx_policy: 1)
       + novelty (first report of its group: 1)
3 if points >= 4, 2 if 2-3, 1 otherwise. A group's importance uses the best
member's points without novelty, plus 1 (the group is one piece of news):
the number of reprises never counts.

Dedup (`regroup`): items are taken in `available_at` order; an item joins the
group of the earliest earlier item (within 72 h) that reports the same thing:
same number written, or same holder and asset for an opinion, with enough
words in common. Membership depends only on earlier items, so groups are
point-in-time safe.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from . import fulltext, fxcalls
from . import macrofacts as mf
from . import sources as catalog
from .timeutil import available_at as pit_available_at, iso_z, utcnow

PROMPT_VERSION = "ab-3"
DEFAULT_MODEL = "lfm3:latest"     # same LFM-3 as macro_facts and the analysis layer
MAX_CHARS_READ = 7000           # characters of the text given to the LLM
GROUP_WINDOW_HOURS = 72
REGROUP_EVERY = 40              # articles filed between two dedup passes during a run
STATS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs",
                          "article_briefs.jsonl")   # one line per pass, written by scripts/article_briefs.py
PASS_LATE_HOURS = 2.0           # loop: one pass per ingestion (30 min) with a 25 min budget
SHEET_LATE_HOURS = 6.0          # no sheet for this long while articles wait = failure

# ---------------------------------------------------------------------------
# closed vocabularies
# ---------------------------------------------------------------------------
ZONES = tuple(fxcalls._CCY) + ("GLB",)
KINDS = ("fact", "opinion", "event")
DIRECTIONS = ("bullish", "bearish", "neutral")
DRIVERS = ("rates", "inflation", "growth", "labour", "risk", "energy", "metals", "liquidity", "fiscal",
           "trade", "fx_policy", "politics", "other")
CORE_DRIVERS = {"rates", "inflation", "growth", "labour", "risk", "energy", "metals", "liquidity", "fx_policy"}

# commodity / index codes (Horacle Hub naming) -> words that name them in a text
COMMODITIES = {
    "XAU/USD": ["gold", "bullion", "xau", "xauusd"],
    "XAG/USD": ["silver", "xag", "xagusd"],
    "WTI": ["wti", "crude", "oil", "usoil", "west texas"],
    "BRENT": ["brent", "ukoil"],
    "NATGAS": ["natural gas", "natgas", "lng", "henry hub", "ttf"],
    "COPPER": ["copper", "hg"],
}
INDICES = {
    "SPX": ["s&p 500", "s&p500", "s&p", "spx", "us500", "spx500", "wall street"],
    "NDX": ["nasdaq", "ndx", "nas100", "us100", "nasdaq 100", "nasdaq-100"],
    "DJI": ["dow jones", "dow", "dji", "us30"],
    "DE40": ["dax", "de40", "ger40"],
    "UK100": ["ftse 100", "ftse", "uk100"],
    "FR40": ["cac 40", "cac", "fr40"],
    "EU50": ["euro stoxx 50", "euro stoxx", "stoxx 50", "eu50", "sx5e", "stoxx"],
    "JP225": ["nikkei 225", "nikkei", "jp225", "nky", "topix"],
    "HK50": ["hang seng", "hk50", "hsi"],
}
_ALIASES = {}
for _code, _words in {**COMMODITIES, **INDICES}.items():
    _ALIASES[_code.lower()] = _code
    for _w in _words:
        _ALIASES.setdefault(_w, _code)
_ALIASES.update({"oil": "WTI", "crude oil": "WTI", "us crude": "WTI", "brent crude": "BRENT", "gold": "XAU/USD",
                 "xau/usd": "XAU/USD", "xag/usd": "XAG/USD", "dxy": "DXY", "dollar index": "DXY",
                 "us dollar index": "DXY"})
NON_FX_ASSETS = tuple(COMMODITIES) + tuple(INDICES)
# market quoting order for FX pairs: the earlier currency is the base
_FX_ORDER = ["EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "NOK", "SEK", "MXN", "CNY", "CNH", "INR", "JPY"]
_FLIP = {"bullish": "bearish", "bearish": "bullish", "neutral": "neutral", None: None}


def normalize_asset(raw: Any) -> tuple[Optional[str], bool]:
    """(code, flipped) for an asset written by the LLM, or (None, False).

    FX pairs keep the market quoting order (CHF/USD -> USD/CHF, flipped); a
    single currency maps to the representative pair of `fx_calls` (USD -> DXY,
    EUR -> EUR/USD, JPY -> USD/JPY flipped); commodities and indices map to the
    Hub codes. `flipped` means a direction on `raw` is the opposite on `code`."""
    if not isinstance(raw, str):
        return None, False
    s = raw.strip()
    low = s.lower()
    if low in _ALIASES:
        return _ALIASES[low], False
    up = re.sub(r"[\s\-_.]", "", s.upper())
    if up in ("DXY", "USDX", "DX"):
        return "DXY", False
    m = re.fullmatch(r"([A-Z]{3})/?([A-Z]{3})", up)
    if m:
        a, b = m.group(1), m.group(2)
        if a == "XAU" or a == "XAG":
            return f"{a}/USD", False
        if a in _FX_ORDER and b in _FX_ORDER and a != b:
            if _FX_ORDER.index(a) <= _FX_ORDER.index(b):
                return f"{a}/{b}", False
            return f"{b}/{a}", True
        return None, False
    if up in fxcalls._CCY_SET:
        if up == "USD":
            return "DXY", False
        if up in fxcalls._USD_BASE:
            return f"USD/{up}", True
        return f"{up}/USD", False
    word = fxcalls._WORDS.get(low)
    if word:
        return normalize_asset(word)
    return None, False


def asset_codes() -> list[str]:
    pairs = sorted({f"{a}/{b}" for a in _FX_ORDER for b in _FX_ORDER
                    if a != b and _FX_ORDER.index(a) < _FX_ORDER.index(b)})
    return ["DXY"] + pairs + list(NON_FX_ASSETS)


def _asset_ccys(asset: str) -> list[str]:
    if asset == "DXY":
        return ["USD"]
    if "/" in asset and asset not in ("XAU/USD", "XAG/USD"):
        return asset.split("/")
    return []


_CCY_WORDS = {}
for _w, _c in fxcalls._WORDS.items():
    _CCY_WORDS.setdefault(_c, []).append(_w)
for _w, _c in fxcalls._COUNTRY.items():
    _CCY_WORDS.setdefault(_c, []).append(_w)


def asset_mentioned(asset: str, quote: str) -> bool:
    """The quote names the asset: its code, one of its currencies (code, word
    or country), or the commodity / index word."""
    q = " " + quote.lower() + " "
    if asset.lower() in q or asset.replace("/", "").lower() in q:
        return True
    words = COMMODITIES.get(asset) or INDICES.get(asset)
    if words:
        return any(re.search(r"(?<![\w])" + re.escape(w) + r"(?![\w])", q) for w in words)
    for c in _asset_ccys(asset):
        if re.search(r"(?<![\w])" + c.lower() + r"(?![\w])", q):
            return True
        for w in _CCY_WORDS.get(c, []):
            if re.search(r"(?<![\w])" + re.escape(w) + r"(?![\w])", q):
                return True
    return False


_BULL = re.compile(fxcalls._BULL.pattern[:-3] + r"|support\w*|boost\w*|lift\w*|climb\w*|rise|rises|rising|rose|"
                   r"jump\w*|up\b|strengthen\w*|upward|recover\w*|rebound\w*|advance\w*|bid\b)\b", re.I)
_BEAR = re.compile(fxcalls._BEAR.pattern[:-3] + r"|weigh\w*|pressur\w*|cap\b|caps\b|capped|declin\w*|slid\w*|slide|"
                   r"tumbl\w*|down\b|weaken\w*|hurt\w*|dent\w*|downward|sink\w*|sank|retreat\w*|lose|loses|losing|"
                   r"lost|offered\b|headwind\w*)\b", re.I)
_NEUTRAL = re.compile(r"\b(?:neutral|range[- ]?bound|range|unchanged|sideways|consolidat\w*|flat|steady|stable|"
                      r"hold\w*|held|stay\w*|remain\w*|little changed|mixed)\b", re.I)


def direction_written(direction: Optional[str], quote: str) -> bool:
    if direction == "bullish":
        return bool(_BULL.search(quote))
    if direction == "bearish":
        return bool(_BEAR.search(quote))
    if direction == "neutral":
        return bool(_NEUTRAL.search(quote))
    return False


def zones_in_text(text: str) -> set[str]:
    """Zones named in a text: currency codes / words, countries, central banks."""
    return set(_zones_in_text(text))


_ZONES_CACHE_MAX = 4096
_ZONES_CACHE: OrderedDict[bytes, frozenset[str]] = OrderedDict()
_ZONES_CACHE_LOCK = threading.Lock()


def _zones_in_text(text: str) -> frozenset[str]:
    """Cached by 16-byte blake2b digest so raw article texts are never pinned in RAM."""
    digest = hashlib.blake2b(text.encode("utf-8", errors="ignore"), digest_size=16).digest()
    with _ZONES_CACHE_LOCK:
        hit = _ZONES_CACHE.get(digest)
        if hit is not None:
            _ZONES_CACHE.move_to_end(digest)
            return hit
    out = set()
    for c in fxcalls._SINGLE_RE.findall(text):
        out.add(c)
    for w in fxcalls._WORD_RE.findall(text):
        out.add(fxcalls._WORDS[w.lower()])
    for w in fxcalls._COUNTRY_RE.findall(text):
        out.add(fxcalls._COUNTRY[w.lower()])
    for _s, _e, geo in mf._geo_hits(text):
        if geo and geo in mf.GEO_ZONE:
            out.add(mf.GEO_ZONE[geo])
    out.discard("CNH")
    res = frozenset(z for z in out if z in ZONES)
    with _ZONES_CACHE_LOCK:
        _ZONES_CACHE[digest] = res
        _ZONES_CACHE.move_to_end(digest)
        while len(_ZONES_CACHE) > _ZONES_CACHE_MAX:
            _ZONES_CACHE.popitem(last=False)
    return res


# ---------------------------------------------------------------------------
# source rank
# ---------------------------------------------------------------------------
TIER_LABELS = {1: "official (central bank, statistical office, multilateral)",
               2: "major press, wire, bank / fund research",
               3: "aggregator"}
AGGREGATORS = re.compile(r"seeking alpha|investing|fxstreet|forexlive|nasdaq|calculated risk|yahoo|benzinga|"
                         r"zerohedge|marketscreener|tradingview|action forex|babypips|orbex|marketpulse|marc to market|"
                         r"fxempire|rttnews|currency news|macrobusiness|oilprice", re.I)
_WIRE = re.compile(r"\((?:Reuters|Bloomberg|AP|AFP|Dow Jones)\)|©\s*Reuters|\bReuters\)\s*-|"
                   r"^\s*[A-Z][A-Za-z ,.]{2,40}\((?:Reuters|Bloomberg)\)", re.M)


def source_tier(paper, text: str = "") -> int:
    """1 official > 2 major press / desk research > 3 aggregator. An
    aggregator page that carries a wire story (Reuters byline) counts as 2."""
    cat = catalog.category_of(paper.source)
    if cat in ("central_bank", "multilateral"):
        return 1
    if cat in ("commercial_bank", "fund"):
        return 2
    if cat == "macro_news" and not AGGREGATORS.search(paper.source or ""):
        return 2
    if text and _WIRE.search(text[:600]):
        return 2
    return 3


_DESK_INSTITUTIONS = {(m.get("institution") or "").lower() for m in catalog.META.values()
                      if m.get("category") in ("commercial_bank", "fund", "central_bank", "multilateral")}


def is_desk(holder: Optional[str]) -> bool:
    """A bank, fund, central bank or multilateral (catalog or known desk
    names): its view counts in the desks' consensus. Press and unnamed
    authors are listed apart."""
    if not holder:
        return False
    h = holder.strip()
    if h.lower() in _DESK_INSTITUTIONS:
        return True
    m = mf._INST_RE.search(h)
    return bool(m and len(m.group(1)) >= max(3, len(h) // 3))


def institution_of(paper) -> str:
    meta = catalog.META.get(paper.source) or {}
    return meta.get("institution") or paper.source or ""


# ---------------------------------------------------------------------------
# gate: which articles go to the LLM
# ---------------------------------------------------------------------------
GATE_SKIP_CATEGORIES = ("academic",)
_GATE_NOISE = re.compile(r'^[A-Z0-9_]{3,}\s+-\s+"Dataset|national holiday|^thanksgiving day', re.I)
_MACRO_WORDS = re.compile(
    r"\b(?:central bank\w*|fed\b|federal reserve|fomc|ecb|boe|boj|snb|rba|rbnz|boc\b|pboc|riksbank|norges bank|rbi\b|"
    r"bank of (?:england|japan|canada)|interest rates?|rate (?:cut|hike|decision)s?|policy rate|monetary policy|"
    r"yields?|treasur(?:y|ies)|bunds?|gilts?|jgbs?|bond market|inflation|cpi|pce|hicp|gdp|payrolls?|nfp|"
    r"consumer prices?|prices? index|producer prices?|wages?|earnings growth|"
    r"unemployment|jobless|labou?r market|pmi|retail sales|recession|tariffs?|trade (?:war|deal|deficit|surplus)|"
    r"fiscal|budget deficit|stimulus|dollar|euro\b|yen|sterling|pound|swiss franc|yuan|renminbi|currenc(?:y|ies)|"
    r"forex|exchange rate|[A-Z]{3}/[A-Z]{3}|dxy|gold|silver|oil prices?|crude|brent|wti|opec|natural gas|copper|"
    r"commodit(?:y|ies)|s&p 500|nasdaq|dow jones|dax|ftse|cac 40|stoxx|nikkei|hang seng|risk appetite|"
    r"risk-off|risk-on|safe[- ]haven|liquidity|sovereign|economic growth|economy grew|economy contracted)\b", re.I)
_COMPANY_TITLE = re.compile(
    r"earnings call|transcript|\((?:NYSE|NASDAQ|Nasdaq|TSXV?|LSE|OTC|AMEX|ASX)\s*:|\b(?:NYSE|NASDAQ)\s*:|"
    r"commentary$|dividend|\(rating|stock pick|top picks|buys \$|sells \$|insider|ipo\b|fda\b|"
    r"acquisition|acquires|merger|pro forma|q[1-4] (?:20\d\d )?(?:results|earnings|revenue)|guidance|"
    r"^\w[\w&.' -]{1,40}: (?!.*\b(?:dollar|euro|yen|gold|oil|fed|ecb|inflation|rates?)\b)", re.I)

_COMPANY_STRONG = re.compile(r"delisting|notice (?:from|of)|deficienc|bankruptcy|chapter 11|preferreds?\b|"
                             r"\b(?:inc|corp|ltd|plc|llc)\b\.?|holding company|hotel|gold coast", re.I)


def gate(paper, text: str) -> Optional[str]:
    """None if the article goes to the LLM, else the reason it does not."""
    if catalog.category_of(paper.source) in GATE_SKIP_CATEGORIES:
        return "academic"
    head = f"{paper.title or ''}. {paper.abstract or ''}"
    if _GATE_NOISE.search(head.strip()):
        return "listing_noise"
    if len((text or "").strip()) < 40:
        return "too_short"
    title_hits = _MACRO_WORDS.findall(paper.title or "")
    if catalog.category_of(paper.source) == "macro_news" and (
            _COMPANY_STRONG.search(paper.title or "")
            or (not title_hits and _COMPANY_TITLE.search(paper.title or ""))):
        return "single_company"
    hits = {h.lower() for h in _MACRO_WORDS.findall(f"{paper.title or ''}\n{text[:3000]}")}
    if not title_hits and len(hits) < 2:
        return "not_macro"
    return None


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You copy what a market news excerpt says, for a macro trader. You copy; you never infer and never explain.
Reply with one line of JSON and nothing else:
{"items": [{"kind": "fact", "quote": "<sentence copied from the excerpt>", "who": null, "value": null, "consensus": null, "previous": null, "asset": null, "direction": null, "driver": "<driver>", "horizon": null}]}
Rules:
- kind "fact": a number reported as published or observed (data, rate decision, price move). value = that number, consensus = the expected figure it is compared with, previous = the prior figure.
- kind "opinion": a forecast or view. who = the bank, analyst or official who holds it; "we" means the source named above.
- kind "event": a decision, speech, statement or announcement. who = the actor.
- quote: one sentence copied word for word from the excerpt.
- asset: one of EUR/USD USD/JPY GBP/USD USD/CHF AUD/USD NZD/USD USD/CAD EUR/GBP EUR/JPY EUR/CHF DXY XAU/USD XAG/USD WTI BRENT NATGAS COPPER SPX NDX DJI DE40 UK100 FR40 EU50 JP225 HK50, or null.
- direction: bullish, bearish or neutral only if the quote says the asset rises, falls or holds; else null.
- driver: rates, inflation, growth, labour, risk, energy, metals, liquidity, fiscal, trade, fx_policy, politics or other.
- horizon: the time words of the quote ("next year", "by March") or null.
- At most 4 items. Nothing about economy or markets: {"items": []}"""

CHUNK_CHARS = 1500
MAX_CHUNKS = 5


def chunks(text: str, size: int = CHUNK_CHARS, limit: int = MAX_CHUNKS) -> list[str]:
    """Consecutive excerpts of `text` (<= `size` characters, cut on lines or
    sentences). A small model files a short excerpt reliably; a whole note it
    does not."""
    pieces: list[str] = []
    for line in re.split(r"\n+", text):
        line = line.strip()
        if not line:
            continue
        if len(line) <= size:
            pieces.append(line)
            continue
        cur = ""
        for a, b in mf.segments(line):
            seg = line[a:b].strip()
            if cur and len(cur) + len(seg) + 1 > size:
                pieces.append(cur)
                cur = ""
            cur = f"{cur} {seg}".strip()
        if cur:
            pieces.append(cur)
    out, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 1 > size:
            out.append(cur)
            cur = ""
            if len(out) >= limit:
                break
        cur = f"{cur}\n{piece}".strip()
    if cur and len(out) < limit:
        out.append(cur)
    return out


def build_messages(paper, text: str, part: tuple[int, int] = (1, 1)) -> list[dict]:
    pub = paper.published_date.strftime("%Y-%m-%d") if paper.published_date else "unknown"
    head = f"Source: {institution_of(paper)} ({paper.source}). Published {pub}.\nTitle: {paper.title}\n"
    if part[1] > 1:
        head += f"Excerpt {part[0]} of {part[1]}:\n"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": f"{head}\n{text}"}]


def ollama_settings() -> tuple[str, str]:
    url = os.environ.get("AB_OLLAMA_URL") or os.environ.get("MF_OLLAMA_URL") or "http://127.0.0.1:11434"
    model = os.environ.get("AB_LLM_MODEL") or DEFAULT_MODEL
    return url.rstrip("/"), model


def llm_available(client=None) -> tuple[bool, str]:
    """(ok, detail): Ollama answers and has the model."""
    import httpx
    from . import localllm
    if not localllm.enabled():
        return False, localllm.REASON
    url, model = ollama_settings()
    try:
        c = client or httpx.Client(timeout=5.0)
        names = {m.get("name") for m in c.get(f"{url}/api/tags", timeout=5.0).json().get("models", [])}
    except Exception as e:
        return False, f"ollama unreachable: {type(e).__name__}"
    if model not in names and f"{model}:latest" not in names:
        return False, f"model {model} not pulled"
    return True, model


def _json_closed(buf: str) -> bool:
    """The first top-level JSON object of `buf` is complete."""
    depth, in_str, esc, started = 0, False, False, False
    for ch in buf:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
            started = True
        elif ch == "}":
            depth -= 1
            if started and depth == 0:
                return True
    return False


def call_llm(messages: list[dict], client, timeout: float = 120.0) -> str:
    """Stream the answer and stop as soon as the first JSON object closes:
    LFM-3 tends to comment after its JSON until the token limit."""
    from . import localllm
    if not localllm.enabled():
        raise RuntimeError(localllm.REASON)
    url, model = ollama_settings()
    payload = {"model": model, "messages": messages, "stream": True, "think": False, "keep_alive": "30m",
               "options": {"temperature": 0.0, "num_ctx": 4096, "num_predict": 700,
                           "repeat_penalty": 1.15, "repeat_last_n": 256}}
    buf = ""
    deadline = time.time() + timeout
    with client.stream("POST", f"{url}/api/chat", json=payload, timeout=timeout) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            buf += (chunk.get("message") or {}).get("content", "")
            if chunk.get("done") or ("}" in buf[-8:] and _json_closed(buf)):
                break
            if time.time() > deadline:
                raise TimeoutError("LLM answer too slow")
    return buf


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
class _LLMAsset(BaseModel):
    asset: Any = None
    direction: Optional[str] = None


class _LLMItem(BaseModel):
    kind: str
    quote: str
    who: Optional[str] = None
    value: Optional[float] = None
    consensus: Optional[float] = None
    previous: Optional[float] = None
    assets: list[_LLMAsset] = Field(default_factory=list)
    driver: Optional[str] = None
    horizon: Optional[str] = None

    @field_validator("value", "consensus", "previous", mode="before")
    @classmethod
    def _num(cls, v):
        if isinstance(v, str):
            m = re.search(r"[-+−]?\d+(?:[.,]\d+)?", v)
            return float(m.group(0).replace(",", ".").replace("−", "-")) if m else None
        return v

    asset: Any = None
    direction: Optional[str] = None

    @field_validator("who", "horizon", "driver", "direction", mode="before")
    @classmethod
    def _nullish(cls, v):
        if v is None or (isinstance(v, str) and v.strip().lower() in ("", "null", "none", "n/a", "unknown")):
            return None
        return v if isinstance(v, str) else str(v)

    @field_validator("assets", mode="before")
    @classmethod
    def _assets(cls, v):
        out = []
        for a in v or []:
            out.append({"asset": a} if isinstance(a, str) else a)
        return out

    def all_assets(self) -> list[_LLMAsset]:
        """Nested `assets` and the flat `asset` / `direction` of the chunk prompt."""
        out = list(self.assets)
        if self.asset:
            out.append(_LLMAsset(asset=self.asset, direction=self.direction))
        return out


class _LLMStance(BaseModel):
    asset: Any = None
    stance: Optional[str] = None
    who: Optional[str] = None
    quote: Optional[str] = None


class LLMBrief(BaseModel):
    zones: list[Any] = Field(default_factory=list)
    assets: list[Any] = Field(default_factory=list)
    items: list[_LLMItem] = Field(default_factory=list)
    stances: list[_LLMStance] = Field(default_factory=list)
    recap: Optional[bool] = False

    @field_validator("items", "stances", mode="before")
    @classmethod
    def _drop_bad(cls, v):
        if v is not None and not isinstance(v, list):
            raise ValueError("items / stances must be a list")
        out = []
        for x in v or []:
            if isinstance(x, dict) and set(x) == {"item"} and isinstance(x["item"], dict):
                x = x["item"]                            # {"item": {...}} wrapper
            if isinstance(x, dict) and isinstance(x.get("quote"), str) and x.get("kind"):
                out.append(x)
        return out


def _salvage(raw: str) -> dict:
    """Complete objects of a JSON answer cut by the token limit: every item /
    stance whose object closed is kept, the cut one is dropped."""
    dec = json.JSONDecoder()
    out: dict = {}
    for key in ("zones", "assets"):
        m = re.search(r'"%s"\s*:\s*(\[[^\]]*\])' % key, raw)
        if m:
            try:
                out[key] = json.loads(m.group(1))
            except ValueError:
                pass
    for key in ("items", "stances"):
        m = re.search(r'"%s"\s*:\s*\[' % key, raw)
        if not m:
            continue
        pos, objs = m.end(), []
        while True:
            while pos < len(raw) and raw[pos] in " \n\r\t,":
                pos += 1
            if pos >= len(raw) or raw[pos] != "{":
                break
            try:
                obj, pos = dec.raw_decode(raw, pos)
            except ValueError:
                break
            objs.append(obj)
        out[key] = objs
    if not out.get("items") and not out.get("stances"):
        raise ValueError("unparseable answer")
    out["truncated"] = True
    return out


def parse_json(raw: str) -> dict:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return json.loads(raw)
    except ValueError:
        pass
    i = raw.find("{")
    if i != -1:
        try:                                            # first object only: LFM-3 may comment after it
            obj, _end = json.JSONDecoder().raw_decode(raw, i)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    if True:
        i, j = raw.find("{"), raw.rfind("}")
        if i != -1 and j > i:
            try:
                return json.loads(raw[i:j + 1])
            except ValueError:
                pass
        return _salvage(raw)


_QMAP = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", "\xa0": " "})


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").translate(_QMAP)).strip()


_WORD = re.compile(r"[a-z0-9%$.]+")


def _tokens(s: str) -> list[str]:
    return _WORD.findall(_norm(s).lower())


def locate_quote(quote: str, text: str, ntext: Optional[str] = None) -> tuple[Optional[str], bool]:
    """(exact excerpt of `text`, was_exact). An exact match (normalised
    whitespace / quotes) returns the quote as it stands in the text; a near
    miss (>= 85 % of its words, in a sentence of the text) returns that
    sentence; otherwise (None, False)."""
    q = _norm(quote).strip(" .\"'")
    if len(q) < 12:
        return None, False
    nt = ntext if ntext is not None else _norm(text)
    i = nt.find(q)
    if i == -1:
        i = nt.lower().find(q.lower())
    if i != -1:
        return nt[i:i + len(q)], True
    qt = _tokens(q)
    if len(qt) < 4:
        return None, False
    qs = set(qt)
    best, best_score = None, 0.0
    for a, b in mf.segments(nt):
        seg = nt[a:b].strip()
        if len(seg) < 12:
            continue
        st = set(_tokens(seg))
        score = len(qs & st) / len(qs)
        if score > best_score or (score == best_score and best and len(seg) < len(best)):
            best, best_score = seg, score
    if best and best_score >= 0.85:
        return best[:400], False
    return None, False


_SCALE = re.compile(r"(\d[\d,.]*)\s*(k|m|mn|bn|b|tn|thousand|million|billion|trillion)\b", re.I)
_FACTORS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9,
            "billion": 1e9, "tn": 1e12, "trillion": 1e12}


def written_value(quote: str, value: Optional[float]) -> Optional[float]:
    """`value` as written in `quote` (90000 for "+90k" becomes 90), or None
    if the quote does not contain it."""
    if value is None:
        return None
    if mf.quote_contains_value(quote, value):
        return value
    if mf.quote_contains_value(quote, abs(value)) and value < 0:
        return None                                     # sign not written: not the same number
    for m in _SCALE.finditer(quote):
        f = _FACTORS[m.group(2).lower()]
        for v in mf.number_tokens(m.group(1)):
            if abs(v * f - abs(value)) < 1e-6 * max(1.0, abs(value)):
                return v if value >= 0 else -v
    return None


_INST_ALIASES = {"we": None, "our": None, "us": None, "the author": None, "author": None,
                 "analysts": None, "economists": None, "markets": None, "traders": None, "investors": None}


def canonical_who(who: Optional[str], paper, text: str) -> Optional[str]:
    """Holder of an opinion as named in the text, or the article's own
    institution for "we" / its own name. None if it cannot be tied to the
    text."""
    if not who or not isinstance(who, str):
        return None
    w = _norm(who).strip(" .,'\"")
    if not w or len(w) > 80:
        return None
    inst = institution_of(paper)
    low = w.lower()
    if low in _INST_ALIASES or low in (paper.source or "").lower() or (inst and low in inst.lower()):
        return inst if low not in ("analysts", "economists", "markets", "traders", "investors") else None
    if inst and inst.lower() in low:
        return inst
    m = mf._INST_RE.search(w)
    if m and m.group(1).lower() in text.lower():
        return m.group(1)
    # a person or desk: must be written in the text (surname at least)
    parts = [p for p in re.split(r"[\s,]+", w) if len(p) > 2]
    if parts and any(p.lower() in text.lower() for p in parts[-1:]):
        return w
    return None


class Item(BaseModel):
    kind: str
    quote: str
    who: Optional[str] = None
    value: Optional[float] = None
    consensus: Optional[float] = None
    previous: Optional[float] = None
    surprise: Optional[float] = None
    zones: list[str] = Field(default_factory=list)
    assets: list[dict] = Field(default_factory=list)
    driver: Optional[str] = None
    horizon: Optional[str] = None
    quote_exact: bool = True


class Brief(BaseModel):
    zones: list[str] = Field(default_factory=list)
    assets: list[str] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    stances: list[dict] = Field(default_factory=list)
    recap: bool = False
    rejected: list[dict] = Field(default_factory=list)


def _assets_of(raw_assets, quote: str, rejected: list, *, keep_direction: bool = True) -> list[dict]:
    out, seen = [], set()
    for a in raw_assets:
        code, flipped = normalize_asset(a.asset)
        if not code:
            if a.asset:
                rejected.append({"why": "unknown_asset", "asset": str(a.asset)[:30]})
            continue
        if not asset_mentioned(code, quote):
            rejected.append({"why": "asset_not_named", "asset": code})
            continue
        d = (a.direction or "").lower() or None
        d = d if d in DIRECTIONS else None
        if d and not (keep_direction and direction_written(d, quote)):   # checked as written, before any flip
            rejected.append({"why": "direction_not_written", "asset": code, "direction": d})
            d = None
        if d and flipped:
            d = _FLIP[d]
        if code in seen:
            continue
        seen.add(code)
        out.append({"asset": code, "direction": d})
    return out


_WE_VIEW = re.compile(r"\b(?:we|our)\b[^.;]{0,40}?\b(?:expect\w*|forecasts?|estimate\w*|see|look(?:ing)?\s+for|"
                      r"project\w*|think|believe|anticipate|pencil\w*|outlook|view|call|target\w*|favou?r)\b", re.I)
_BOILERPLATE = re.compile(r"insights team is a group|market education|this (?:story|article) was (?:corrected|updated)|"
                          r"subscribe|newsletter|disclaimer|all rights reserved|cookies?\b|sign up|follow us|"
                          r"click here|read more|related articles?|editor's note|terms of (?:use|service)|"
                          r"(?:written|produced) by .{0,40} at \w+\.com|advertisement", re.I)
_EXPECT_CUE = re.compile(r"expect\w*|consensus|forecast\w*|estimate\w*|poll\w*|survey\w*|anticipat\w*|median|"
                         r"\bexp\.?(?!\w)|f'?cast|predict\w*|projected", re.I)
_PREV_CUE = re.compile(r"\b(?:prior|previous\w*|prev\.?|from|after|last|revised|earlier|preceding|before)\b", re.I)
_PREVIEW_ONLY = re.compile(r"\b(?:data|figures?|print|report|release|reading|numbers?|cpi|gdp|pmi|payrolls?)\b[^.]{0,30}"
                           r"\b(?:is|are)\s+expected\s+to\b", re.I)
_SPECULATIVE = re.compile(r"\b(?:could|can|may|might|should|likely|probably|unlikely|expected\s+to)\b", re.I)


def surprise_of(quote: str, value: Optional[float], consensus: Optional[float]) -> Optional[float]:
    """value - consensus only when one clause of the quote holds both numbers
    and says one is compared with the other ("-0.1% vs +0.2% expected")."""
    if value is None or consensus is None:
        return None
    for a, b in mf.segments(quote):
        seg = quote[a:b]
        if (_ACTUAL_VS.search(seg) and _EXPECT_CUE.search(seg) and mf.quote_contains_value(seg, value)
                and (mf.quote_contains_value(seg, consensus) or written_value(seg, consensus) is not None)
                and not _labelled_prior(seg, consensus)):
            return round(value - consensus, 6)
    return None


def _labelled_prior(seg: str, number: float) -> bool:
    """`number` is written right before "prior" / "previous" in `seg`."""
    for m in re.finditer(r"([-+−]?\d[\d,.]*)\s*%?\s*(?:\(|\b)(?:prior|previous|prev)\b", seg, re.I):
        if number in mf.number_tokens(m.group(1)):
            return True
    return False
_PREVIEW = re.compile(r"\b(?:is|are)\s+(?:expected|forecast|seen|projected|set|due|likely)\s+to\b|\bset\s+to\b|"
                      r"\bexpected\s+to\b|\bwill\b|\bpreview\b|\bahead\s+of\b", re.I)
_ACTUAL_VS = re.compile(r"\bvs\.?\b|\bversus\b|than\s+(?:expected|forecast|anticipated|consensus)|\bbeat\w*|\bmiss\w*|"
                        r"\bcame\s+in\b|\bprinted\b", re.I)


def validate(raw: str | dict, text: str, paper) -> Brief:
    """Strict validation of the LLM answer against the text it read. Raises
    ValueError on malformed JSON or schema; drops (and lists in `rejected`)
    every item that breaks a rule of the module docstring."""
    payload = raw if isinstance(raw, dict) else parse_json(raw)
    try:
        out = LLMBrief.model_validate(payload)
    except ValidationError as e:
        raise ValueError(f"schema: {e.errors()[0].get('msg', '')}") from e
    ntext = _norm(text)
    text_zones = zones_in_text(text)
    rejected: list[dict] = []
    items: list[Item] = []
    seen_quotes = set()
    for x in out.items[:4 * MAX_CHUNKS]:
        kind = (x.kind or "").lower().strip()
        if kind not in KINDS:
            kind = {"stance": "opinion", "forecast": "opinion", "view": "opinion", "data": "fact",
                    "decision": "event", "speech": "event", "announcement": "event"}.get(kind)
        if not kind:
            rejected.append({"why": "kind", "kind": x.kind})
            continue
        quote, exact = locate_quote(x.quote, text, ntext)
        if not quote:
            rejected.append({"why": "quote_not_in_text", "quote": (x.quote or "")[:120]})
            continue
        if _BOILERPLATE.search(quote):
            rejected.append({"why": "boilerplate", "quote": quote[:120]})
            continue
        if quote in seen_quotes:
            continue
        seen_quotes.add(quote)
        value = written_value(quote, x.value)
        consensus = written_value(quote, x.consensus)
        previous = written_value(quote, x.previous)
        if previous is not None and not _PREV_CUE.search(quote):
            previous = None                                        # not said to be the prior figure
        if kind == "fact" and value is None:
            if not mf.number_tokens(quote):
                kind = "event"                          # no number written: not a fact
            elif x.value is not None:
                rejected.append({"why": "value_not_in_quote", "value": x.value, "quote": quote[:120]})
                continue
        if consensus is not None and consensus == value and x.consensus != x.value:
            consensus = None
        who_raw = x.who
        if _WE_VIEW.search(quote):
            kind, who_raw = "opinion", "we"                        # "we expect 3.3%": the source's own view
            consensus = None
        elif kind == "fact" and value is not None and _PREVIEW.search(quote) and not _ACTUAL_VS.search(quote):
            value, consensus = None, value                         # "is expected to show 29.7%": not a print
        if kind == "fact" and value is None and consensus is None and previous is None:
            kind = "event"                                         # no written number left: not a fact
        if (kind in ("fact", "event") and value is None and _SPECULATIVE.search(quote)
                and not _PREVIEW_ONLY.search(quote) and _MACRO_WORDS.search(quote)):
            kind = "opinion"                                       # "DXY can probably consolidate": a view
            if not x.who and catalog.category_of(paper.source) in ("commercial_bank", "fund"):
                who_raw = "we"
        who = canonical_who(who_raw, paper, text)
        if kind == "event" and who and mf._SEES.search(quote) and not _PREVIEW_ONLY.search(quote):
            kind = "opinion"                                       # "Rabobank now expects the RBA to cut"
        if kind == "opinion" and not who:
            rejected.append({"why": "opinion_without_holder", "who": x.who, "quote": quote[:120]})
            continue
        assets = _assets_of(x.all_assets(), quote, rejected)
        zones = sorted(zones_in_text(quote) | {c for a in assets for c in _asset_ccys(a["asset"]) if c in ZONES})
        driver = next((d for d in re.split(r"[\s,/|]+", (x.driver or "").lower()) if d in DRIVERS), "other")
        horizon = (x.horizon or "").strip() or None
        if horizon and (len(horizon) > 60 or _norm(horizon).lower() not in ntext.lower()):
            horizon = None                               # a horizon not written in the text is not kept
        surprise = surprise_of(quote, value, consensus) if kind == "fact" else None
        if kind == "fact" and value is not None and consensus is not None and surprise is None:
            consensus = None                                       # not compared in one clause: not a consensus
        items.append(Item(kind=kind, quote=quote, who=who, value=value if kind == "fact" else value,
                          consensus=consensus, previous=previous, surprise=surprise, zones=zones,
                          assets=assets, driver=driver, horizon=horizon, quote_exact=exact))
    title_zones = zones_in_text(paper.title or "")
    if len(title_zones) == 1:                            # an item of a one-zone article belongs to that zone
        for it in items:
            if not it.zones:
                it.zones = sorted(title_zones)
    stances, seen_st = [], set()
    for it in items:                                     # a signed opinion with a written direction is a stance
        if it.kind != "opinion" or not it.who:
            continue
        for a in it.assets:
            if a.get("direction") and (a["asset"], it.who) not in seen_st:
                seen_st.add((a["asset"], it.who))
                stances.append({"asset": a["asset"], "stance": a["direction"], "holder": it.who, "quote": it.quote})
    for s in out.stances[:12]:
        code, flipped = normalize_asset(s.asset)
        st = (s.stance or "").lower()
        if not code or st not in DIRECTIONS:
            continue
        quote, _exact = locate_quote(s.quote or "", text, ntext)
        if not quote or not asset_mentioned(code, quote) or not direction_written(st, quote):
            rejected.append({"why": "stance_not_written", "asset": code, "stance": st})
            continue
        if flipped:
            st = _FLIP[st]
        holder = canonical_who(s.who, paper, text) or institution_of(paper)
        key = (code, holder)
        if key in seen_st:
            continue
        seen_st.add(key)
        stances.append({"asset": code, "stance": st, "holder": holder, "quote": quote})
    # article zones / assets: what the LLM named AND the text names, plus what items carry
    zones = set()
    for z in out.zones:                                  # tolerated if a model still lists them
        if isinstance(z, str) and z.upper() in text_zones:
            zones.add(z.upper())
    zones |= zones_in_text(paper.title or "")
    for it in items:
        zones.update(it.zones)
    assets = []
    for a in out.assets:
        code, _ = normalize_asset(a)
        if code and asset_mentioned(code, text[:MAX_CHARS_READ]) and code not in assets:
            assets.append(code)
    for it in items:
        for a in it.assets:
            if a["asset"] not in assets:
                assets.append(a["asset"])
    for s in stances:
        if s["asset"] not in assets:
            assets.append(s["asset"])
    if not zones and assets:
        zones = {c for a in assets for c in _asset_ccys(a) if c in ZONES}
    return Brief(zones=sorted(zones), assets=assets, items=items, stances=stances,
                 recap=bool(out.recap), rejected=rejected)


# ---------------------------------------------------------------------------
# importance
# ---------------------------------------------------------------------------
IMPORTANCE_METHOD = {
    "scale": "1 (minor) .. 3 (major); computed in code from four written criteria, never by the LLM",
    "points": {
        "source_rank": "official source (central bank, statistical office, multilateral) 2; major press, wire, "
                       "bank / fund research 1; aggregator 0. A group counts its best-ranked source.",
        "surprise": "fact whose quote gives both the print and the consensus: |actual - consensus| >= "
                    "max(0.2, 10% of |consensus|) -> 2 (large); any non-zero gap -> 1 (small)",
        "market_driver": "item tied to rates, inflation, growth, labour, risk, energy, metals, liquidity or "
                         "fx_policy, with a macro word in its own quote, or naming a traded asset -> 1",
        "universe": "an item with no zone and no traded asset (a company, a foreign economy) scores 0 points",
        "novelty": "first report of its group (or a group taken as a whole) -> 1; a reprise -> 0",
    },
    "mapping": "points >= 4 -> 3; 2-3 -> 2; 0-1 -> 1",
    "group": "importance of a group = mapping(max over its members of points without novelty + 1). The number "
             "of articles that repeat a piece of news never raises its importance.",
    "article": "importance of an article = max over its items (novelty from the dedup groups)",
}
_TIER_POINTS = {1: 2, 2: 1, 3: 0}


def surprise_points(value, consensus) -> int:
    if value is None or consensus is None:
        return 0
    gap = abs(value - consensus)
    if gap < 1e-12:
        return 0
    return 2 if gap >= max(0.2, 0.1 * abs(consensus)) else 1


def in_universe(item) -> bool:
    """The item bears on a zone or an asset we trade (FX, commodities, indices)."""
    return bool([z for z in (item.zones or []) if z in ZONES] or item.assets)


def base_points(item, tier: int) -> int:
    """Importance points without novelty (see IMPORTANCE_METHOD). An item
    outside the traded universe (no zone, no asset) scores 0: level 1."""
    if not in_universe(item):
        return 0
    pts = _TIER_POINTS.get(tier or 3, 0)
    if getattr(item, "kind", None) == "fact":
        pts += surprise_points(item.value, item.consensus)
    if ((item.driver or "") in CORE_DRIVERS and _MACRO_WORDS.search(item.quote or "")) or item.assets:
        pts += 1
    return pts


def to_level(points: int) -> int:
    return 3 if points >= 4 else (2 if points >= 2 else 1)


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------
def store(db, paper, *, status: str, brief: Optional[Brief] = None, reason: Optional[str] = None,
          text_access: Optional[str] = None, chars_read: int = 0, tier: Optional[int] = None,
          model: Optional[str] = None, llm_seconds: Optional[float] = None,
          fetch_seconds: Optional[float] = None) -> None:
    """Replace the sheet of `paper` (idempotent). Caller commits."""
    from .models import ArticleBrief, BriefItem
    db.query(BriefItem).filter(BriefItem.paper_id == paper.id).delete(synchronize_session=False)
    db.query(ArticleBrief).filter(ArticleBrief.paper_id == paper.id).delete(synchronize_session=False)
    av = pit_available_at(paper.published_date, getattr(paper, "published_precision", None),
                          getattr(paper, "created_at", None))
    now = utcnow()
    tier = tier or source_tier(paper)
    imp = None
    if brief is not None:
        for it in brief.items:
            bp = base_points(it, tier)
            db.add(BriefItem(paper_id=paper.id, available_at=av, source_tier=tier, kind=it.kind, quote=it.quote,
                             who=it.who, value=it.value, consensus=it.consensus, previous=it.previous,
                             surprise=it.surprise, zones=it.zones, assets=it.assets, driver=it.driver,
                             horizon=it.horizon, base_points=bp, importance=to_level(bp + 1),
                             created_at=now))
            imp = max(imp or 0, to_level(bp + 1))
    db.add(ArticleBrief(
        paper_id=paper.id, source=paper.source, institution=institution_of(paper), source_tier=tier,
        published_date=paper.published_date, available_at=av, text_access=text_access, chars_read=chars_read,
        status=status, reason=reason, zones=(brief.zones if brief else []), assets=(brief.assets if brief else []),
        stances=(brief.stances if brief else []), recap=int(bool(brief and brief.recap)),
        importance=imp, n_items=len(brief.items) if brief else 0,
        n_rejected=len(brief.rejected) if brief else 0, model=model, prompt_version=PROMPT_VERSION,
        llm_seconds=llm_seconds, fetch_seconds=fetch_seconds, created_at=now))
    paper.brief_at = now


def process(db, paper, client, *, text: Optional[str] = None, access: Optional[str] = None,
            fetch_seconds: Optional[float] = None, use_llm: bool = True) -> dict:
    """Read, gate, ask the LLM, validate and store one article. Never raises."""
    if text is None:
        t0 = time.time()
        text, _src = fulltext.ensure(paper, retry_after_hours=6)
        access = fulltext.access_of(paper)
        fetch_seconds = time.time() - t0
    text = mf.clean_text(text)[:MAX_CHARS_READ] if text else ""
    tier = source_tier(paper, text)
    reason = gate(paper, text)
    if reason:
        store(db, paper, status="gated", reason=reason, text_access=access, chars_read=0, tier=tier,
              fetch_seconds=fetch_seconds)
        return {"status": "gated", "reason": reason}
    if not use_llm:
        return {"status": "skipped_llm"}
    _url, model = ollama_settings()
    t0 = time.time()
    parts = chunks(text)
    merged: list = []
    bad = 0
    for k, part in enumerate(parts, 1):
        try:
            raw = call_llm(build_messages(paper, part, (k, len(parts))), client)
        except Exception as e:
            # LLM slow or absent: nothing stored, the article is retried next run
            return {"status": "llm_error", "reason": type(e).__name__, "seconds": time.time() - t0}
        try:
            merged.extend(LLMBrief.model_validate(parse_json(raw)).items)
        except (ValueError, TypeError, ValidationError):
            bad += 1                                     # one unreadable excerpt; the others still count
    secs = time.time() - t0
    try:
        if bad == len(parts):
            raise ValueError("no excerpt gave readable JSON")
        brief = validate({"items": [m.model_dump() for m in merged]}, text, paper)
    except (ValueError, TypeError) as e:
        store(db, paper, status="invalid", reason=str(e)[:200], text_access=access, chars_read=len(text),
              tier=tier, model=model, llm_seconds=secs, fetch_seconds=fetch_seconds)
        return {"status": "invalid", "reason": str(e)[:80], "seconds": secs}
    status = "ok" if (brief.items or brief.stances) else "empty"
    store(db, paper, status=status, brief=brief, text_access=access, chars_read=len(text), tier=tier,
          model=model, llm_seconds=secs, fetch_seconds=fetch_seconds)
    return {"status": status, "items": len(brief.items), "rejected": len(brief.rejected), "seconds": secs}


# ---------------------------------------------------------------------------
# dedup groups
# ---------------------------------------------------------------------------
_STOP = set("""a an the and or of to in on for at by with from as is are was were be been it its this that these those
than then but not no into over under after before about against between during while will would could may might
can has have had do does did said says say also more most less least very just still new year years month months
week weeks day days per cent percent pct its their his her our we they he she you i which who whom what when where
how there here up down out off so such other some any all each both few many much own same too s t""".split())
_SYN = {"federal": "fed", "reserve": "fed", "fomc": "fed", "inflation": "cpi", "prices": "price", "jobs": "payrolls",
        "nonfarm": "payrolls", "nfp": "payrolls", "employment": "payrolls", "hike": "raise", "hikes": "raise",
        "raised": "raise", "raises": "raise", "cut": "cut", "cuts": "cut", "lowered": "cut", "unemployment": "jobless",
        "gdp": "growth", "economy": "growth", "bps": "bp", "basis": "bp", "points": "point"}


_PHRASES = [(re.compile(p, re.I), r) for p, r in [
    (r"consumer prices? index|consumer price inflation|harmoni[sz]ed index of consumer prices|hicp", " cpi "),
    (r"personal consumption expenditures?", " pce "), (r"gross domestic product", " gdp "),
    (r"non-?farm payrolls?|non-?farm employment", " payrolls "), (r"purchasing managers'? index", " pmi "),
    (r"bank rate|policy rate|deposit (?:facility )?rate|cash rate|funds rate|refinancing rate", " policyrate "),
    (r"unemployment rate|jobless rate", " jobless ")]]
INDICATOR_TOKENS = {"cpi", "pce", "gdp", "growth", "payrolls", "jobless", "pmi", "retail", "wage", "policyrate",
                    "claim", "trade", "deficit", "surplu", "production", "sentiment", "confidence"}


def content_tokens(s: str) -> set[str]:
    out = set()
    s = _norm(s).lower()
    for rx, rep in _PHRASES:
        s = rx.sub(rep, s)
    for t in re.findall(r"[a-z][a-z&]+", s):
        if t in _STOP or len(t) < 3:
            continue
        t = _SYN.get(t, t)
        for suf in ("ing", "ed", "es", "s"):
            if len(t) > 5 and t.endswith(suf):
                t = t[: -len(suf)]
                break
        out.add(t)
    return out


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _numbers(item) -> set[float]:
    return {round(v, 6) for v in mf.number_tokens(item["quote"]) if not (1900 <= v <= 2100)}


def same_news(a: dict, b: dict) -> bool:
    """Do two items report the same thing? (a, b are the dicts built in regroup)."""
    if a["paper_id"] == b["paper_id"]:
        return False
    za, zb = set(a["zones"]), set(b["zones"])
    if za and zb and not (za & zb):
        return False
    j = _jaccard(a["tok"], b["tok"])
    if a["kind"] == "opinion" or b["kind"] == "opinion":
        if a["kind"] != b["kind"]:
            return False
        if not a["who"] or (a["who"] or "").lower() != (b["who"] or "").lower():
            return False
        aa = {x["asset"]: x.get("direction") for x in a["assets"]}
        ab = {x["asset"]: x.get("direction") for x in b["assets"]}
        common = set(aa) & set(ab)
        if common:
            return all(aa[c] == ab[c] or not aa[c] or not ab[c] for c in common) and j >= 0.15
        return j >= 0.4
    na, nb = a["nums"], b["nums"]
    if a["value"] is not None and b["value"] is not None:
        if abs(a["value"] - b["value"]) > 1e-9:
            return False
        shared_indicator = bool(a["tok"] & b["tok"] & INDICATOR_TOKENS)
        return (shared_indicator and bool(za & zb)) or j >= 0.2 or len(na & nb) >= 2
    if na and nb:
        return bool(na & nb) and j >= 0.25
    return j >= 0.45


def regroup(db, days: int = 9) -> dict:
    """Recompute group ids, first-report flags, item importance and article
    novelty / importance for items available in the last `days` days."""
    from .models import ArticleBrief, BriefItem
    since = utcnow() - timedelta(days=days)
    rows = (db.query(BriefItem).filter(BriefItem.available_at >= since)
            .order_by(BriefItem.available_at, BriefItem.id).all())
    win = timedelta(hours=GROUP_WINDOW_HOURS)
    done: list[dict] = []
    for r in [r for r in rows if _BOILERPLATE.search(r.quote or "")]:
        db.delete(r)                                     # page furniture filed by an older version
    rows = [r for r in rows if not _BOILERPLATE.search(r.quote or "")]
    for r in rows:
        d = {"id": r.id, "paper_id": r.paper_id, "kind": r.kind, "who": r.who, "zones": r.zones or [],
             "assets": r.assets or [], "value": r.value, "quote": r.quote, "at": r.available_at,
             "tok": content_tokens(r.quote), "row": r}
        d["nums"] = _numbers(d)
        gid, first = None, True
        for e in done:                                   # earliest match wins
            if r.available_at and e["at"] and r.available_at - e["at"] > win:
                continue
            if same_news(e, d):
                gid, first = e["gid"], False
                break
        d["gid"] = gid or f"g{r.id}"
        r.base_points = base_points(r, r.source_tier)    # method changes apply without a new LLM call
        r.group_id = d["gid"]
        r.is_first = int(first)
        r.importance = to_level((r.base_points or 0) + (1 if first else 0))
        done.append(d)
    by_paper: dict[str, list] = {}
    for d in done:
        by_paper.setdefault(d["paper_id"], []).append(d["row"])
    if by_paper:
        for b in db.query(ArticleBrief).filter(ArticleBrief.paper_id.in_(list(by_paper))).all():
            its = by_paper[b.paper_id]
            b.novelty = "repeat" if (b.recap or not any(i.is_first for i in its)) else "new"
            b.importance = max(i.importance or 1 for i in its)
    db.commit()
    return {"items": len(done), "groups": len({d["gid"] for d in done})}


# ---------------------------------------------------------------------------
# runs
# ---------------------------------------------------------------------------
def pending(db, *, days: float = 7, limit: Optional[int] = None):
    """Papers of the window with no sheet yet (or re-analysed since), newest first."""
    from sqlalchemy import or_
    from sqlalchemy.orm import defer
    from .models import Paper
    now = utcnow()
    from .models import ArticleBrief
    stale = (db.query(ArticleBrief.paper_id)           # written by an older prompt / gate: redo
             .filter(or_(ArticleBrief.prompt_version.is_(None), ArticleBrief.prompt_version != PROMPT_VERSION)))
    q = (db.query(Paper).options(defer(Paper.full_text))
         .filter(Paper.published_date >= now - timedelta(days=days))
         .filter(Paper.published_date <= now + timedelta(days=1))
         .filter(or_(Paper.brief_at.is_(None), Paper.brief_at < Paper.analyzed_at, Paper.id.in_(stale)))
         .order_by(Paper.published_date.desc()))
    return q.limit(limit).all() if limit else q.all()


def run(db, *, days: float = 7, budget_seconds: Optional[float] = None, max_articles: Optional[int] = None,
        use_llm: bool = True, fetch_workers: int = 6, verbose: bool = False, log=print) -> dict:
    """Process pending articles (newest first) until done, out of budget or
    the LLM stops answering. Texts are fetched in a thread pool ahead of the
    LLM. Returns stats with timings (cost measurement)."""
    import httpx
    from concurrent.futures import ThreadPoolExecutor
    from .database import SessionLocal

    t_start = time.time()
    papers = pending(db, days=days, limit=max_articles)
    stats = {"pending": len(papers), "processed": 0, "ok": 0, "empty": 0, "gated": 0, "invalid": 0,
             "llm_error": 0, "items": 0, "rejected": 0, "llm_seconds": 0.0, "fetch_seconds": 0.0,
             "access": {}, "gate": {}, "stopped": None, "waiting_llm": 0}
    llm_ok = False
    if use_llm:
        from . import localllm
        stats["llm_enabled"] = localllm.enabled()
        llm_ok, detail = llm_available()
        stats["llm"] = detail
        stats["llm_ok"] = llm_ok
        if not llm_ok:
            log(f"[briefs] LLM unavailable ({detail}): texts are fetched, sheets wait for the next run")

    def _fetch(pid: str):
        s = SessionLocal()
        try:
            from .models import Paper
            p = s.get(Paper, pid)
            t0 = time.time()
            text, _src = fulltext.ensure(p, retry_after_hours=6)
            access = fulltext.access_of(p)
            s.commit()
            return pid, text, access, time.time() - t0
        except Exception as e:
            s.rollback()
            return pid, None, None, 0.0 if e else 0.0
        finally:
            s.close()

    consecutive_errors = 0
    with ThreadPoolExecutor(max_workers=fetch_workers) as pool, httpx.Client(timeout=240.0) as client:
        futures = [pool.submit(_fetch, p.id) for p in papers]
        for p, fut in zip(papers, futures):
            if budget_seconds and time.time() - t_start > budget_seconds:
                stats["stopped"] = "budget"
                for f in futures:
                    f.cancel()
                break
            pid, text, access, fsec = fut.result()
            db.refresh(p)
            if text is None:
                text, access = mf.clean_text(f"{p.title}. {p.abstract or ''}"), "abstract"
            stats["fetch_seconds"] += fsec
            stats["access"][access] = stats["access"].get(access, 0) + 1
            try:
                res = process(db, p, client, text=text, access=access, fetch_seconds=fsec,
                              use_llm=use_llm and llm_ok)
                db.commit()
            except Exception as e:                       # one bad article never stops the run
                db.rollback()
                res = {"status": "invalid", "reason": f"{type(e).__name__}: {e}"[:120]}
            st = res["status"]
            if st == "skipped_llm":
                stats["waiting_llm"] += 1               # passed the gate, no LLM to read it
                continue
            stats["processed"] += 1
            stats[st] = stats.get(st, 0) + 1
            if st == "gated":
                stats["gate"][res["reason"]] = stats["gate"].get(res["reason"], 0) + 1
            stats["items"] += res.get("items", 0)
            stats["rejected"] += res.get("rejected", 0)
            if "seconds" in res:
                stats["llm_seconds"] += res["seconds"]
            consecutive_errors = consecutive_errors + 1 if st == "llm_error" else 0
            if st in ("ok", "empty") and (stats["ok"] + stats["empty"]) % REGROUP_EVERY == 0:
                regroup(db)                              # long catch-ups: groups stay current on the way
            if verbose and st != "gated":
                log(f"  [{st:9s}] {res.get('seconds', 0):5.1f}s {res.get('items', 0):2d} it  "
                    f"{p.source[:18]:18s} {p.title[:70]}")
            if consecutive_errors >= 3:
                stats["stopped"] = "llm_errors"
                log("[briefs] 3 LLM errors in a row: stopping, retried next run")
                for f in futures:
                    f.cancel()
                break
    stats["regroup"] = regroup(db)
    stats["wall_seconds"] = round(time.time() - t_start, 1)
    n_llm = stats["ok"] + stats["empty"] + stats["invalid"]
    stats["llm_seconds_per_article"] = round(stats["llm_seconds"] / n_llm, 1) if n_llm else None
    stats["llm_seconds"] = round(stats["llm_seconds"], 1)
    stats["fetch_seconds"] = round(stats["fetch_seconds"], 1)
    stats["error"] = run_failure(stats, use_llm=use_llm)
    return stats


def run_failure(stats: dict, *, use_llm: bool = True) -> Optional[str]:
    """Why a pass failed to produce the sheets it was there for, or None.

    A pass whose LLM is off or unreachable, or whose every LLM call failed,
    is a failure even if it filed gated rows: the articles worth reading got
    no sheet. A pass with nothing to read (all gated, or nothing pending) is
    fine. `--no-llm` passes are never failures."""
    if not use_llm:
        return None
    sheets = stats.get("ok", 0) + stats.get("empty", 0)
    if not stats.get("llm_ok", True):
        return f"LLM unavailable ({stats.get('llm')}): {stats.get('waiting_llm', 0)} articles wait for a sheet"
    tried = sheets + stats.get("invalid", 0) + stats.get("llm_error", 0)
    if tried and not sheets:
        return (f"no sheet written: {stats.get('llm_error', 0)} LLM errors, "
                f"{stats.get('invalid', 0)} invalid answers out of {tried}")
    return None


def disabled_detail(stats: dict) -> str:
    """'briefs: disabled (LOCAL_LLM_ENABLE=0, BRIEFS_DISABLE=1)' from a pass line."""
    why = []
    if stats.get("llm_enabled") is False:
        why.append("LOCAL_LLM_ENABLE=0")
    if stats.get("skipped"):
        why.append(str(stats["skipped"]))
    return f"briefs: disabled ({', '.join(why)})"


def record_skip(reason: str, *, llm_enabled: bool, path: str = STATS_PATH,
                now: Optional[datetime] = None) -> dict:
    """Heartbeat line for a pass the ingestion loop did not start (BRIEFS_DISABLE):
    health then says `disabled`, not `error: no pass since ...`."""
    line = {"at": (now or utcnow()).strftime("%Y-%m-%dT%H:%M:%SZ"), "skipped": reason,
            "llm_enabled": llm_enabled, "error": None}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass
    return line


def last_pass(path: str = STATS_PATH) -> Optional[dict]:
    """The stats line of the last pass (scripts/article_briefs.py), or None."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 16384))
            lines = [ln for ln in f.read().decode("utf-8", "replace").splitlines() if ln.strip()]
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None


def health(db, now: Optional[datetime] = None, *, stats_path: str = STATS_PATH) -> dict:
    """Is the sheet producer alive? Judged from what it wrote (table + last
    pass line), never from this process' environment: the API does not run
    the job and does not share its launchd variables.

    status: ok | disabled (by decision: local LLM switched off, or the loop
    skips the sheets with BRIEFS_DISABLE=1, and says so every pass) | error
    (no pass lately, last pass failed, or no sheet for SHEET_LATE_HOURS while
    articles wait)."""
    from sqlalchemy import func
    from .models import ArticleBrief, Paper
    now = now or utcnow()
    last_row = db.query(func.max(ArticleBrief.created_at)).scalar()
    last_sheet = db.query(func.max(ArticleBrief.created_at)).filter(
        ArticleBrief.status.in_(("ok", "empty"))).scalar()
    sheets_24h = (db.query(func.count(ArticleBrief.paper_id))
                  .filter(ArticleBrief.status.in_(("ok", "empty")),
                          ArticleBrief.created_at >= now - timedelta(hours=24)).scalar() or 0)
    waiting = (db.query(func.count(Paper.id))
               .filter(Paper.published_date >= now - timedelta(days=2), Paper.published_date <= now,
                       Paper.brief_at.is_(None)).scalar() or 0)
    lp = last_pass(stats_path)
    lp_at = None
    if lp and lp.get("at"):
        try:
            lp_at = datetime.strptime(lp["at"], "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            lp_at = None
    out = {"status": "ok", "detail": None, "fix": None, "last_pass_at": lp.get("at") if lp else None,
           "last_pass_error": (lp or {}).get("error"), "last_row_at": iso_z(last_row),
           "last_sheet_at": iso_z(last_sheet), "sheets_24h": sheets_24h, "articles_without_sheet_48h": waiting,
           "model": (lp or {}).get("model")}
    plist = "~/Library/LaunchAgents/io.optiwealth.research.ingest.plist"
    if lp_at is None or now - lp_at > timedelta(hours=PASS_LATE_HOURS):
        out.update(status="error",
                   detail=f"no article-briefs pass since {out['last_pass_at'] or 'ever'}",
                   fix=f"ingestion loop running (launchctl print gui/$UID/io.optiwealth.research.ingest)? "
                       f"BRIEFS_DISABLE in {plist}? logs/article_briefs.log")
    elif lp.get("llm_enabled") is False or lp.get("skipped"):
        out.update(status="disabled", detail=disabled_detail(lp),
                   fix=f"by decision (2026-12-01: lfm3 heats the Mac). To turn back on: LOCAL_LLM_ENABLE=1 and no "
                       f"BRIEFS_DISABLE in {plist}, then launchctl bootout + bootstrap")
    elif lp.get("error"):
        out.update(status="error", detail=lp["error"], fix="logs/article_briefs.log; Ollama and the model "
                                                            "(curl 127.0.0.1:11434/api/tags)")
    elif waiting and (last_sheet is None or now - last_sheet > timedelta(hours=SHEET_LATE_HOURS)):
        out.update(status="error",
                   detail=f"no sheet since {out['last_sheet_at'] or 'ever'} while {waiting} articles wait",
                   fix="logs/article_briefs.log")
    return out


def safe_health(db) -> dict:
    """health() for the API: a probe failure is reported, never raised."""
    try:
        return health(db)
    except Exception as e:
        return {"status": "error", "detail": f"health probe failed: {type(e).__name__}: {e}"[:200], "fix": None}


# ---------------------------------------------------------------------------
# read side
# ---------------------------------------------------------------------------
def _ref(pid: str) -> str:
    return "RP-" + pid.replace("-", "")[:8]


def _item_dict(r, paper_meta: dict) -> dict:
    m = paper_meta.get(r.paper_id, {})
    return {"ref": _ref(r.paper_id), "paper_id": r.paper_id, "kind": r.kind, "quote": r.quote, "who": r.who,
            "value": r.value, "consensus": r.consensus, "previous": r.previous, "surprise": r.surprise,
            "assets": r.assets or [], "zones": r.zones or [], "driver": r.driver, "horizon": r.horizon,
            "importance": r.importance, "first_report": bool(r.is_first),
            "available_at": iso_z(r.available_at), "source": m.get("source"), "institution": m.get("institution"),
            "source_tier": r.source_tier, "text_access": m.get("text_access"), "title": m.get("title"),
            "url": m.get("url")}


def _matches(r, zone: Optional[str], asset: Optional[str]) -> bool:
    if asset and asset not in {a.get("asset") for a in (r.assets or [])}:
        return False
    if zone and zone not in (r.zones or []):
        return False
    return True


def aggregate(db, *, hours: float = 24, end: Optional[datetime] = None, zone: Optional[str] = None,
              asset: Optional[str] = None, min_importance: int = 1, kinds: Optional[list[str]] = None,
              strict: bool = False, max_groups: int = 60) -> dict:
    """Groups of the window sorted by importance then date, the desks'
    opinions per asset, and the desks / tone gap. Point-in-time: only items
    whose article was available at `end` (and, with `strict`, whose sheet was
    written by then)."""
    from .models import ArticleBrief, BriefItem, Paper
    end = end or utcnow()
    start = end - timedelta(hours=hours)
    if asset:
        asset = normalize_asset(asset)[0] or asset.upper()
    zone = zone.upper() if zone else None
    # items of the window, plus the earlier ones of their groups (to show first report)
    q = (db.query(BriefItem).filter(BriefItem.available_at > start - timedelta(hours=GROUP_WINDOW_HOURS))
         .filter(BriefItem.available_at <= end))
    if strict:
        q = q.filter(BriefItem.created_at <= end)
    rows = q.order_by(BriefItem.available_at, BriefItem.id).all()
    pids = {r.paper_id for r in rows}
    meta = {}
    if pids:
        for p, b in (db.query(Paper, ArticleBrief).join(ArticleBrief, ArticleBrief.paper_id == Paper.id)
                     .filter(Paper.id.in_(list(pids))).all()):
            meta[p.id] = {"source": p.source, "institution": b.institution, "text_access": b.text_access,
                          "title": p.title, "url": p.source_url or p.pdf_url,
                          "tone_label": p.sentiment_label, "tone_score": p.sentiment_score,
                          "tone_engine": p.analysis_engine, "stances": b.stances or [],
                          "available_at": b.available_at, "created_at": b.created_at}
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r.group_id or f"g{r.id}", {"members": [], "in_window": False, "match": False})
        g["members"].append(r)
        if r.available_at and r.available_at > start:
            g["in_window"] = True
            if _matches(r, zone, asset) and (not kinds or r.kind in kinds):
                g["match"] = True
    out_groups = []
    for gid, g in groups.items():
        if not (g["in_window"] and g["match"]):
            continue
        mem = g["members"]
        first = mem[0]
        best = max(mem, key=lambda r: ((r.base_points or 0), -(r.source_tier or 3)))
        level = to_level(max(r.base_points or 0 for r in mem) + 1)
        if level < min_importance:
            continue
        srcs, seen = [], set()
        for r in mem:
            m = meta.get(r.paper_id, {})
            if r.paper_id in seen:
                continue
            seen.add(r.paper_id)
            srcs.append({"ref": _ref(r.paper_id), "source": m.get("source"), "institution": m.get("institution"),
                         "source_tier": r.source_tier, "text_access": m.get("text_access"),
                         "available_at": iso_z(r.available_at), "url": m.get("url")})
        assets = {}
        for r in mem:
            for a in r.assets or []:
                assets.setdefault(a["asset"], set())
                if a.get("direction"):
                    assets[a["asset"]].add(a["direction"])
        out_groups.append({
            "group_id": gid, "importance": level, "kind": best.kind, "headline": best.quote,
            "who": best.who, "first_seen": iso_z(first.available_at), "last_seen": iso_z(mem[-1].available_at),
            "first_in_window": bool(first.available_at and first.available_at > start),
            "zones": sorted({z for r in mem for z in (r.zones or [])}),
            "assets": [{"asset": k, "directions_written": sorted(v)} for k, v in assets.items()],
            "n_sources": len(srcs), "sources": srcs,
            "items": [_item_dict(r, meta) for r in mem],
            "_sort": (level, max(r.available_at for r in mem)),
        })
    out_groups.sort(key=lambda g: (g["_sort"][0], g["_sort"][1]), reverse=True)
    for g in out_groups:
        g.pop("_sort")
    # desks' opinions per asset: latest view of each holder in the window
    views: dict[str, dict[str, dict]] = {}
    for r in rows:
        if not (r.available_at and r.available_at > start) or r.kind != "opinion" or not r.who:
            continue
        if zone and zone not in (r.zones or []):
            continue
        for a in r.assets or []:
            if not a.get("direction") or (asset and a["asset"] != asset):
                continue
            views.setdefault(a["asset"], {})[r.who] = {"holder": r.who, "view": a["direction"],
                                                     "ref": _ref(r.paper_id), "quote": r.quote,
                                                     "available_at": iso_z(r.available_at), "kind": "opinion"}
    for pid, m in meta.items():
        if not (m["available_at"] and start < m["available_at"] <= end):
            continue
        for s in m["stances"]:
            if asset and s["asset"] != asset:
                continue
            if zone and zone not in _asset_ccys(s["asset"]) and s["asset"] not in NON_FX_ASSETS:
                continue
            if zone and s["asset"] in NON_FX_ASSETS:
                continue
            views.setdefault(s["asset"], {})[s["holder"]] = {"holder": s["holder"], "view": s["stance"],
                                                           "ref": _ref(pid), "quote": s["quote"],
                                                           "available_at": iso_z(m["available_at"]),
                                                           "kind": "stance"}
    # tone of the articles that cite each asset (EmbeddingProp, ex-FinBERT): a tone, not a direction
    tone: dict[str, list[float]] = {}
    for pid, m in meta.items():
        if not (m["available_at"] and start < m["available_at"] <= end) or m["tone_score"] is None:
            continue
        cited = {a["asset"] for r in rows if r.paper_id == pid for a in (r.assets or [])}
        cited |= {s["asset"] for s in m["stances"]}
        for a in cited:
            tone.setdefault(a, []).append(float(m["tone_score"]))
    consensus = []
    for a, holders in views.items():
        allv = list(holders.values())
        vs = [v for v in allv if is_desk(v["holder"])]
        others = [v for v in allv if not is_desk(v["holder"])]
        if not vs:
            if others:
                consensus.append({"asset": a, "holders": 0, "bullish": 0, "bearish": 0, "neutral": 0,
                                  "desk_net": None, "tone": None, "gap_desk_minus_tone": None, "views": [],
                                  "other_views": others})
            continue
        bull = sum(v["view"] == "bullish" for v in vs)
        bear = sum(v["view"] == "bearish" for v in vs)
        neu = sum(v["view"] == "neutral" for v in vs)
        net = (bull - bear) / len(vs)
        tl = tone.get(a, [])
        tmean = round(sum(tl) / len(tl), 3) if tl else None
        consensus.append({"asset": a, "holders": len(vs), "bullish": bull, "bearish": bear, "neutral": neu,
                          "desk_net": round(net, 3),
                          "tone": {"mean": tmean, "articles": len(tl)},
                          "gap_desk_minus_tone": round(net - tmean, 3) if tmean is not None else None,
                          "views": sorted(vs, key=lambda v: v["available_at"] or "", reverse=True),
                          "other_views": others})
    consensus.sort(key=lambda c: (-c["holders"], c["asset"]))
    # coverage of the window (what was read / skipped)
    cov_q = (db.query(ArticleBrief.status, ArticleBrief.text_access)
             .filter(ArticleBrief.available_at > start).filter(ArticleBrief.available_at <= end))
    cov = {"sheets": 0, "status": {}, "text_access": {}}
    for st, acc in cov_q.all():
        cov["sheets"] += 1
        cov["status"][st] = cov["status"].get(st, 0) + 1
        if st in ("ok", "empty"):
            cov["text_access"][acc or "?"] = cov["text_access"].get(acc or "?", 0) + 1
    cov["articles_in_window"] = (db.query(Paper.id).filter(Paper.published_date > start - timedelta(days=1))
                                 .filter(Paper.published_date <= end).count())
    return {
        "window": {"start": iso_z(start), "end": iso_z(end), "hours": hours, "strict_point_in_time": strict},
        "filters": {"zone": zone, "asset": asset, "min_importance": min_importance, "kinds": kinds},
        "coverage": cov,
        "count": len(out_groups[:max_groups]), "groups_total": len(out_groups),
        "groups": out_groups[:max_groups],
        "desk_consensus": consensus,
        "method": {
            "importance": IMPORTANCE_METHOD,
            "dedup": "items join the group of the earliest earlier item (<= 72 h) reporting the same thing: same "
                     "number written, or same holder + asset for an opinion, with enough words in common",
            "quotes": "every item is an exact excerpt of the text read; text_access says what was read "
                      "(full | paywall: title + feed abstract | abstract)",
            "directions": "kept only when the quote names the asset and a directional word of that sign",
            "desk_consensus": "latest view of each desk (bank, fund, central bank, multilateral) per asset in the "
                              "window, from signed opinions with a written direction and article stances; "
                              "desk_net = (bullish - bearish) / desks. Press and unnamed authors: other_views.",
            "tone": "mean EmbeddingProp tone score (-1..1, the engine that replaced FinBERT) of the articles "
                    "citing the asset: vocabulary of the text, not a direction on the asset. The gap is "
                    "desk_net - tone mean; read it as a flag, not a signal.",
        },
    }


def brief_dict(db, paper_id: str) -> Optional[dict]:
    """One article's sheet with its items."""
    from .models import ArticleBrief, BriefItem, Paper
    b = db.get(ArticleBrief, paper_id)
    if b is None:
        return None
    p = db.get(Paper, paper_id)
    items = db.query(BriefItem).filter(BriefItem.paper_id == paper_id).order_by(BriefItem.id).all()
    meta = {paper_id: {"source": b.source, "institution": b.institution, "text_access": b.text_access,
                       "title": p.title if p else None, "url": (p.source_url or p.pdf_url) if p else None}}
    return {"ref": _ref(paper_id), "paper_id": paper_id, "title": p.title if p else None,
            "source": b.source, "institution": b.institution, "source_tier": b.source_tier,
            "tier_label": TIER_LABELS.get(b.source_tier), "available_at": iso_z(b.available_at),
            "written_at": iso_z(b.created_at), "text_access": b.text_access, "chars_read": b.chars_read,
            "status": b.status, "reason": b.reason, "zones": b.zones or [], "assets": b.assets or [],
            "stances": b.stances or [], "novelty": b.novelty, "recap": bool(b.recap),
            "importance": b.importance, "model": b.model, "prompt_version": b.prompt_version,
            "llm_seconds": b.llm_seconds, "n_rejected": b.n_rejected,
            "tone": {"label": p.sentiment_label if p else None, "score": p.sentiment_score if p else None,
                     "engine": p.analysis_engine if p else None},
            "items": [_item_dict(r, meta) for r in items]}
