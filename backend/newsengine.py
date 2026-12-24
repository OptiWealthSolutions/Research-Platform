"""News engine: one reading of each article, made with Qwen3 embeddings only.

Every news article gets, from its title, its abstract and the body when it could
be read (backend/reader.py):

* importance 0-100 (interest for a macro / FX trader);
* theme (18 families, the names of artcatalog.THEMES);
* risk tone -1..+1 (positive = risk appetite);
* direction of each currency it names -1..+1 (positive = stronger currency).
  The question is asked per currency, on the sentences of the body that name it,
  so "EUR/USD falls" reads euro down and dollar up;
* its coordinates in our own space (20 axes learnt from the labels): articles
  close in it share theme, importance and tone.

qwen3-embedding:0.6b (1024 d, Ollama) is frozen; what is learnt is the linear
heads and the projection (scripts/train_news.py, labels in newsengine_data/).
No generative model is called.

THE RULE: a score and its tone always agree, otherwise it is an error.
  1. the label is derived from the score (`label_of`), never stored apart;
  2. the sign is read twice, by a classifier and by a regression fitted apart.
     When they contradict each other the reading is an ERROR: no score, label
     `error`, left out of every average, counted and shown;
     So is a headline that writes the opposite move ("Euro falls"). In a headline about
     one pair, both sides come from the reading of its first currency, with opposite signs;
  3. `check()` raises ScoreToneMismatch on any contradictory pair, and an ORM
     listener applies it to every write of sentiment_score / sentiment_label.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional

import numpy as np
from sqlalchemy import event, inspect, or_

from . import articlebriefs as ab
from . import reader
from . import sources as srcs
from .models import NewsVector, Paper
from .timeutil import iso_z, utcnow

ENGINE = "horacle_news_1"
EMBED_MODEL = "qwen3-embedding:0.6b"
EMBED_NUM_CTX = 2048
EMBED_KEEP_ALIVE = "60s"
DIM = 1024
HEAD_CHARS = 400
BODY_CHARS = 2500
SENT_CHARS = 500
MAX_CCY = 4
DEAD_BAND = 0.25            # |score| below it: no direction
DATA_DIR = Path(__file__).resolve().parent / "newsengine_data"
LOCAL_MODEL = Path(__file__).resolve().parents[1] / "data" / "newsengine" / "model.npz"

CCY_NAME = {"USD": "US dollar", "EUR": "euro", "GBP": "British pound", "JPY": "Japanese yen", "CHF": "Swiss franc",
            "AUD": "Australian dollar", "CAD": "Canadian dollar", "NZD": "New Zealand dollar", "CNY": "Chinese yuan"}
LABELS = ("negative", "neutral", "positive")      # order of the classifier outputs


class ScoreToneMismatch(ValueError):
    """A score and its tone contradict each other."""


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------
def label_of(score: Optional[float]) -> str:
    if score is None:
        return "error"
    if abs(score) < DEAD_BAND:
        return "neutral"
    return "positive" if score > 0 else "negative"


def check(score: Optional[float], label: Optional[str], *, strict: bool = True) -> None:
    """Raise when `label` is not the tone of `score`. strict=False (engines that
    have their own neutral band) only refuses opposite signs."""
    if label is None and score is None:
        return
    if (label == "error") != (score is None):
        raise ScoreToneMismatch(f"score {score!r} et ton {label!r} : un ton sans score est une erreur, et inversement")
    if score is None:
        return
    if not math.isfinite(score) or not -1.0 <= score <= 1.0:
        raise ScoreToneMismatch(f"score hors bornes : {score!r}")
    bad = label != label_of(score) if strict else ((label == "positive" and score <= 0) or
                                                   (label == "negative" and score >= 0))
    if bad:
        raise ScoreToneMismatch(f"score {score:+.2f} et ton « {label} » ne concordent pas")


def signal(s: float, reg: float) -> dict:
    """One checked reading from the two heads: {score, label, check} or an error."""
    s = float(s)
    if abs(s) >= DEAD_BAND and s * reg < 0:
        out = {"score": None, "label": "error", "check": round(float(reg), 3), "raw": round(s, 3),
               "error": f"deux lectures contraires : {s:+.2f} et {reg:+.2f}"}
    else:
        s = round(s, 3)
        out = {"score": s, "label": label_of(s), "check": round(float(reg), 3)}
    check(out["score"], out["label"])
    return out


def against_title(sig: dict, written: int) -> dict:
    """Third check, independent of the embedding: the headline states the opposite move."""
    if written and sig["score"] is not None and sig["label"] != "neutral" and sig["score"] * written < 0:
        return {"score": None, "label": "error", "check": sig["check"], "raw": sig["score"],
                "error": f"le titre écrit {'une hausse' if written > 0 else 'une baisse'}, la lecture dit {sig['score']:+.2f}"}
    return sig


def fx_signals(title: str, raw: dict[str, tuple[float, float]]) -> dict[str, dict]:
    """Checked direction of each currency from its two heads (classifier, regression).
    When the headline is about one pair, one side rises by what the other loses. The move is the one
    read for the first currency: on "AUD/USD rises" the embedding also says "USD up", so averaging
    the two readings cancelled the signal (2 265 labelled headlines: correlation 0.63 with the first
    currency alone, 0.41 with the average)."""
    raw, p = dict(raw), title_pair(title)
    if p and p[0] in raw and p[1] in raw:
        raw[p[1]] = tuple(-v for v in raw[p[0]])
    return {c: against_title(signal(*v), written_direction(title, c)) for c, v in raw.items()}


@event.listens_for(Paper, "before_insert")
@event.listens_for(Paper, "before_update")
def _guard(_mapper, _conn, p):
    st = inspect(p)
    if st.attrs.sentiment_score.history.has_changes() or st.attrs.sentiment_label.history.has_changes():
        check(p.sentiment_score, p.sentiment_label, strict=(p.analysis_engine or "").startswith("horacle_news"))


# ---------------------------------------------------------------------------
# texts
# ---------------------------------------------------------------------------
def clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def body_of(p) -> str:
    if getattr(p, "text_access", None) == "full" and p.full_text and len(p.full_text) > 600:
        return clean(p.full_text)
    return ""


def head_of(p) -> str:
    a = clean(p.abstract)
    return (a if len(a) > 40 else body_of(p))[:HEAD_CHARS]


def basis_of(p) -> str:
    return "texte" if body_of(p) else ("chapo" if len(clean(p.abstract)) > 40 else "titre")


def doc_text(p) -> str:
    return f"{clean(p.title)}. {head_of(p)} {body_of(p)[:BODY_CHARS]}".strip()


def sentences_on(text: str, ccy: str, limit: int = SENT_CHARS) -> str:
    """First sentences of the body that name the currency, its country or its central bank."""
    out = ""
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", text):
        if 30 < len(s) < 500 and ccy in ab.zones_in_text(s):
            if len(out) + len(s) > limit:
                break
            out += s + " "
    return out.strip()


_GLUED = re.compile(r"\b(USD|EUR|GBP|JPY|CHF|AUD|CAD|NZD)(USD|EUR|GBP|JPY|CHF|AUD|CAD|NZD)\b")


def slashed(t: str) -> str:
    """EURUSD -> EUR/USD, so that a pair is recognised however it is written."""
    return _GLUED.sub(r"\1/\2", t)


def fx_text(p, ccy: str) -> str:
    body = slashed(sentences_on(body_of(p)[:12000], ccy) or head_of(p))
    return (f"Instruct: Does this financial news point to a stronger, weaker or unchanged {CCY_NAME[ccy]} ({ccy})?\n"
            f"Query: {slashed(clean(p.title))}. {body}")


def currencies(p) -> list[str]:
    """Currencies the article is about: title first, then abstract, then the zone of an official source."""
    title = ab.zones_in_text(clean(p.title))
    head = ab.zones_in_text(f"{clean(p.title)}. {head_of(p)}")
    out = [c for c in CCY_NAME if c in title] + [c for c in CCY_NAME if c in head and c not in title]
    if srcs.category_of(p.source) in ("central_bank", "multilateral"):
        z = srcs.zone_of(p.source)
        if z in CCY_NAME and z not in out:
            out.insert(0, z)
    return out[:MAX_CCY]


_SUBJECT = {"USD": r"(?:u\.?s\.? )?dollar(?: index)?(?! general| tree)|greenback|usd|dxy", "EUR": r"euro(?! ?(?:zone|area| stoxx))|eur",
            "GBP": r"(?:british )?pound|sterling|cable|gbp", "JPY": r"(?:japanese )?yen|jpy", "CHF": r"swiss franc|franc|chf",
            "AUD": r"australian dollar|aussie(?: dollar)?|aud", "CAD": r"canadian dollar|loonie|cad",
            "NZD": r"new zealand dollar|kiwi(?: dollar)?|nzd", "CNY": r"(?:chinese )?yuan|renminbi|cny"}
_UP = (r"gains?|rises?|rose|climbs?|jumps?|surges?|rall(?:y|ies)|rebounds?|strengthens?|advances?|extends? (?:gains|rally|recovery)|"
       r"bounces?|recovers?|reclaims?|gathers strength|edges? (?:higher|up)|ticks? (?:higher|up)|firms?|hits? (?:a )?(?:[\w-]+[ -])?(?:month|year|week)?s?[ -]?highs?|soars?")
_DOWN = (r"corrects?(?! (?:higher|up|its|the|a)\b)|surrenders?|struggles?|languishes|gives? (?:back|up)|pares? gains|falls?|fell|drops?|slides?|slips?|sinks?|tumbles?|weakens?|declines?|retreats?|eases?|loses?|extends? (?:losses|decline|slide)|"
         r"dives?|plummets?|collapses?|edges? (?:lower|down)|ticks? (?:lower|down)|plunges?|softens?|underperforms?|"
         r"hits? (?:a )?(?:fresh )?(?:[\w-]+[ -])?(?:month|year|week)?s?[ -]?lows?")
_UNDONE = re.compile(r"\b(?:holds?|pares?|trims?|stalls?|halts?|erases?|snaps?|reverses?|surrenders?|pauses?|consoli\w+|after|as)\b", re.I)
_MODAL = re.compile(r"\b(?:if|could|may|might|would|should|will|to|not|no|set|unless|whether|risks?|when)\b|\?", re.I)


def _subject_re(c: str):
    other = {"USD": r"(?<!australian )(?<!canadian )(?<!zealand )(?<!singapore )(?<!kong )(?<!aussie )(?<!kiwi )"}.get(c, "")
    return re.compile(rf"(?<![\w/]){other}(?:{_SUBJECT[c]})(?![\w/])\s+((?:[\w'-]+\s+){{0,2}}?)(?:({_UP})|({_DOWN}))(?!\w)", re.I)


_WRITTEN = {c: _subject_re(c) for c in CCY_NAME}


_PAIR = re.compile(r"\b(USD|EUR|GBP|JPY|CHF|AUD|CAD|NZD|CNY|CNH)\s?/\s?(USD|EUR|GBP|JPY|CHF|AUD|CAD|NZD|CNY|CNH)\b")
_PAIR_MOVE = re.compile(rf"\s+((?:[\w'-]+\s+){{0,2}}?)(?:({_UP})|({_DOWN}))(?!\w)", re.I)
_VERSUS = re.compile(r"\b(?:against|versus|vs\.?)\s+(?:the\s+|a\s+)?(?:[a-z]+\s+)?$", re.I)


def title_pair(title: str) -> Optional[tuple[str, str]]:
    """(base, quote) when the headline is about one pair: EUR/USD, or "euro ... against the US dollar"."""
    t = slashed(clean(title))
    ps = {m.groups() for m in _PAIR.finditer(t)}
    if len(ps) == 1:
        a, b = (x.replace("CNH", "CNY") for x in ps.pop())
        return (a, b) if a != b else None
    if ps:
        return None
    hits = sorted((m.start(), c) for c in CCY_NAME
                  for m in [re.search(rf"(?<![\w/])(?:{_SUBJECT[c]})(?!\w)", t, re.I)] if m)
    if len(hits) >= 2 and _VERSUS.search(t[:hits[-1][0]]):
        return hits[0][1], hits[-1][1]
    return None


def written_direction(title: str, ccy: str) -> int:
    """+1 / -1 when the headline itself says the currency rises / falls ("Euro falls...",
    "EUR/USD drops" for both sides), else 0."""
    t = slashed(clean(title))
    p = title_pair(t)
    if p and ccy in p:
        for m in _PAIR.finditer(t):
            mv = _PAIR_MOVE.match(t, m.end())
            if mv and not (_MODAL.search(mv.group(1) or "") or _UNDONE.search(mv.group(1) or "") or _MODAL.search(t[:m.start()])):
                return (1 if mv.group(2) else -1) * (1 if ccy == p[0] else -1)
    def own(c):
        m = _WRITTEN[c].search(t)
        if not m or _MODAL.search(m.group(1) or "") or _UNDONE.search(m.group(1) or "") or _MODAL.search(t[:m.start()]):
            return 0
        return 1 if m.group(2) else -1
    other = p and ccy in p and (p[1] if ccy == p[0] else p[0])
    return own(ccy) or (-own(other) if other else 0)


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------
class Model:
    """Linear heads + projection, plain arrays (no pickle)."""

    def __init__(self, arrays: dict, meta: dict):
        self.a, self.meta = arrays, meta
        self.themes: list[str] = meta["themes"]
        self.id = meta["id"]

    @staticmethod
    def _softmax(z):
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def _clf(self, head, x):
        return self._softmax(x @ self.a[f"{head}_w"].T + self.a[f"{head}_b"])

    def _reg(self, head, x):
        return x @ self.a[f"{head}_w"] + float(self.a[f"{head}_b"])

    def space(self, x):
        z = x @ self.a["space_w"].T + self.a["space_b"]
        return z / np.maximum(np.linalg.norm(z, axis=1, keepdims=True), 1e-9)

    def documents(self, x) -> list[dict]:
        imp = np.clip(self._reg("imp", x), 0, 100)
        th, rk, rr = self._clf("theme", x), self._clf("risk", x), self._reg("riskreg", x)
        out = []
        for i in range(len(x)):
            top = np.argsort(-th[i])[:3]
            out.append({"importance": round(float(imp[i]), 1),
                        "themes": [{"theme": self.themes[j], "p": round(float(th[i, j]), 2)} for j in top],
                        "risk": signal(rk[i, 2] - rk[i, 0], rr[i])})
        return out

    def directions(self, x) -> list[tuple[float, float]]:
        """Raw values of the two heads; fx_signals() makes the checked readings."""
        p, r = self._clf("fx", x), self._reg("fxreg", x)
        return [(float(p[i, 2] - p[i, 0]), float(r[i])) for i in range(len(x))]


_MODEL: Optional[Model] = None
_MODEL_KEY = None
_LOCK = threading.Lock()


def model_path() -> Path:
    """A model retrained here (data/, not versioned) wins over the one of the repository."""
    return LOCAL_MODEL if LOCAL_MODEL.exists() else DATA_DIR / "model.npz"


def get_model() -> Model:
    global _MODEL, _MODEL_KEY
    fn = model_path()
    key = (str(fn), fn.stat().st_mtime_ns)
    with _LOCK:
        if key != _MODEL_KEY:
            with np.load(fn, allow_pickle=False) as z:
                arrays = {k: z[k] for k in z.files if k != "meta"}
                meta = json.loads(str(z["meta"]))
            _MODEL, _MODEL_KEY = Model(arrays, meta), key
        return _MODEL


def ollama_embed(texts: list[str]) -> np.ndarray:
    """Full 1024 d vectors (the shared embedder truncates to 256 d: less accurate here)."""
    import httpx
    base = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    out = []
    with httpx.Client(base_url=base, timeout=120) as c:
        for i in range(0, len(texts), 16):
            r = c.post(
                "/api/embed",
                json={
                    "model": EMBED_MODEL,
                    "input": texts[i:i + 16],
                    "keep_alive": EMBED_KEEP_ALIVE,
                    "options": {"num_ctx": EMBED_NUM_CTX},
                },
            )
            r.raise_for_status()
            out += r.json()["embeddings"]
    v = np.asarray(out, dtype=np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------
def _hash(t: str) -> str:
    return hashlib.sha1(f"{EMBED_MODEL}\n{t}".encode()).hexdigest()[:16]


def vectors(db, wanted: dict[tuple[str, str], str], embed: Callable) -> dict[tuple[str, str], np.ndarray]:
    """(paper_id, kind) -> vector; kind is `doc` or a currency. Cached in news_vectors."""
    ids = sorted({k[0] for k in wanted})
    have = {}
    for i in range(0, len(ids), 400):
        for r in db.query(NewsVector).filter(NewsVector.paper_id.in_(ids[i:i + 400])):
            have[r.paper_id, r.kind] = r
    out, todo = {}, []
    for k, t in wanted.items():
        r = have.get(k)
        if r is not None and r.text_hash == _hash(t):
            out[k] = np.frombuffer(r.vec, dtype=np.float16).astype(np.float32)
        else:
            todo.append(k)
    if todo:
        vs = np.asarray(embed([wanted[k] for k in todo]), dtype=np.float32)
        for k, v in zip(todo, vs):
            db.merge(NewsVector(paper_id=k[0], kind=k[1], text_hash=_hash(wanted[k]),
                                vec=v.astype(np.float16).tobytes(), created_at=utcnow()))
            out[k] = v
    return out


def current_id() -> str:
    """Identity of a reading: the engine model, and the drivers model when there is one.
    A reading made with another identity is read again (pending)."""
    from . import drivers
    dm = drivers.get_model()
    return f"{get_model().id}+{dm.id}" if dm else get_model().id


def engine_part(model_id: Optional[str]) -> str:
    return (model_id or "").split("+")[0]


def read_texts(docs: list, *, embed: Callable = ollama_embed, db=None) -> list[dict]:
    """The reading of paper-like objects (id, title, abstract, full_text, text_access, source)."""
    from . import drivers
    from .artcatalog import one_blas_thread
    m = get_model()
    ccys = {p.id: currencies(p) for p in docs}
    wanted = {(p.id, "doc"): doc_text(p) for p in docs}
    wanted.update({(p.id, c): fx_text(p, c) for p in docs for c in ccys[p.id]})
    def vec_of(w):
        if db is not None:
            return vectors(db, w, embed)
        keys = list(w)
        return dict(zip(keys, embed([w[k] for k in keys]))) if keys else {}
    v = vec_of(wanted)
    if not docs:
        return []
    mid = current_id()
    pairs = [(p.id, c) for p in docs for c in ccys[p.id]]
    dvec = np.stack([v[p.id, "doc"] for p in docs])
    with one_blas_thread():                        # tiny products: the BLAS pool would spin for nothing
        reads = m.documents(dvec)
        fx = dict(zip(pairs, m.directions(np.stack([v[k] for k in pairs])))) if pairs else {}
        drv = drivers.read(docs, dvec, vec_of)
    for p, r, d in zip(docs, reads, drv):
        r["drivers"] = d
        r["fx"] = fx_signals(p.title, {c: fx[p.id, c] for c in ccys[p.id]})
        r["basis"] = basis_of(p)
        errs = (["risque"] if r["risk"]["label"] == "error" else []) + [c for c, s in r["fx"].items()
                                                                       if s["label"] == "error"]
        r["status"], r["errors"] = ("erreur" if errs else "ok"), errs
        r["model"] = mid
        normalise(r, m.meta.get("norm"))
    return reads


def apply(p, read: dict) -> None:
    """Write the reading on the row. One importance, one tone, everywhere."""
    p.news_read, p.news_model, p.news_scored_at = read, read["model"], utcnow()
    if p.doc_kind == "paper":            # research papers keep their quant applicability
        return
    p.analysis_engine = ENGINE
    p.impact_score = read["importance"]
    p.interest_score = max(1, min(5, round(read["importance"] / 20.0)))
    p.sentiment_score, p.sentiment_label = read["risk"]["score"], read["risk"]["label"]
    check(p.sentiment_score, p.sentiment_label)
    if read["status"] == "dataset":
        p.sentiment_detail, p.asset_impacts = {}, []
        return
    p.sentiment_detail = {"check": read["risk"]["check"]}
    p.area = list(read["fx"]) or ["GLB"]
    word = {"positive": "bullish", "negative": "bearish", "neutral": "neutral"}
    p.asset_impacts = [{"asset": c, "asset_class": "FX", "direction": word[s["label"]], "conviction": abs(s["score"]),
                        "rationale": ""} for c, s in read["fx"].items() if s["label"] != "error"]


# a statistical dataset update is not an article: no tone at all (neither zero nor neutral)
DATASET_READ = {"importance": 0.0, "themes": [], "risk": {"score": None, "label": None, "check": None},
                "fx": {}, "drivers": [], "basis": "titre", "status": "dataset", "errors": []}


def pending(db, *, days: float = 7, limit: Optional[int] = None) -> list[tuple]:
    """(id, title, abstract) of the articles with no reading, read with another model, or whose text came since."""
    since = utcnow() - timedelta(days=days)
    q = (db.query(Paper.id, Paper.title, Paper.abstract).filter(or_(Paper.published_date >= since, Paper.created_at >= since))
         .filter(or_(Paper.news_model.is_(None), Paper.news_model != current_id(),
                     Paper.text_fetched_at > Paper.news_scored_at))
         .order_by(Paper.published_date.desc()))
    return (q.limit(limit) if limit else q).all()


def score_pending(db, *, days: float = 7, limit: Optional[int] = None, budget_seconds: float = 600,
                  embed: Callable = ollama_embed, batch: int = 32, log=print) -> dict:
    t0 = time.monotonic()
    rows = pending(db, days=days, limit=limit)
    mid = current_id()
    stats: Counter = Counter()
    news, sets = [], []
    for pid, title, abstract in rows:
        (sets if reader.is_dataset(title, abstract) else news).append(pid)
    for i in range(0, len(sets), 400):
        for p in db.query(Paper).filter(Paper.id.in_(sets[i:i + 400])):
            apply(p, {**DATASET_READ, "model": mid})
            stats["dataset"] += 1
        db.commit()
        db.expunge_all()                       # thousands of bodies: the session must stay small
    for i in range(0, len(news), batch):
        if time.monotonic() - t0 > budget_seconds:
            stats["reste"] = len(news) - i
            break
        chunk = db.query(Paper).filter(Paper.id.in_(news[i:i + batch])).all()
        for p, r in zip(chunk, read_texts(chunk, embed=embed, db=db)):
            apply(p, r)
            stats[r["status"]] += 1
            stats[f"lu:{r['basis']}"] += 1
        db.commit()
        db.expunge_all()
        if i and i % (batch * 20) == 0:
            log(f"    {i}/{len(news)} notés en {time.monotonic() - t0:.0f} s")
    return {"pending": len(rows), "stats": dict(stats), "seconds": round(time.monotonic() - t0, 1), "model": mid}


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------
MIN_EVENTS = 8
MIN_BLOCKS = 4              # independent groups of articles needed before a sign is stated
BLOCK_HOURS = 6             # same theme, same quarter of a day = one group


def t95(df: int) -> float:
    """97.5 % quantile of Student's law (two-sided 95 % interval)."""
    z = 1.959964
    return (z + (z ** 3 + z) / 4 / df + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / 96 / df ** 2
            + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / 384 / df ** 3)


