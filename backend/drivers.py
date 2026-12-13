"""Drivers of the news: the idea behind an article (central bank, inflation, tariffs, war...) and its direction.

An article moves no price by itself; what it says about a driver does. The reading of an article
gets `drivers`: each driver it is about, the zone (currency, or GLB) and the direction of the
driver itself (+ = tighter central bank, hotter inflation, stronger activity, wider deficits, more
political instability, harsher tariffs, escalation, tighter energy supply, financial stress,
support of the currency by its authorities). The direction says nothing of a price.

Closed list, labelled by hand (newsengine_data/driver_labels.json). Two heads on the frozen
embedder of the news engine:
  presence   one logistic per driver on the vector of the article (the one already computed);
  direction  a three-way classifier and a regression on a question asked of the article for that
             driver and that zone (like the currency question of the engine), cached in news_vectors
             under kind `drv:<driver>:<zone>`. The two must agree, as for the tone (signal()).
A driver with fewer than MIN_EXAMPLES labelled articles is not read at all. The direction of a
driver is read only when, out of fold, the lower bound of its 95 % interval beats always answering
its commonest sign (meta `direction`); otherwise the driver is read without a direction.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Optional

import numpy as np

from . import newsengine as ne

MIN_EXAMPLES = 50
MAX_DRIVERS = 3
DATA = ne.DATA_DIR / "drivers.npz"
LOCAL = ne.LOCAL_MODEL.parent / "drivers.npz"
LABELS = ne.DATA_DIR / "driver_labels.json"

# code: (French name, zoned, what + means, what - means, question words for + and -)
DRIVERS: dict[str, dict] = {
    "cb": {"fr": "Banque centrale", "zoned": True, "plus": "restrictive", "minus": "accommodante",
           "q": ("a tighter, more hawkish monetary policy", "an easier, more dovish monetary policy")},
    "inf": {"fr": "Inflation", "zoned": True, "plus": "plus chaude", "minus": "plus froide",
            "q": ("hotter inflation", "cooler inflation")},
    "act": {"fr": "Activité", "zoned": True, "plus": "plus forte", "minus": "plus faible",
            "q": ("a stronger economy (jobs, growth, demand)", "a weaker economy (jobs, growth, demand)")},
    "fis": {"fr": "Budget et dette", "zoned": True, "plus": "dérapage", "minus": "consolidation",
            "q": ("wider deficits or more public debt", "fiscal consolidation, smaller deficits")},
    "pol": {"fr": "Politique intérieure", "zoned": True, "plus": "instabilité", "minus": "stabilisation",
            "q": ("more political instability or a political shock", "more political stability")},
    "fxi": {"fr": "Intervention de change", "zoned": True, "plus": "soutien de la devise", "minus": "devise affaiblie",
            "q": ("authorities acting or threatening to support their currency", "authorities wanting a weaker currency")},
    "trade": {"fr": "Droits de douane", "zoned": False, "plus": "durcissement", "minus": "apaisement",
              "q": ("higher tariffs and trade tensions", "lower tariffs and a trade truce")},
    "geo.me": {"fr": "Moyen-Orient", "zoned": False, "plus": "escalade", "minus": "désescalade",
               "q": ("escalation of the Middle East conflict", "de-escalation of the Middle East conflict")},
    "geo.ru": {"fr": "Russie-Ukraine", "zoned": False, "plus": "escalade", "minus": "désescalade",
               "q": ("escalation of the Russia-Ukraine conflict", "de-escalation of the Russia-Ukraine conflict")},
    "geo.as": {"fr": "Chine-Taïwan-Corée", "zoned": False, "plus": "escalade", "minus": "désescalade",
               "q": ("rising military tension in East Asia", "easing military tension in East Asia")},
    "geo.ot": {"fr": "Autres conflits", "zoned": False, "plus": "escalade", "minus": "désescalade",
               "q": ("escalation of an armed conflict", "de-escalation of an armed conflict")},
    "nrj": {"fr": "Énergie", "zoned": False, "plus": "offre tendue", "minus": "offre abondante",
            "q": ("tighter energy supply and higher energy prices", "ample energy supply and lower energy prices")},
    "fin": {"fr": "Stabilité financière", "zoned": False, "plus": "tension", "minus": "détente",
            "q": ("financial stress and risk aversion", "easing financial stress")},
}
ZONES = tuple(ne.CCY_NAME) + ("GLB",)


def label_drivers(x: dict) -> list[dict]:
    """Labels of one article, zones folded where the driver is global."""
    out = []
    for d in x["drivers"]:
        if d["d"] in DRIVERS:
            z = (d.get("z") or "GLB") if DRIVERS[d["d"]]["zoned"] else "GLB"
            out.append({"d": d["d"], "z": z if z in ZONES else "GLB", "s": int(d["s"])})
    return out


def load_labels(path: Path = LABELS) -> dict[str, dict]:
    return {k: {**v, "drivers": label_drivers(v)} for k, v in json.load(open(path))["labels"].items()}


def zones_of(p) -> list[str]:
    """Zones of a zoned driver: the currencies the article is about, GLB when none."""
    return ne.currencies(p)[:ne.MAX_CCY] or ["GLB"]


def question(p, d: str, z: str) -> str:
    """What is asked of the article for driver d in zone z."""
    up, dn = DRIVERS[d]["q"]
    where = f" in the {ne.CCY_NAME[z]} ({z}) area" if z in ne.CCY_NAME else ""
    body = ne.sentences_on(ne.body_of(p)[:12000], z) if z in ne.CCY_NAME else ""
    body = ne.slashed(body or ne.head_of(p))
    return (f"Instruct: Does this financial news point to {up}{where}, to {dn}, or to neither?\n"
            f"Query: {ne.slashed(ne.clean(p.title))}. {body}")


class Model:
    def __init__(self, arrays: dict, meta: dict):
        self.a, self.meta = arrays, meta
        self.id = meta["id"]
        self.drivers: list[str] = meta["drivers"]
        self.thr = np.asarray(meta["thresholds"], dtype=np.float32)
        self.sens: dict[str, bool] = meta.get("direction") or {}

    def presence(self, x) -> np.ndarray:
        z = x @ self.a["pres_w"].T + self.a["pres_b"]
        return 1.0 / (1.0 + np.exp(-z))

    def directions(self, x) -> list[tuple[float, float]]:
        z = x @ self.a["dir_w"].T + self.a["dir_b"]
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        p = e / e.sum(axis=1, keepdims=True)
        r = x @ self.a["dirreg_w"] + float(self.a["dirreg_b"])
        return [(float(p[i, 2] - p[i, 0]), float(r[i])) for i in range(len(x))]


_M: Optional[Model] = None
_KEY = None
_LOCK = threading.Lock()


def model_path() -> Path:
    return LOCAL if LOCAL.exists() else DATA


def get_model() -> Optional[Model]:
    """The drivers model, or None when there is none (the reading then has no `drivers`)."""
    global _M, _KEY
    fn = model_path()
    if not fn.exists():
        return None
    key = (str(fn), fn.stat().st_mtime_ns)
    with _LOCK:
        if key != _KEY:
            with np.load(fn, allow_pickle=False) as f:
                arrays = {k: f[k] for k in f.files if k != "meta"}
                meta = json.loads(str(f["meta"]))
            _M, _KEY = Model(arrays, meta), key
        return _M


def present(m: Model, probs: np.ndarray) -> list[tuple[str, float]]:
    """Drivers over their threshold, most likely first, MAX_DRIVERS at most."""
    on = [(m.drivers[j], float(probs[j])) for j in np.argsort(-probs) if probs[j] >= m.thr[j]]
    return on[:MAX_DRIVERS]


def read(docs: list, doc_vecs: np.ndarray, vec_of) -> list[list[dict]]:
    """Drivers of each article. vec_of({(paper_id, kind): text}) -> {(paper_id, kind): vector}."""
    m = get_model()
    if m is None or not docs:
        return [[] for _ in docs]
    probs = m.presence(doc_vecs)
    todo, found = {}, []
    for p, pr in zip(docs, probs):
        rows = []
        for d, prob in present(m, pr):
            for z in (zones_of(p) if DRIVERS[d]["zoned"] else ["GLB"]):
                k = (p.id, f"drv:{d}:{z}") if m.sens.get(d) else None
                if k:
                    todo[k] = question(p, d, z)
                rows.append((d, z, prob, k))
        found.append(rows)
    v = vec_of(todo) if todo else {}
    keys = list(todo)
    raw = dict(zip(keys, m.directions(np.stack([v[k] for k in keys])))) if keys else {}
    out = []
    for rows in found:
        res = []
        for d, z, prob, k in rows:
            res.append({"d": d, "z": z, "p": round(prob, 2), **(ne.signal(*raw[k]) if k else {"sens": False})})
        out.append(res)
    return out


def word(d: str, s: Optional[dict]) -> str:
    """French word of the direction of a reading of driver d."""
    if not s or s.get("sens") is False:
        return "sens non établi"
    if s.get("label") in (None, "error"):
        return "illisible"
    return {"positive": DRIVERS[d]["plus"], "negative": DRIVERS[d]["minus"]}.get(s["label"], "sans sens net")


# ---------------------------------------------------------------------------
# board: heat, direction and stories of each driver
# ---------------------------------------------------------------------------
STORY_SIM = 0.70        # cosine to the story's centre; set by reading the Fed and Iran articles of 2026-12-07..13:
                        # copies 0.85-0.96, one story (the Fed decision) 0.72-0.76, two subjects 0.39 at the median
NOVEL_DAYS = 7
STORY_MAX = 6
HALF_LIFE = 24.0

METHOD = {
    "drivers": "Moteur = l'idée de l'article (banque centrale, inflation, droits de douane, guerre...), liste fermée étiquetée à la main ; "
               "lu sur le vecteur de l'article (régression logistique par moteur, seuil fixé hors échantillon).",
    "direction": "Sens du moteur lui-même (+ = banque centrale plus restrictive, inflation plus chaude, escalade...), jamais celui d'un prix. "
                 "Publié seulement pour un moteur dont le sens, mesuré hors échantillon, bat la réponse constante (borne basse de l'IC à 95 %).",
    "heat": "Part du moteur dans le flux de la fenêtre (une copie compte une fois), contre sa part dans les fenêtres de même durée "
            "des jours passés : z = (part - moyenne) / écart-type. Une part, pas un nombre : le week-end ne refroidit pas tout.",
    "net": "Moyenne des sens, poids = importance x probabilité du moteur x 0,5^(âge / 24 h) ; intervalle à 95 % groupé par sujet de 6 h et par média.",
    "stories": "Histoire = actualités d'un même moteur dont le vecteur reste proche du centre de l'histoire (cosinus >= 0,70). "
               "Rangées par nombre de médias distincts, puis importance. Nouveauté = 1 - plus forte similarité avec les 7 jours d'avant.",
}


def _vectors(db, ids: list[str]) -> dict[str, np.ndarray]:
    from .models import NewsVector
    out = {}
    for i in range(0, len(ids), 400):
        for v in db.query(NewsVector.paper_id, NewsVector.vec).filter(NewsVector.paper_id.in_(ids[i:i + 400]),
                                                                      NewsVector.kind == "doc"):
            out[v.paper_id] = np.frombuffer(v.vec, dtype=np.float16).astype(np.float32)
    return out


def _stories(evs: list[dict], vec: dict, past: Optional[np.ndarray], now, sens: bool) -> list[dict]:
    """Greedy grouping in time order: an event joins the closest story of the same zones above STORY_SIM."""
    from types import SimpleNamespace
    from .articlebriefs import source_tier
    st = []
    for e in sorted(evs, key=lambda e: e["when"]):
        v = vec.get(e["id"])
        if v is None:
            continue
        best, bs = None, STORY_SIM
        for s in st:
            if not (s["zones"] & e["zones"]):
                continue
            c = s["sum"] / max(np.linalg.norm(s["sum"]), 1e-9)
            sim = float(c @ v)
            if sim >= bs:
                best, bs = s, sim
        if best is None:
            best = {"ev": [], "sum": np.zeros_like(v), "zones": set(e["zones"])}
            st.append(best)
        best["ev"].append(e)
        best["sum"] = best["sum"] + v
        best["zones"] |= e["zones"]
    out = []
    for s in st:
        ev = s["ev"]
        media = {m for e in ev for m in e["media"]}
        tier = min(source_tier(SimpleNamespace(source=e["source"])) for e in ev)
        lead = sorted(ev, key=lambda e: (source_tier(SimpleNamespace(source=e["source"])), -e["imp"]))[0]
        c = s["sum"] / max(np.linalg.norm(s["sum"]), 1e-9)
        first, last = min(e["when"] for e in ev), max(e["when"] for e in ev)
        recent = sum(1 for e in ev if (now - e["when"]).total_seconds() <= 12 * 3600)
        story = {"id": hashlib.sha1(ev[0]["id"].encode()).hexdigest()[:10], "title": lead["title"], "lead": lead["id"],
                 "zones": sorted(s["zones"]), "articles": len(ev), "media": len(media), "tier": tier,
                 "importance": round(max(e["imp"] for e in ev), 1), "first": ne.iso_z(first), "last": ne.iso_z(last),
                 "span_h": round((last - first).total_seconds() / 3600, 1), "last_12h": recent,
                 "novelty": round(1 - float(np.max(past @ c)), 2) if past is not None and len(past) else None,
                 "items": [{"id": e["id"], "title": e["title"], "source": e["source"], "url": e["url"],
                            "published": ne.iso_z(e["when"]), "label": e.get("label"), "score": e.get("score")}
                           for e in sorted(ev, key=lambda e: -e["imp"])[:5]]}
        if sens:
            story["direction"] = ne.weighted([(e["score"], e["w"], ne.block(e["d"], e["when"]), e["source"])
                                              for e in ev if e.get("score") is not None])
        out.append(story)
    out.sort(key=lambda s: (-s["media"], -s["importance"]))
    return out


def board(db, *, hours: float = 48, history_days: int = 21, now=None) -> dict:
    """Per driver: heat against its own past, net direction (when established) by zone, stories, articles."""
    from datetime import timedelta
    from sqlalchemy import or_
    from .models import Paper
    now = now or ne.utcnow()
    m = get_model()
    if m is None:
        return {"ok": False, "error": "aucun modèle des moteurs (scripts/train_drivers.py --publish)"}
    start = now - timedelta(days=history_days, hours=hours)
    rows = (db.query(Paper.id, Paper.title, Paper.source, Paper.source_url, Paper.published_date, Paper.news_read)
            .filter(Paper.published_date > start, Paper.published_date <= now, Paper.news_read.isnot(None),
                    or_(Paper.doc_kind.is_(None), Paper.doc_kind != "paper")).all())
    rows = [r for r in rows if (r.news_read or {}).get("status") in ("ok", "erreur") and "drivers" in r.news_read]
    rows.sort(key=lambda r: (r.published_date, r.id))
    seen, groups = {}, []
    for r in rows:                                    # one event = one voice, whatever the number of copies
        k = (ne._key(r.title), r.published_date.date())
        if k in seen:
            seen[k]["media"].add(r.source)
            continue
        seen[k] = {"r": r, "media": {r.source}}
        groups.append(seen[k])
    cut = now - timedelta(hours=hours)
    n_now = sum(1 for g in groups if g["r"].published_date > cut)
    n_win = max(1, int(history_days * 24 // hours))
    tot_past = [0] * n_win
    for g in groups:
        t = g["r"].published_date
        if t <= cut and (k := int((cut - t).total_seconds() // (hours * 3600))) < n_win:
            tot_past[k] += 1
    ev_now: dict[str, list] = {d: [] for d in m.drivers}
    past_n: dict[str, list] = {d: [0] * n_win for d in m.drivers}
    past_ids: dict[str, list] = {d: [] for d in m.drivers}
    daily: dict[str, dict] = {d: {} for d in m.drivers}
    for g in groups:
        r, rd = g["r"], g["r"].news_read
        for x in rd.get("drivers") or []:
            d = x["d"]
            if d not in ev_now:
                continue
            day = daily[d].setdefault(r.published_date.date().isoformat(), {"n": 0, "v": []})
            day["n"] += 1
            if x.get("score") is not None:
                day["v"].append((x["score"], max(rd["importance"], 1.0) * x["p"], ne.block(d, r.published_date), r.source))
            if r.published_date <= cut:
                k = int((cut - r.published_date).total_seconds() // (hours * 3600))
                if k < n_win:
                    past_n[d][k] += 1
                if (cut - r.published_date).days < NOVEL_DAYS:
                    past_ids[d].append(r.id)
                continue
            age = (now - r.published_date).total_seconds() / 3600
            ev_now[d].append({"id": r.id, "title": ne.clean(r.title), "source": r.source, "url": r.source_url,
                              "when": r.published_date, "media": g["media"], "imp": rd["importance"], "d": d,
                              "z": x["z"], "zones": {x["z"]}, "p": x["p"], "score": x.get("score"), "label": x.get("label"),
                              "w": max(rd["importance"], 1.0) * x["p"] * 0.5 ** (age / HALF_LIFE)})
    ids = sorted({e["id"] for v in ev_now.values() for e in v} | {i for v in past_ids.values() for i in v})
    vec = _vectors(db, ids)
    out = []
    for d in m.drivers:
        evs = {}
        for e in ev_now[d]:                            # an article read for two zones is one event, two zones
            if e["id"] in evs:
                evs[e["id"]]["zones"].add(e["z"])
            else:
                evs[e["id"]] = {**e, "zones": set(e["zones"])}
        uniq = list(evs.values())
        n = len(uniq)
        sh = [100 * a / b for a, b in zip(past_n[d], tot_past) if b >= 50]
        mu, sd = (float(np.mean(sh)), float(np.std(sh, ddof=1))) if len(sh) >= 5 else (None, 0.0)
        share = 100 * n / max(n_now, 1)
        sens = bool(m.sens.get(d))
        info = DRIVERS[d]
        row = {"driver": d, "name": info["fr"], "zoned": info["zoned"], "plus": info["plus"], "minus": info["minus"],
               "direction_read": sens, "n": n, "share": round(share, 1), "past_share": round(mu, 1) if mu is not None else None,
               "past_windows": len(sh), "heat_z": round((share - mu) / sd, 2) if mu is not None and sd > 0 else None}
        if sens:
            row["net"] = ne.weighted([(e["score"], e["w"], ne.block(d, e["when"]), e["source"])
                                      for e in ev_now[d] if e["score"] is not None])
            if info["zoned"]:
                zs = defaultdict_list()
                for e in ev_now[d]:
                    if e["score"] is not None:
                        zs[e["z"]].append((e["score"], e["w"], ne.block(d, e["when"]), e["source"]))
                row["zones"] = sorted(({"zone": z, **ne.weighted(v)} for z, v in zs.items()), key=lambda x: -x["n"])
        past = np.stack([vec[i] for i in past_ids[d] if i in vec]) if any(i in vec for i in past_ids[d]) else None
        row["stories"] = _stories(uniq, vec, past, now, sens)[:STORY_MAX]
        row["history"] = [{"date": k, "n": v["n"], **({"net": ne.weighted(v["v"])["net"]} if sens and len(v["v"]) >= 5 else {})}
                          for k, v in sorted(daily[d].items()) if k < now.date().isoformat()]
        out.append(row)
    out.sort(key=lambda r: -(r["heat_z"] if r["heat_z"] is not None else -99))
    return {"ok": True, "asof": ne.iso_z(now), "hours": hours, "history_days": history_days, "events": n_now,
            "model": m.id, "trained_at": m.meta.get("trained_at"), "left_out": m.meta.get("left_out"),
            "measures": {d: {k: v for k, v in x.items() if k in ("n", "auc", "precision", "recall", "direction_ok", "base")}
                         for d, x in (m.meta.get("metrics") or {}).get("drivers", {}).items()},
            "drivers": out, "method": METHOD}


def defaultdict_list():
    from collections import defaultdict
    return defaultdict(list)
