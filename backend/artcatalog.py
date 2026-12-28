"""Catalogue of every article of the last N hours, for an LLM to pick from.

`/mcp/articles_catalog` lists, one line per article, what an analysis LLM
(Claude, Gemini) needs to choose the 20-40 articles worth reading in full:
source and category, a type, the zones and assets named, what text can be
read, a macro relevance score and the nearest themes, and the articles that
report the same event. The LLM then reads its picks with `paper_fulltext`.

Score: the importance of the news engine (backend/newsengine.py), the only scorer
of the platform. For an article it has not read yet, a stand-in: cosine of the
256 d vector to the prototype sentences THEMES and ZONE_PROTOS (score_of), marked
score_basis = prototypes. The same cached vectors (`paper_embeddings`) group the
duplicates.

Type: the source category first (central bank -> cb, bank / fund research ->
opinion, academic -> research), then opinion words of the title (outlook,
preview, why, could...), then the nearest theme (data, cb, policy, flows,
supply, geo, market, company, other). See TYPE_HELP.

Duplicates: an article joins the group of an earlier article (within
DUP_HOURS) when it has the same title, or when its vector is close to the
group's FIRST report: cosine >= DUP_COS, >= DUP_COS_NUMBER if the two titles
share a number (2.2%, 0.5...), >= DUP_COS_SHEET if their article sheets
(articlebriefs) put an item in the same group. Comparing with the first report only avoids chains
(A~B, B~C, A!~C). Groups are formed in time order.

Point-in-time: an article is listed if its `available_at` (timeutil) falls in
the window; `end` moves the window back.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Optional

import numpy as np
from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import defer

from . import articlebriefs as ab
from . import fulltext, fxcalls
from . import newsengine as ne
from . import sources as srcs
from .timeutil import available_at as pit_available_at, iso_z, utcnow

log = logging.getLogger(__name__)

EMBED_CHARS = 500
PROTO_VERSION = "c2"
ZONE_WEIGHT = 0.35
NOISE_PENALTY = 1.0
SCORE_LO = 0.45
SCORE_HI = 0.95
DUP_COS = 0.85
DUP_COS_NUMBER = 0.60      # the two titles share a number (2.2%, 0.5)
DUP_COS_SHEET = 0.75       # the two article sheets share an item group
DUP_HOURS = 48

# theme -> (type, weight, prototypes). Weight < 0: non-macro family.
THEMES: dict[str, tuple[str, float, list[str]]] = {
    "inflation": ("data", 1.0, [
        "Consumer price inflation rose more than expected in November; core CPI accelerated",
        "Euro zone inflation slowed to 2.1% year on year, HICP flash estimate",
        "PCE price index, producer prices and wage growth keep inflation pressures high",
    ]),
    "growth": ("data", 1.0, [
        "GDP grew at an annualized rate of 2.2% in the third quarter, faster than expected",
        "Manufacturing and services PMI showed activity contracted, recession fears grow",
        "Retail sales, industrial production and consumer spending data for the economy",
    ]),
    "labour": ("data", 1.0, [
        "Nonfarm payrolls rose by 150,000 jobs and the unemployment rate ticked up",
        "Jobless claims, wage growth and the labour market cooled",
    ]),
    "central_bank": ("cb", 1.0, [
        "The central bank cut interest rates by 25 basis points and signalled further easing",
        "Fed, ECB, Bank of England and Bank of Japan policymakers signal the next rate move",
        "Central bank governor speech on the monetary policy outlook and inflation",
    ]),
    "rates": ("market", 0.95, [
        "Treasury yields rose as traders pared bets on rate cuts; bond market selloff",
        "Government bond yields, bunds, gilts and JGBs, yield curve steepening",
    ]),
    "fx": ("market", 0.95, [
        "The US dollar strengthened; EUR/USD fell and the yen weakened",
        "Currency markets, exchange rate moves, FX intervention and carry trades",
    ]),
    "energy": ("supply", 0.9, [
        "Oil prices rose after OPEC+ agreed to extend output cuts; Brent and WTI crude",
        "Natural gas and LNG supply disruption pushes energy prices higher",
    ]),
    "metals": ("market", 0.85, [
        "Gold prices hit a record as safe-haven demand rose; silver and copper also gained",
    ]),
    "trade": ("policy", 0.95, [
        "New tariffs escalate the trade war; trade deal negotiations between the US and China",
        "Exports, imports and the trade balance; global supply chains and trade policy",
    ]),
    "fiscal_politics": ("policy", 0.9, [
        "Government budget deficit, fiscal stimulus, tax plans and public debt",
        "Election result and coalition talks change the political and fiscal outlook",
    ]),
    "geopolitics": ("geo", 0.9, [
        "War and military escalation, sanctions and geopolitical tensions weigh on markets",
        "Russia Ukraine ceasefire talks, Middle East conflict, China Taiwan tensions",
    ]),
    "flows_risk": ("flows", 0.85, [
        "Global stocks fell in a risk-off move as investors sought safe havens",
        "Fund flows, investor positioning and capital outflows from emerging markets",
        "Stock indexes rallied: S&P 500 futures, European and China stocks rose on stimulus hopes",
    ]),
    "financial_stability": ("policy", 0.85, [
        "Financial stability report warns on bank funding, credit spreads and private credit risks",
    ]),
    "housing": ("data", 0.85, [
        "Home prices, mortgage rates, housing starts and the property market",
    ]),
    "research": ("research", 0.75, [
        "Working paper: an econometric model of monetary policy transmission and inflation expectations",
    ]),
    "company": ("company", -1.0, [
        "Company quarterly earnings beat estimates, revenue guidance raised, shares jumped",
        "Analyst upgrades the stock to buy with a new price target; dividend announced",
        "The company announced an acquisition, product launch and CEO appointment",
    ]),
    "crypto": ("other", -1.0, [
        "Bitcoin and crypto token prices; ether, stablecoins and blockchain projects",
    ]),
    "lifestyle": ("other", -1.0, [
        "Personal finance tips, holiday shopping deals, travel, retirement savings advice",
    ]),
}

ZONE_PROTOS: dict[str, str] = {
    "USD": "United States economy, Federal Reserve, US dollar and Treasury yields",
    "EUR": "Euro zone economy, European Central Bank, euro and German bunds",
    "GBP": "UK economy, Bank of England, sterling and gilts",
    "JPY": "Japan economy, Bank of Japan, yen and JGB yields",
    "CHF": "Switzerland economy, Swiss National Bank and the Swiss franc",
    "CAD": "Canada economy, Bank of Canada and the Canadian dollar",
    "AUD": "Australia economy, Reserve Bank of Australia and the Australian dollar",
    "NZD": "New Zealand economy, RBNZ and the New Zealand dollar",
    "CNY": "China economy, People's Bank of China and the yuan",
    "GLB": "Global economy and world financial markets, IMF and OECD outlook",
}

TYPE_HELP = {
    "data": "economic data release or data-driven news",
    "cb": "central bank decision, speech or publication",
    "policy": "fiscal, political, trade or regulatory policy",
    "flows": "risk sentiment, positioning, capital flows",
    "supply": "commodity supply (OPEC, output, inventories, disruptions)",
    "geo": "geopolitics, war, sanctions",
    "opinion": "signed view: bank / fund research, outlook, preview, column",
    "market": "market move (rates, FX, metals, energy prices)",
    "research": "academic or central bank working paper",
    "company": "single company news",
    "other": "outside the macro universe",
}

_OPINION_TITLE = re.compile(
    r"\b(?:outlook|preview|week ahead|what to (?:watch|expect)|why\b|could|should|might|will the|opinion|"
    r"column|commentary|view|views|price forecast|strategy|thoughts|takeaways?|lessons|case for|bull case|bear case)\b|\?",
    re.I)
_SUPPLY = re.compile(r"\b(?:opec\+?|output|production|supply|supplies|inventor(?:y|ies)|stockpiles?|pipeline|refiner\w*|"
                     r"exports?|shipments?|strike|outage|sanction\w*)\b", re.I)
_BYLINE = re.compile(r"\s[-–—]\s*([A-Z][\w&.' ]{1,40})\s*$")
_ASSET_SKIP = {"hg", "cac", "dow", "s&p", "oil", "crude"}


# ---------------------------------------------------------------------------
# embeddings
# ---------------------------------------------------------------------------
def _clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def _paper_ft_head(paper, limit: int = 2000) -> str:
    head = getattr(paper, "_ft_head", None)
    if head is not None:
        return head[:limit]
    ft = getattr(paper, "full_text", None)
    return ft[:limit] if ft else ""


def _paper_ft_len(paper) -> int:
    n = getattr(paper, "_ft_len", None)
    if n is not None:
        return int(n)
    ft = getattr(paper, "full_text", None)
    return len(ft) if ft else 0


def embed_text(paper) -> str:
    head = _clean(paper.abstract)
    if len(head) < 80 and paper.text_source in ("pdf", "html"):
        ft_head = _paper_ft_head(paper, 2000)
        if ft_head:
            head = f"{head} {_clean(ft_head)}".strip()
    title = _clean(paper.title)
    if head.lower().startswith(title.lower()[:60]):
        head = head[len(title):].strip(" .-:")
    return f"{title}. {head[:EMBED_CHARS]}".strip()


def _hash(text: str, model: str) -> str:
    return hashlib.sha1(f"{model}\n{text}".encode()).hexdigest()[:16]


def get_embedder():
    """Shared Qwen embedder of the EmbeddingProp layer without loading the disk HybridIndexes."""
    from . import embedding_engine
    e = embedding_engine.get_embedder()
    return f"{e.settings.embed_model}@{e.settings.embed_dim}", e.embed


try:
    from threadpoolctl import threadpool_limits as _threadpool_limits
except ImportError:                            # optional: same results, slower
    _threadpool_limits = None


def one_blas_thread():
    """Single-threaded BLAS for the many tiny products of the catalogue (45x256
    by 256): the multi-threaded OpenBLAS paid a thread hand-off per product,
    9 s for 7000 articles instead of 15 ms. Same results bit for bit."""
    return _threadpool_limits(1, user_api="blas") if _threadpool_limits else contextlib.nullcontext()


_PROTO_CACHE: dict = {}
PROTO_DISK_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def _proto_file(model: str, texts: list[str]) -> str:
    h = hashlib.sha1("\n".join([model, PROTO_VERSION, *texts]).encode()).hexdigest()[:16]
    return os.path.join(PROTO_DISK_DIR, f"artcatalog_protos_{h}.npy")


def _load_protos(fn: str, n: int) -> Optional[np.ndarray]:
    try:
        got = np.load(fn)
    except (OSError, ValueError):
        return None
    return got if got.shape[0] == n and got.dtype == np.float32 else None


def _save_protos(fn: str, vecs: np.ndarray) -> None:
    try:
        os.makedirs(PROTO_DISK_DIR, exist_ok=True)
        tmp = f"{fn}.{os.getpid()}.tmp.npy"
        np.save(tmp, vecs)
        os.replace(tmp, fn)
    except OSError:
        pass


def prototypes(model: str, embed, persist: bool = False) -> dict:
    """Theme and zone prototype vectors, computed once per process. With
    `persist` (the shared Qwen embedder) they are also kept on disk (data/,
    keyed by a hash of the model name and the texts), so a restarted API does
    not re-embed them on its first call."""
    key = (model, PROTO_VERSION)
    if key not in _PROTO_CACHE:
        names, texts = [], []
        for th, (_t, _w, protos) in THEMES.items():
            for p in protos:
                names.append(("theme", th))
                texts.append(p)
        for z, p in ZONE_PROTOS.items():
            names.append(("zone", z))
            texts.append(p)
        fn = _proto_file(model, texts) if persist else None
        vecs = _load_protos(fn, len(texts)) if fn else None
        if vecs is None:
            vecs = np.asarray(embed(texts), dtype=np.float32)
            if fn:
                _save_protos(fn, vecs)
        _PROTO_CACHE[key] = {"names": names, "vecs": vecs}
    return _PROTO_CACHE[key]


def ensure_vectors(db, papers, *, embed=None, model: Optional[str] = None, budget_seconds: float = 120,
                   batch: int = 32) -> dict[str, np.ndarray]:
    """paper_id -> vector, from the cache or embedded now (within budget)."""
    from .models import PaperEmbedding
    out: dict[str, np.ndarray] = {}
    if not papers:
        return out
    if embed is None:
        model, embed = get_embedder()
    texts = {p.id: embed_text(p) for p in papers}
    cached = {r.paper_id: r for r in db.query(PaperEmbedding)
              .filter(PaperEmbedding.paper_id.in_(list(texts))).all()}
    todo = []
    for pid, t in texts.items():
        r = cached.get(pid)
        if r is not None and r.text_hash == _hash(t, model):
            out[pid] = np.frombuffer(r.vec, dtype=np.float32)
        else:
            todo.append(pid)
    t0 = time.monotonic()
    for i in range(0, len(todo), batch):
        if time.monotonic() - t0 > budget_seconds:
            break
        ids = todo[i:i + batch]
        try:
            vecs = np.asarray(embed([texts[pid] for pid in ids]), dtype=np.float32)
        except Exception:                      # embedder down: the rows stay unscored
            break
        for pid, v in zip(ids, vecs):
            out[pid] = v
        rows = [{"paper_id": pid, "model": model, "dim": int(v.shape[0]), "text_hash": _hash(texts[pid], model),
                 "vec": v.astype(np.float32).tobytes(), "created_at": utcnow()} for pid, v in zip(ids, vecs)]
        ins = sqlite_insert(PaperEmbedding).values(rows)
        try:
            db.execute(ins.on_conflict_do_update(index_elements=["paper_id"], set_={
                k: ins.excluded[k] for k in ("model", "dim", "text_hash", "vec", "created_at")}))
            db.commit()
        except SQLAlchemyError as e:           # base verrouillée : les vecteurs servent à ce passage, le suivant les écrira
            db.rollback()
            log.warning("vecteurs non enregistrés : %s", e)
    return out


def precompute_vectors(db, *, hours: float = 48, budget_seconds: float = 120) -> int:
    """Embed the articles of the last `hours` that have no cached vector yet
    (called at the end of an ingestion pass), so the first catalogue call of
    the API does not wait for the embedder. Returns the vectors available."""
    papers, _start = window_papers(db, hours=hours, end=utcnow())
    if not papers:
        return 0
    model, embed = get_embedder()
    prototypes(model, embed, persist=True)
    return len(ensure_vectors(db, [p for p, _ in papers], embed=embed, model=model,
                              budget_seconds=budget_seconds))


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------
def theme_sims(vec: np.ndarray, protos: dict) -> tuple[dict[str, float], dict[str, float]]:
    sims = protos["vecs"] @ vec
    themes: dict[str, float] = {}
    zones: dict[str, float] = {}
    for (kind, name), s in zip(protos["names"], sims):
        d = themes if kind == "theme" else zones
        d[name] = max(d.get(name, -1.0), float(s))
    return themes, zones


def score_of(themes: dict[str, float], zones: dict[str, float]) -> tuple[float, float]:
    """(raw, score 0-100). See the module docstring."""
    macro = max(themes[t] * w for t, (_ty, w, _p) in THEMES.items() if w > 0)
    best_macro = max(themes[t] for t, (_ty, w, _p) in THEMES.items() if w > 0)
    noise = max(themes[t] for t, (_ty, w, _p) in THEMES.items() if w < 0)
    raw = macro + ZONE_WEIGHT * max(zones.values()) - NOISE_PENALTY * max(0.0, noise - best_macro)
    score = 100.0 * min(1.0, max(0.0, (raw - SCORE_LO) / (SCORE_HI - SCORE_LO)))
    return raw, score


def top_themes(themes: dict[str, float], n: int = 3) -> list[tuple[str, float]]:
    return sorted(themes.items(), key=lambda kv: -kv[1])[:n]


# ---------------------------------------------------------------------------
# lexical columns
# ---------------------------------------------------------------------------
_ASSET_RES: Optional[list[tuple[str, "re.Pattern"]]] = None


def _asset_res() -> list[tuple[str, "re.Pattern"]]:
    """One compiled pattern per commodity / index code: an alternation of its
    words, each bounded by non-word characters (same matches as testing the
    words one by one, compiled once instead of at every call)."""
    global _ASSET_RES
    if _ASSET_RES is None:
        res = []
        for code, words in {**ab.COMMODITIES, **ab.INDICES}.items():
            ws = [w for w in words if w not in _ASSET_SKIP]
            if code == "WTI":
                ws += ["oil price", "oil prices", "crude oil", "crude prices", "crude futures"]
            if ws:
                res.append((code, re.compile(r"(?<![\w])(?:" + "|".join(re.escape(w) for w in ws) + r")(?![\w])")))
        _ASSET_RES = res
    return _ASSET_RES


def assets_in(text: str) -> list[str]:
    """FX pairs, DXY, commodities and indices named in the text."""
    return list(_assets_in(text))


_ASSETS_CACHE_MAX = 4096
_ASSETS_CACHE: OrderedDict[bytes, tuple[str, ...]] = OrderedDict()
_ASSETS_CACHE_LOCK = threading.Lock()


def _assets_in(text: str) -> tuple[str, ...]:
    """Cached by 16-byte blake2b digest so raw article texts are never pinned in RAM."""
    digest = hashlib.blake2b(text.encode("utf-8", errors="ignore"), digest_size=16).digest()
    with _ASSETS_CACHE_LOCK:
        hit = _ASSETS_CACHE.get(digest)
        if hit is not None:
            _ASSETS_CACHE.move_to_end(digest)
            return hit
    out: list[str] = []
    for a, b in fxcalls._PAIR_RE.findall(text):
        if a != b:
            code = ab.normalize_asset(f"{a}/{b}")[0]
            if code and code not in out:
                out.append(code)
    if fxcalls._DXY_RE.search(text) and "DXY" not in out:
        out.append("DXY")
    low = " " + text.lower() + " "
    for code, rx in _asset_res():
        if code not in out and rx.search(low):
            out.append(code)
    res = tuple(out)
    with _ASSETS_CACHE_LOCK:
        _ASSETS_CACHE[digest] = res
        _ASSETS_CACHE.move_to_end(digest)
        while len(_ASSETS_CACHE) > _ASSETS_CACHE_MAX:
            _ASSETS_CACHE.popitem(last=False)
    return res


def zones_of(paper, text: str) -> list[str]:
    z = ab.zones_in_text(text)
    cat = srcs.category_of(paper.source)
    if cat == "central_bank":
        sz = srcs.zone_of(paper.source)
        if sz in ab.ZONES:
            z.add(sz)
    order = list(ab.ZONES)
    return sorted(z, key=lambda c: order.index(c) if c in order else 99)


def access_of(paper) -> tuple[str, int]:
    """(full | abstract | gated | unread, characters readable)."""
    acc = fulltext.access_of(paper)
    if acc == "full":
        ft_len = _paper_ft_len(paper)
        if ft_len > 0:
            return "full", ft_len
    if acc == "paywall":
        return "gated", len(_clean(paper.abstract))
    if acc == "abstract":
        return "abstract", len(_clean(paper.abstract))
    if fulltext.is_paywall_domain(paper.source_url or paper.pdf_url):
        return "gated", len(_clean(paper.abstract))
    return "unread", len(_clean(paper.abstract))


def is_listing_noise(paper) -> bool:
    """Catalogue entries that are not articles (Eurostat dataset updates...)."""
    return bool(ab._GATE_NOISE.search(f"{paper.title or ''}. {paper.abstract or ''}".strip()))


def type_of(paper, top: Optional[str], themes: Optional[dict[str, float]] = None) -> str:
    cat = srcs.category_of(paper.source)
    title = paper.title or ""
    if is_listing_noise(paper):
        return "other"
    if cat == "academic" or top == "research":
        return "research"
    if cat == "central_bank":
        return "cb"
    if cat in ("commercial_bank", "fund"):
        return "opinion"
    if ab._COMPANY_STRONG.search(title):
        return "company"
    if _OPINION_TITLE.search(title):
        return "opinion"
    m = _BYLINE.search(title)                  # "Fed: three hikes expected - Deutsche Bank"
    if m and ab.is_desk(m.group(1)):
        return "opinion"
    if top is None:
        return "other"
    ty = THEMES[top][0]
    if top == "energy" and not _SUPPLY.search(title):
        return "market"
    return ty


# ---------------------------------------------------------------------------
# duplicates
# ---------------------------------------------------------------------------
def _title_key(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


_NUM = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?=\s*%|\s*(?:bp|k|m|bn)\b)|(?<![\w.])\d+\.\d+")


def title_numbers(t: str) -> set[str]:
    """Numbers of a title that identify a print (2.2%, 0.5, 150k); bare
    integers and years do not count."""
    return {n.lstrip("+").replace(",", ".") for n in _NUM.findall(t or "")}


_DUP_EPS = 1e-4   # far above the float32 gap between a matrix product and a single dot
_EPOCH = datetime(1970, 1, 1)


def group_duplicates(rows: list[dict], vecs: dict[str, np.ndarray], brief_groups: dict[str, set]) -> None:
    """Sets row['grp'] (ref of the first report) and row['dup_n'] in place.
    Rows are taken in available_at order; a row joins the group whose first
    report is the closest one that qualifies (see the module docstring).

    Speed: the cosines to every earlier first report come from one matrix
    product; only the leaders that could pass the lowest threshold (minus a
    margin) are then compared one by one with the exact dot product of the
    original loop, in the same order, so the groups are the same."""
    rows_t = sorted(rows, key=lambda r: (r["_av"] or datetime.min, r["id"]))
    leaders: list[dict] = []
    by_title: dict[str, str] = {}
    dim = next((v.shape[0] for v in vecs.values()), 0)
    lmat = np.zeros((len(rows_t), dim), dtype=np.float32)   # vectors of the leaders (0 when none)
    lok = np.zeros(len(rows_t), dtype=bool)                  # leader has a vector and a date
    lav = np.zeros(len(rows_t), dtype=np.float64)            # leader available_at (epoch s)
    floor = min(DUP_COS, DUP_COS_NUMBER, DUP_COS_SHEET) - _DUP_EPS
    win = timedelta(hours=DUP_HOURS).total_seconds()
    lo = 0                                                   # first leader still in the window
    for r in rows_t:
        gid = None
        tk = _title_key(r["title"])
        if len(tk) > 12 and tk in by_title:
            gid = by_title[tk]
        v = vecs.get(r["id"])
        if gid is None and v is not None and r["_av"] and leaders:
            n = len(leaders)
            ts = (r["_av"] - _EPOCH).total_seconds()
            # rows come in time order: leaders older than the window never come back
            while lo < n and (not lok[lo] or ts - lav[lo] > win):
                lo += 1
            approx = lmat[lo:n] @ v
            cand = lo + np.flatnonzero(lok[lo:n] & (approx >= floor) & ((ts - lav[lo:n]) <= win))
            if cand.size:
                nums = title_numbers(r["title"])
                bgs = brief_groups.get(r["id"], set())
                best, best_cos = None, -1.0
                for i in cand:                     # leaders in their original order
                    ld = leaders[i]
                    if (r["_av"] - ld["_av"]) > timedelta(hours=DUP_HOURS):
                        continue
                    c = float(v @ vecs[ld["id"]])
                    thr = DUP_COS
                    if nums & ld["_nums"]:
                        thr = min(thr, DUP_COS_NUMBER)
                    if bgs & brief_groups.get(ld["id"], set()):
                        thr = min(thr, DUP_COS_SHEET)
                    if c >= thr and c > best_cos:
                        best, best_cos = ld, c
                if best is not None:
                    gid = best["grp"]
        if gid is None:
            gid = r["ref"]
            r["_nums"] = title_numbers(r["title"])
            i = len(leaders)
            leaders.append(r)
            lv = vecs.get(r["id"])
            if lv is not None and r["_av"]:
                lmat[i], lok[i], lav[i] = lv, True, (r["_av"] - _EPOCH).total_seconds()
        r["grp"] = gid
        by_title.setdefault(tk, gid)
    sizes: dict[str, int] = {}
    for r in rows:
        sizes[r["grp"]] = sizes.get(r["grp"], 0) + 1
    for r in rows:
        r["dup_n"] = sizes[r["grp"]]
        r.pop("_nums", None)


# ---------------------------------------------------------------------------
# catalogue
# ---------------------------------------------------------------------------
def _ref(pid: str) -> str:
    return "RP-" + pid.replace("-", "")[:8]


def window_papers(db, *, hours: float, end: datetime):
    from .models import Paper
    start = end - timedelta(hours=hours)
    rows = (db.query(Paper)
            .options(defer(Paper.full_text))
            .filter(Paper.published_date > start - timedelta(days=1))
            .filter(Paper.published_date <= end + timedelta(days=1))
            .all())
    out = []
    for p in rows:
        av = pit_available_at(p.published_date, p.published_precision, p.created_at)
        if av is not None and start < av <= end:
            out.append((p, av))
    # Fetch only full_text length + first 2000 chars in SQL so full PDFs are never hydrated in RAM.
    if out:
        by_id = {p.id: p for p, _ in out}
        for p in by_id.values():
            p._ft_len = 0
            p._ft_head = ""
        pids = list(by_id)
        for i in range(0, len(pids), 500):
            for pid, flen, fhead in (
                db.query(Paper.id, func.length(Paper.full_text), func.substr(Paper.full_text, 1, 2000))
                .filter(Paper.id.in_(pids[i:i + 500]))
                .filter(Paper.full_text.isnot(None))
                .all()
            ):
                paper = by_id.get(pid)
                if paper is not None:
                    paper._ft_len = int(flen or 0)
                    paper._ft_head = fhead or ""
    return out, start


ASSET_ALIAS = {"NAS100": "NDX", "US100": "NDX", "USTEC": "NDX", "SPX500": "SPX", "US500": "SPX", "US30": "DJI",
               "GER40": "DE40", "DAX": "DE40", "JPN225": "JP225", "XAUUSD": "XAU/USD", "GOLD": "XAU/USD",
               "XAGUSD": "XAG/USD", "USOIL": "WTI", "UKOIL": "BRENT"}


def ticker_legs(ticker: Optional[str]) -> tuple[Optional[list[str]], Optional[str]]:
    """(currencies the news engine reads for this ticker, asset code to look for in the text).
    A currency or an FX pair: its currencies; DXY: USD; anything else: no currency, the asset named."""
    if not ticker:
        return None, None
    t = re.sub(r"[^A-Z0-9]", "", ticker.upper())
    if t == "DXY":
        return ["USD"], "DXY"
    if t in ne.CCY_NAME:
        return [t], None
    if len(t) == 6 and t[:3] in ne.CCY_NAME and t[3:] in ne.CCY_NAME:
        return [t[:3], t[3:]], f"{t[:3]}/{t[3:]}"
    return [], ASSET_ALIAS.get(t, t)


def build(db, *, hours: float = 24, end: Optional[datetime] = None, min_score: float = 0,
          types: Optional[list[str]] = None, zone: Optional[str] = None, limit: Optional[int] = None,
          collapse: bool = False, embed=None, model: Optional[str] = None,
          embed_budget_seconds: float = 120, ticker: Optional[str] = None, min_sel: float = 0) -> dict:
    from .models import BriefItem
    end = end or utcnow()
    legs, asset = ticker_legs(ticker)
    try:
        sref = ne.reference_reads(db)
    except Exception:                          # no model: no selection rank, said in the coverage
        sref = None
    papers, start = window_papers(db, hours=hours, end=end)
    t0 = time.monotonic()
    vecs, protos, embed_error = {}, None, None
    shared = embed is None
    if embed is None:
        try:
            model, embed = get_embedder()
        except Exception as e:                 # Ollama down: say so, catalogue by date
            embed, embed_error = None, f"embedder indisponible ({type(e).__name__}: {e})"[:200]
    if embed is not None:
        try:
            protos = prototypes(model, embed, persist=shared)
            vecs = ensure_vectors(db, [p for p, _ in papers], embed=embed, model=model,
                                  budget_seconds=embed_budget_seconds)
        except Exception as e:                 # embedder down: catalogue by date, no score
            embed_error = f"{type(e).__name__}: {e}"[:200]
    if papers and not vecs and embed_error is None:
        embed_error = ("aucun vecteur : embedder Qwen injoignable (Ollama sur 127.0.0.1:11434 ?) ; "
                       "lignes classées par date, sans score")
    embed_seconds = round(time.monotonic() - t0, 1)

    pids = [p.id for p, _ in papers]
    brief_groups: dict[str, set] = {}
    if pids:
        for pid, gid in (db.query(BriefItem.paper_id, BriefItem.group_id)
                         .filter(BriefItem.paper_id.in_(pids)).filter(BriefItem.group_id.isnot(None)).all()):
            brief_groups.setdefault(pid, set()).add(gid)

    # theme / zone cosines first, single-threaded BLAS (see one_blas_thread):
    # same per-vector product as before, same values
    sims: dict[str, tuple[dict[str, float], dict[str, float]]] = {}
    if protos is not None:
        with one_blas_thread():
            for p, _av in papers:
                v = vecs.get(p.id)
                if v is not None:
                    sims[p.id] = theme_sims(v, protos)

    rows = []
    accs: dict[str, tuple[str, int]] = {}
    for p, av in papers:
        head = f"{p.title or ''}. {_clean(p.abstract)[:800]}"
        if fulltext.access_of(p) == "full":
            ft_snip = _paper_ft_head(p, 800)
            if ft_snip:
                head += " " + ft_snip
        th = raw = score = top = None
        tops: list[tuple[str, float]] = []
        if p.id in sims:
            th, zs = sims[p.id]
            raw, score = score_of(th, zs)
            tops = top_themes(th)
            top = tops[0][0]
            if is_listing_noise(p):            # dataset listings, not articles
                score = 0.0
        # the news engine is the only scorer: the prototypes above stand in only
        # for an article it has not read yet (score_basis says which)
        rd = p.news_read if isinstance(p.news_read, dict) else None
        basis = "prototypes" if score is not None else None
        if rd:
            score, basis, raw = float(rd["importance"]), "moteur", None
            if rd["themes"]:
                tops = [(t["theme"], t["p"]) for t in rd["themes"]]
                top = tops[0][0]
        acc, chars = accs[p.id] = access_of(p)
        meta = srcs.META.get(p.source) or {}
        sel = ne.selection(rd, sref, legs)
        rows.append({
            "id": p.id, "ref": _ref(p.id), "title": _clean(p.title), "url": p.source_url or p.pdf_url,
            "published": iso_z(p.published_date), "available_at": iso_z(av), "_av": av,
            "source": p.source, "institution": meta.get("institution") or p.source,
            "category": srcs.category_of(p.source), "source_tier": ab.source_tier(p),
            "type": type_of(p, top, th),"zones": zones_of(p, head), "assets": assets_in(head),
            "access": acc, "chars": chars,
            "score": round(score, 1) if score is not None else None,
            "raw": round(raw, 4) if raw is not None else None,
            "themes": [{"theme": t, "sim": round(s, 3)} for t, s in tops],
            "score_basis": basis,
            "sentiment": (round(float(p.sentiment_score), 3) if p.sentiment_score is not None else None),
            "sentiment_label": p.sentiment_label,
            "fx": {c: {k: s.get(k) for k in ("score", "label", "z", "error") if k in s}
                   for c, s in ((rd or {}).get("fx") or {}).items()},
            "read": {"status": rd["status"], "basis": rd["basis"], "errors": rd["errors"], "pct": rd.get("pct")} if rd else None,
            "sel": sel["sel"] if sel else None,
            "pcts": {k: sel[k] for k in ("importance", "impact", "risk")} if sel else None,
            "drivers": [{k: x.get(k) for k in ("d", "z", "p", "score", "label")} for x in ((rd or {}).get("drivers") or [])],
        })
    with one_blas_thread():
        group_duplicates(rows, vecs, brief_groups)

    if zone:
        zone = zone.upper()
        rows = [r for r in rows if zone in r["zones"]]
    if types:
        rows = [r for r in rows if r["type"] in types]
    if min_score:
        rows = [r for r in rows if (r["score"] or 0) >= min_score]
    if legs:
        rows = [r for r in rows if any(c in r["fx"] or c in r["zones"] for c in legs) or (asset and asset in r["assets"])]
    elif asset:
        rows = [r for r in rows if asset in r["assets"]]
    if min_sel:
        rows = [r for r in rows if (r["sel"] or 0) >= min_sel]

    # groups ordered by their best selection rank, then score, then latest date; members adjacent
    def skey(r):
        return (-(r["sel"] if r["sel"] is not None else -1), -(r["score"] if r["score"] is not None else -1),
                -(r["_av"].timestamp() if r["_av"] else 0))
    best: dict[str, tuple] = {}
    for r in rows:
        k = skey(r)
        if r["grp"] not in best or k < best[r["grp"]]:
            best[r["grp"]] = k
    rows.sort(key=lambda r: (best[r["grp"]], r["grp"], skey(r)))
    if collapse:
        seen: dict[str, dict] = {}
        out = []
        for r in rows:
            if r["grp"] in seen:
                seen[r["grp"]]["also"].append(r["ref"])
                continue
            r["also"] = []
            seen[r["grp"]] = r
            out.append(r)
        rows = out
    total = len(rows)
    by_type: dict[str, int] = {}
    for r in rows:
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1
    n_groups = len({r["grp"] for r in rows})
    if limit:
        rows = rows[:limit]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r.pop("_av", None)

    cov = {"articles": len(papers), "listed": total, "embedded": sum(1 for p, _ in papers if p.id in vecs),
           "embed_seconds": embed_seconds, "embed_model": model, "embed_error": embed_error,
           "access": {}, "type": by_type, "groups": n_groups,
           "scored": sum(1 for p, _ in papers if isinstance(p.news_read, dict)),
           "errors": sum(1 for p, _ in papers if isinstance(p.news_read, dict) and p.news_read["status"] == "erreur"),
           "total": total, "truncated": max(0, total - len(rows)),
           "selection": ({k: sref.get(k) for k in ("from", "to", "articles", "model")} if sref
                         else "pas de rang de sélection : moteur de news sans référence")}
    for p, _ in papers:
        a, _c = accs[p.id]
        cov["access"][a] = cov["access"].get(a, 0) + 1
    return {"window": {"start": iso_z(start), "end": iso_z(end), "hours": hours},
            "filters": {"min_score": min_score, "types": types, "zone": zone, "collapse": collapse,
                        "ticker": ticker, "legs": legs, "asset": asset, "min_sel": min_sel},
            "coverage": cov, "count": len(rows), "articles": rows, "method": METHOD}


METHOD = {
    "score": ("importance 0-100 of the news engine (backend/newsengine.py): Qwen3-Embedding 1024 d of title, abstract "
              "and body, linear head learnt on labelled articles (mean error about 10 points). score_basis = moteur; "
              "prototypes = not read yet, cosine to theme sentences, another scale. "
              "A ranking aid, not a judgement: the reading LLM decides."),
    "themes": "the 3 most probable themes with their probability (company / crypto / lifestyle are non-macro families)",
    "sentiment": ("risk tone of the article, -1..+1 (positive = risk appetite), NOT the direction of a currency: see fx. "
                  "null with sentiment_label = error when score and tone contradict each other."),
    "fx": "direction of each currency named, -1..+1 (positive = stronger currency); label error = contradictory readings. "
          "z = score x importance in multiples of the usual article of that currency (fixed reference), comparable between articles",
    "read": "status ok | erreur | dataset, basis texte | chapo | titre (what was read), pct = rank of the importance among the articles of the reference period (0-100)",
    "type": TYPE_HELP,
    "access": {"full": "full text stored (paper_fulltext returns it)",
               "abstract": "only the feed abstract could be read",
               "gated": "paywall: title + feed abstract only",
               "unread": "text not fetched yet: paper_fulltext fetches it on first call"},
    "zones": "currencies, countries and central banks named in the title, abstract and start of the text "
             "(+ the zone of a central-bank source)",
    "assets": "FX pairs, DXY, commodities and indices named in the same text",
    "duplicates": (f"same event = same title, or cosine to the group's first report >= {DUP_COS} "
                   f"(>= {DUP_COS_NUMBER} when the titles share a number, >= {DUP_COS_SHEET} when the article sheets share "
                   f"a group), "
                   f"within {DUP_HOURS} h; grp = ref of the first report, dup_n = articles in the group"),
    "sel": ("rank for reading, 0-100 against a fixed reference period (coverage.selection): percentile of the mean of "
            "the importance percentile and the impact percentile. Impact = largest |z| of the article, or with ticker the "
            "|z| of the currencies of that ticker (0 when the engine reads none of them). A ticker the engine does not "
            "read (index, gold, oil): importance alone, articles naming the asset. sel 85 and more = top 15 %."),
    "pcts": ("the three percentiles of the article against the same reference: importance, impact, risk (|risk tone|). "
             "The risk tone is not counted in sel: on 823 labelled articles the top 15 % by |risk tone| held 18 % of "
             "important articles (base 17 %), against 49 % by importance; adding it to the mean lowered that to 37 %."),
    "drivers": ("drivers of the article (closed list: cb central bank, inf inflation, act activity, fis budget and debt, "
                "pol domestic politics, fxi FX intervention, trade tariffs, geo.me Middle East, nrj energy, fin financial "
                "stability), its zone (currency or GLB) and the direction of the driver itself when it is read "
                "(+ tighter / hotter / stronger / more unstable / escalation / tighter supply; never a price). "
                "CSV drv: cb.USD+ = Fed tighter, nrj- = energy supply easier, geo.me = Middle East, direction not read."),
    "order": "groups by best selection rank, then score, then latest date; the members of a group are listed together",
    "read_next": "GET /mcp/paper_fulltext?paper_id=<ref> for each pick (fetches and stores the text if needed)",
}

CSV_COLUMNS = ["rank", "ref", "sel", "score", "type", "themes", "drv", "zones", "assets", "access", "chars", "src", "cat",
               "tier", "pub", "grp", "dup_n", "title", "url"]


def driver_code(x: dict) -> str:
    """cb.USD+ : driver, zone when it has one, direction when it is read (+, -, 0; ? unreadable)."""
    z = f".{x['z']}" if x.get("z") and x["z"] != "GLB" else ""
    sign = {"positive": "+", "negative": "-", "neutral": "0", "error": "?"}.get(x.get("label") or "", "")
    return f"{x['d']}{z}{sign}"


def to_csv(doc: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for r in doc["articles"]:
        pub = (r["available_at"] or "").replace("T", " ")[:16]
        w.writerow([
            r["rank"], r["ref"], "" if r["sel"] is None else r["sel"], "" if r["score"] is None else f"{r['score']:.0f}", r["type"],
            " ".join(f"{t['theme']}:{t['sim']:.2f}" for t in r["themes"]),
            " ".join(driver_code(x) for x in r.get("drivers") or []),
            " ".join(r["zones"]), " ".join(r["assets"]), r["access"], r["chars"],
            r["source"], r["category"], r["source_tier"], pub,
            r["grp"] if r["dup_n"] > 1 else "", r["dup_n"] if r["dup_n"] > 1 else "",
            r["title"][:180], r["url"] or "",
        ])
    return buf.getvalue()