def block(theme: Optional[str], when: datetime) -> tuple:
    """Group of articles that may tell the same story: their errors are not independent."""
    return theme, when.toordinal() * 24 // BLOCK_HOURS + when.hour // BLOCK_HOURS


def weighted(values: list[tuple]) -> dict:
    """Weighted mean of (score, weight[, group, source]) and its 95 % interval [lo ; hi]. Articles on
    one story move together, and so do those of one outlet: the variance is clustered both ways
    (groups + sources - articles, never under any of the three), with Student's quantile on the
    smaller number of clusters. Checked on two random halves of the outlets, 2026-11-25 to 12-12:
    their gap is covered 95.6 % of the time (77 % with the former independent 90 % margin).
    `sign` is +1 or -1 only when the interval leaves zero out, on MIN_EVENTS articles and MIN_BLOCKS
    clusters; otherwise 0: the sign is not established."""
    n = len(values)
    w = sum(x[1] for x in values)
    if not n or w <= 0:
        return {"n": n, "net": None, "err": None, "lo": None, "hi": None, "sign": 0, "label": "muet"}
    net = sum(x[0] * x[1] for x in values) / w
    u = [(x[1] / w) * (x[0] - net) for x in values]

    def between(pos: int) -> tuple[float, int]:
        tot: dict = defaultdict(float)
        for i, x in enumerate(values):
            tot[x[pos] if len(x) > pos else i] += u[i]
        k = len(tot)
        return sum(v * v for v in tot.values()) * k / max(k - 1, 1), k

    alone = sum(v * v for v in u) * n / max(n - 1, 1)
    (vg, ng), (vs, ns) = between(2), between(3)
    var, g = max(alone, vg, vs, vg + vs - alone), min(ng, ns)
    err = t95(max(g - 1, 1)) * math.sqrt(var)
    lo, hi = net - err, net + err
    sign, lab = 0, "partagé"
    if n < MIN_EVENTS or g < MIN_BLOCKS:
        lab = "trop peu"
    elif lo > 0 or hi < 0:
        sign = 1 if net > 0 else -1
        lab = "hausse" if net > 0 else "baisse"
    return {"n": n, "net": round(net, 3), "err": round(err, 3), "lo": round(max(lo, -1.0), 3), "hi": round(min(hi, 1.0), 3),
            "sign": sign, "label": lab}


# ---------------------------------------------------------------------------
# one scale for every article
# ---------------------------------------------------------------------------
def norm_constants(reads: list[dict]) -> dict:
    """Fixed scale measured on a reference set of readings: per currency, the root mean square of
    score x importance / 100; for the importance, its percentiles. No centring: it would change signs."""
    by = defaultdict(list)
    for r in reads:
        for c, s in (r.get("fx") or {}).items():
            if s.get("score") is not None:
                by[c].append(s["score"] * r["importance"] / 100)
    def rms(v):
        return round(float(np.sqrt(np.mean(np.square(v)))), 4)
    allv = [x for v in by.values() for x in v]
    return {"fx": {c: rms(v if len(v) >= 50 else allv) for c, v in by.items()}, "n": {c: len(v) for c, v in by.items()},
            "importance": [round(float(q), 1) for q in np.percentile([r["importance"] for r in reads], range(101))]}


def normalise(read: dict, norm: Optional[dict]) -> dict:
    """Adds `z` to each direction (score x importance in units of the usual article of that currency,
    sign kept) and `pct` to the article (rank of its importance, 0-100)."""
    if not norm:
        return read
    read["pct"] = int(np.searchsorted(norm["importance"], read["importance"], side="right") - 1) if read["importance"] else 0
    read["pct"] = max(0, min(100, read["pct"]))
    for c, s in read["fx"].items():
        if s.get("score") is not None and norm["fx"].get(c):
            s["z"] = round(s["score"] * read["importance"] / 100 / norm["fx"][c], 2)
    return read


# ---------------------------------------------------------------------------
# which articles to read first
# ---------------------------------------------------------------------------
SEL_MIN_REF = 50            # fewer readings of a currency in the reference: the table of all currencies stands in
_SEL: dict = {"key": None, "ref": None}


def _table(v: list[float]) -> list[float]:
    return [round(float(q), 4) for q in np.percentile(v, range(101))] if v else []


def _pct(table: list[float], x: Optional[float]) -> Optional[int]:
    if not table or x is None:
        return None
    return int(max(0, min(100, np.searchsorted(table, x, side="right") - 1)))


def _impacts(read: dict) -> dict[str, float]:
    return {c: abs(s["z"]) for c, s in (read.get("fx") or {}).items() if s.get("z") is not None}


def selection_reference(reads: list[dict]) -> dict:
    """Fixed percentile tables, measured on the readings of the reference period: importance, |risk tone|,
    impact (largest |z| of the article among the articles that read a currency, and per currency among
    the articles that read it), then the selection mean (importance and impact percentiles)."""
    imp = [r["importance"] for r in reads]
    risk = [abs(r["risk"]["score"]) for r in reads if r["risk"].get("score") is not None]
    any_, by = [], defaultdict(list)
    for r in reads:
        z = _impacts(r)
        if z:
            any_.append(max(z.values()))
        for c, v in z.items():
            by[c].append(v)
    ref = {"importance": _table(imp), "risk": _table(risk), "impact": _table(any_),
           "impact_ccy": {c: _table(v) for c, v in by.items() if len(v) >= SEL_MIN_REF}, "articles": len(reads)}
    ref["sel"] = _table([(_pct(ref["importance"], r["importance"]) + _impact_pct(r, ref, None)) / 2 for r in reads])
    return ref


def _impact_pct(read: dict, ref: dict, legs: Optional[list[str]]) -> int:
    """Percentile of the impact: the largest |z| (legs None) or that of the currencies of the ticker; 0 if not read."""
    z = _impacts(read)
    if legs is None:
        return _pct(ref["impact"], max(z.values())) if z else 0
    ps = [_pct(ref["impact_ccy"].get(c) or ref["impact"], z[c]) for c in legs if c in z]
    return max(ps) if ps else 0


def selection(read: Optional[dict], ref: Optional[dict], legs: Optional[list[str]] = None) -> Optional[dict]:
    """Rank of the article for reading (0-100, fixed reference): percentile of the mean of its importance
    percentile and its impact percentile. legs = currencies of the ticker asked (None: any currency;
    []: an asset the engine does not read, the importance alone). The risk tone is given, not counted:
    measured on the labelled articles, it does not pick the important ones."""
    if not read or not ref or read.get("status") != "ok":
        return None
    pi = _pct(ref["importance"], read["importance"])
    rs = read.get("risk") or {}
    pr = _pct(ref["risk"], abs(rs["score"])) if rs.get("score") is not None else None
    if legs == []:
        return {"sel": pi, "importance": pi, "impact": None, "risk": pr}
    pk = _impact_pct(read, ref, legs)
    return {"sel": _pct(ref["sel"], (pi + pk) / 2), "importance": pi, "impact": pk, "risk": pr}


def reference_reads(db) -> Optional[dict]:
    """Tables of the scale's reference period (model meta norm from / to), readings of the current model;
    cached per model."""
    m = get_model()
    if _SEL["key"] == m.id:
        return _SEL["ref"]
    from .models import Paper
    norm = m.meta.get("norm") or {}
    q = db.query(Paper.news_read).filter(Paper.news_read.isnot(None))
    if norm.get("from"):
        q = q.filter(Paper.published_date >= datetime.fromisoformat(norm["from"]))
    if norm.get("to"):
        q = q.filter(Paper.published_date < datetime.fromisoformat(norm["to"]) + timedelta(days=1))
    reads = [r for (r,) in q if isinstance(r, dict) and r.get("status") == "ok" and engine_part(r.get("model")) == m.id]
    ref = selection_reference(reads) if len(reads) >= 500 else None
    if ref:
        ref.update({"from": norm.get("from"), "to": norm.get("to"), "model": m.id})
    _SEL.update(key=m.id, ref=ref)
    return ref


def _key(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()[:70]


def _themes(now: Counter, past: Counter) -> list[dict]:
    """Subjects of the zone against its own past (not against the other zones)."""
    n, m = sum(now.values()), sum(past.values())
    out = []
    for t, k in now.most_common(5):
        if t is None:
            continue
        ps = past[t] / m if m >= 20 else None
        out.append({"theme": t, "n": k, "share": round(100 * k / n, 1),
                    "past": round(100 * ps, 1) if ps is not None else None,
                    "emerging": bool(ps is not None and k >= 5 and k / n >= 1.5 * max(ps, 0.02))})
    return out


def zone_board(db, *, hours: float = 48, half_life: float = 24, history_days: int = 21,
               now: Optional[datetime] = None) -> dict:
    """Per currency: net direction (importance x recency weights), its error, the risk tone of
    its articles, what was read, the errors, the articles that carry it, and the daily past."""
    now = now or utcnow()
    start = now - timedelta(days=history_days + 1)
    rows = (db.query(Paper.id, Paper.title, Paper.source, Paper.source_url, Paper.published_date, Paper.news_read,
                     Paper.text_access)
            .filter(Paper.published_date > start, Paper.published_date <= now, Paper.news_read.isnot(None),
                    or_(Paper.doc_kind.is_(None), Paper.doc_kind != "paper")).all())
    rows = [r for r in rows if (r.news_read or {}).get("status") in ("ok", "erreur")]
    rows.sort(key=lambda r: (r.published_date, r.id))
    seen, groups = {}, []
    for r in rows:                                    # one event = one voice, whatever the number of copies
        k = (_key(r.title), r.published_date.date())
        if k in seen:
            seen[k]["media"].add(r.source)
            continue
        seen[k] = {"r": r, "media": {r.source}}
        groups.append(seen[k])
    cut = now - timedelta(hours=hours)
    all_now = sum(1 for g in groups if g["r"].published_date > cut)
    all_past = max(len(groups) - all_now, 1)
    zones = []
    for c in CCY_NAME:
        cur, risk, top, daily, wrong = [], [], [], defaultdict(list), []
        th_now: Counter = Counter()
        th_past: Counter = Counter()
        cov: Counter = Counter()
        for g in groups:
            r, rd = g["r"], g["r"].news_read
            s = (rd.get("fx") or {}).get(c)
            if s is None:
                continue
            ok = s["label"] != "error"
            th = rd["themes"][0]["theme"] if rd["themes"] else None
            bl = block(th, r.published_date)
            if ok and s["score"] is not None:
                daily[r.published_date.date()].append((s["score"], max(rd["importance"], 1.0), bl, r.source))
            if r.published_date <= cut:
                th_past[th] += 1
                continue
            th_now[th] += 1
            cov["articles"] += 1
            cov["lus" if rd["basis"] == "texte" else "paywall" if r.text_access == "paywall" else "extrait"] += 1
            if not ok:
                cov["erreurs"] += 1
                wrong.append({"id": r.id, "title": clean(r.title), "url": r.source_url, "error": s.get("error")})
                continue
            age = (now - r.published_date).total_seconds() / 3600
            w = max(rd["importance"], 1.0) * 0.5 ** (age / half_life)
            cur.append((s["score"], w, bl, r.source))
            if rd["risk"]["score"] is not None:
                risk.append((rd["risk"]["score"], w, bl, r.source))
            if s["label"] != "neutral":
                top.append((abs(s["score"]) * w, {"id": r.id, "title": clean(r.title), "source": r.source,
                                                  "url": r.source_url, "published": iso_z(r.published_date),
                                                  "score": s["score"], "label": s["label"], "z": s.get("z"),
                                                  "importance": rd["importance"], "basis": rd["basis"],
                                                  "media": len(g["media"])}))
        hist = []
        for d in sorted(daily):
            if d < now.date() and len(daily[d]) >= 5:
                h = weighted(daily[d])
                hist.append({"date": d.isoformat(), **{k: h[k] for k in ("net", "lo", "hi", "sign", "n")}})
        out = {"zone": c, **weighted(cur), "risk": weighted(risk), "coverage": dict(cov), "history": hist,
               "themes": _themes(th_now, th_past), "errors": wrong[:6],
               "up": [t for _, t in sorted(top, key=lambda x: -x[0]) if t["label"] == "positive"][:4],
               "down": [t for _, t in sorted(top, key=lambda x: -x[0]) if t["label"] == "negative"][:4]}
        n_now, n_past = sum(th_now.values()), sum(th_past.values())
        if n_past >= 50 and n_now:                    # share of the news now / share over the previous days
            out["attention"] = round((n_now / all_now) / (n_past / all_past), 2)
        past = [h["net"] for h in hist]
        out["days"] = len(past)
        if out["net"] is not None and len(past) >= 10:
            out["vs_past"] = round(out["net"] - float(np.median(past)), 3)
        zones.append(out)
    zones.sort(key=lambda z: -(z["net"] if z["net"] is not None else -9))
    allr = [g["r"].news_read for g in groups if g["r"].published_date > cut]
    return {"asof": iso_z(now), "hours": hours, "engine": ENGINE, "model": get_model().id, "zones": zones,
            "events": len(allr), "errors": sum(1 for r in allr if r["status"] == "erreur"),
            "read": sum(1 for r in allr if r["basis"] == "texte"), "method": METHOD}


PULSE_HOURS = 24
PULSE_Z = 2.0
PULSE_REARM = 1.0
PULSE_PAST_DAYS = 10


def extremes(series: list[dict], *, z: float = PULSE_Z, rearm: float = PULSE_REARM) -> list[dict]:
    """First hour of each episode beyond z standard deviations; a new one needs a return under `rearm`."""
    out, side = [], 0
    for p in series:
        if p["z"] is None:
            continue
        if side and p["z"] * side < rearm:
            side = 0
        now = 1 if p["z"] >= z else -1 if p["z"] <= -z else 0
        if now and p["sign"] == now and now != side:
            side = now
            out.append({"t": p["t"], "dir": now, "z": p["z"], "net": p["net"], "lo": p["lo"], "hi": p["hi"], "n": p["n"]})
    return out


def pulse(db, *, days: float = 14, history_days: int = 45, step_hours: int = 1, now: Optional[datetime] = None) -> dict:
    """Per currency, hour by hour: net of the last 24 hours with its interval, its distance to its own
    past in standard deviations, and the extremes. Each point only uses what had been collected by then."""
    now = now or utcnow()
    start = now - timedelta(days=history_days)
    rows = (db.query(Paper.title, Paper.source, Paper.published_date, Paper.created_at, Paper.news_read)
            .filter(Paper.published_date > start, Paper.published_date <= now, Paper.news_read.isnot(None),
                    or_(Paper.doc_kind.is_(None), Paper.doc_kind != "paper")).all())
    # an article exists for us when it is collected; a late one (first collection of a feed) keeps its own date
    rows = sorted(((max(r.published_date, r.created_at) if r.created_at and r.created_at - r.published_date < timedelta(hours=48)
                    else r.published_date, r) for r in rows), key=lambda x: (x[0], x[1].title or ""))
    seen, by, txt = set(), defaultdict(list), defaultdict(list)
    for at, r in rows:
        rd = r.news_read or {}
        if rd.get("status") not in ("ok", "erreur") or at > now:
            continue
        k = (_key(r.title), r.published_date.date())
        if k in seen:
            continue
        seen.add(k)
        th = rd["themes"][0]["theme"] if rd["themes"] else None
        for c, s in (rd.get("fx") or {}).items():
            if s.get("score") is not None and c in CCY_NAME:
                by[c].append((at, s["score"], max(rd["importance"], 1.0), block(th, r.published_date), r.source))
                if s["label"] != "neutral":
                    txt[c].append((at, s["score"] * max(rd["importance"], 1.0), clean(r.title), r.source))
    first = min((v[0][0] for v in by.values()), default=now)
    t0 = first.replace(minute=0, second=0, microsecond=0) + timedelta(hours=PULSE_HOURS + 1)
    grid = []
    while t0 <= now:
        grid.append(t0)
        t0 += timedelta(hours=step_hours)
    if not grid or grid[-1] < now:
        grid.append(now.replace(microsecond=0))
    win, zones = timedelta(hours=PULSE_HOURS), []
    need = PULSE_PAST_DAYS * 24 // step_hours
    for c in CCY_NAME:
        ev, pts, i, j = by[c], [], 0, 0
        for t in grid:
            while j < len(ev) and ev[j][0] <= t:
                j += 1
            while i < j and ev[i][0] <= t - win:
                i += 1
            m = weighted([x[1:] for x in ev[i:j]])
            pts.append({"t": iso_z(t), "net": m["net"] if m["n"] >= MIN_EVENTS else None, "lo": m["lo"], "hi": m["hi"],
                        "sign": m["sign"], "n": m["n"], "z": None})
        lag = PULSE_HOURS // step_hours
        for k, p in enumerate(pts):
            past = [q["net"] for q in pts[:max(0, k - lag + 1)] if q["net"] is not None]
            if p["net"] is not None and len(past) >= need:
                sd = float(np.std(past, ddof=1))
                if sd > 0:
                    p["z"] = round((p["net"] - float(np.mean(past))) / sd, 2)
        marks = extremes(pts)
        for e in marks:                                    # the headlines that carry it
            te = datetime.fromisoformat(e["t"].rstrip("Z"))
            xs = sorted((x for x in txt[c] if te - win < x[0] <= te and x[1] * e["dir"] > 0), key=lambda x: -abs(x[1]))
            e["why"] = [{"title": x[2], "source": x[3]} for x in xs[:3]]
        keep = iso_z(now - timedelta(days=days))
        zones.append({"zone": c, "now": pts[-1] if pts else None, "series": [p for p in pts if p["t"] >= keep],
                      "extremes": [e for e in marks if e["t"] >= keep],
                      "past_hours": sum(1 for p in pts[:-lag] if p["net"] is not None), "ready": any(p["z"] is not None for p in pts)})
    return {"asof": iso_z(now), "since": iso_z(first), "window_hours": PULSE_HOURS, "threshold": PULSE_Z, "engine": ENGINE,
            "model": get_model().id, "zones": zones, "method": METHOD["pulse"]}


METHOD = {
    "score": "Lecture par Qwen3-Embedding (1024 d) et têtes linéaires apprises sur nos étiquettes ; aucun modèle génératif.",
    "direction": "Sens de la devise indiqué par l'article, lu sur les phrases du texte qui la nomment ; + = devise plus forte.",
    "net": "Moyenne des sens, poids = importance x 0,5^(âge / 24 h) ; une actualité recopiée compte une fois.",
    "err": "Demi-intervalle de confiance à 95 %. Les articles d'un même sujet dans les mêmes 6 heures, ou d'un même média, "
           "ne comptent pas comme des avis indépendants. Le signe n'est établi que si l'intervalle exclut zéro, sur 8 actualités, 4 sujets et 4 médias au moins.",
    "z": "Article : sens x importance, en multiple de l'article habituel de la même devise (moyenne quadratique sur une période de référence fixe). "
         "Signe conservé ; comparable d'une devise et d'un jour à l'autre.",
    "pulse": "Net des 24 dernières heures contre ses propres valeurs passées (celles d'au moins 24 h plus tôt, 10 jours au moins), en écarts-types. "
             "Extrême : 2 écarts-types ou plus, du même signe que le net, et signe établi.",
    "error": "Score et ton contradictoires : l'article est en erreur, hors de toute moyenne.",
    "themes": "Part de chaque sujet dans les actualités de la zone ; émergent = 1,5 fois sa part des jours précédents, 5 actualités au moins.",
    "attention": "Part de la devise dans les actualités de la fenêtre ÷ sa part des jours précédents ; > 1 = on en parle plus.",
    "history": "Net de chaque jour passé d'au moins 5 actualités (collecte depuis le 25/11/2026).",
}


def neighbours(db, paper_id: str, *, days: float = 14, k: int = 6) -> list[dict]:
    """Closest articles: raw Qwen cosine (same event) + cosine in our space (same reading)."""
    me = db.get(NewsVector, (paper_id, "doc"))
    p0 = db.get(Paper, paper_id)
    if me is None or p0 is None or p0.published_date is None:
        return []
    lo, hi = p0.published_date - timedelta(days=days), p0.published_date + timedelta(days=days)
    rows = (db.query(Paper.id, Paper.title, Paper.source, Paper.published_date, Paper.source_url, Paper.news_read,
                     NewsVector.vec)
            .join(NewsVector, (NewsVector.paper_id == Paper.id) & (NewsVector.kind == "doc"))
            .filter(Paper.published_date.between(lo, hi), Paper.id != paper_id).all())
    if not rows:
        return []
    m = get_model()
    x = np.stack([np.frombuffer(r.vec, dtype=np.float16) for r in rows]).astype(np.float32)
    v = np.frombuffer(me.vec, dtype=np.float16).astype(np.float32)[None]
    raw, own = (x @ v[0]), m.space(x) @ m.space(v)[0]
    tot, out, seen = raw + 0.5 * own, [], {_key(p0.title)}
    for i in np.argsort(-tot):
        r = rows[i]
        if _key(r.title) in seen:
            continue
        seen.add(_key(r.title))
        rd = r.news_read or {}
        out.append({"id": r.id, "title": clean(r.title), "source": r.source, "published": iso_z(r.published_date),
                    "url": r.source_url, "event": round(float(raw[i]), 2), "reading": round(float(own[i]), 2),
                    "importance": rd.get("importance"), "before": r.published_date < p0.published_date})
        if len(out) >= k:
            break
    return out


def health(db, *, days: float = 7) -> dict:
    """What was read, what was scored, what is in error; the measures of the model."""
    since = utcnow() - timedelta(days=days)
    stat: Counter = Counter()
    basis: Counter = Counter()
    mism = 0
    for rd, acc, sc, lb, kind in (db.query(Paper.news_read, Paper.text_access, Paper.sentiment_score,
                                           Paper.sentiment_label, Paper.doc_kind)
                                  .filter(Paper.published_date >= since, Paper.published_date <= utcnow())):
        stat[(rd or {}).get("status") or "non noté"] += 1
        if (rd or {}).get("status") in ("ok", "erreur"):
            basis["texte" if rd["basis"] == "texte" else "paywall" if acc == "paywall" else "extrait"] += 1
            if kind != "paper":
                try:
                    check(sc, lb)
                except ScoreToneMismatch:
                    mism += 1
    m = get_model()
    return {"days": days, "articles": sum(stat.values()), "status": dict(stat), "basis": dict(basis),
            "mismatches": mism, "engine": ENGINE, "model": m.id, "trained_at": m.meta.get("trained_at"),
            "labels": m.meta.get("labels"), "metrics": m.meta.get("metrics"), "method": METHOD}


def docs_from_items(items: Iterable[dict]) -> list:
    """Headlines sent by another project (Hub feeds, Telegram) as paper-like objects."""
    from types import SimpleNamespace
    return [SimpleNamespace(id=str(i), title=str(x.get("title") or "")[:500], abstract=str(x.get("text") or "")[:4000],
                            full_text=None, text_access=None, source=str(x.get("source") or ""))
            for i, x in enumerate(items)]
