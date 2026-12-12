#!/usr/bin/env python3
"""Train the heads and the space of the news engine (backend/newsengine.py).

  python3 scripts/train_news.py              cross-validated measures only, nothing written
  python3 scripts/train_news.py --save       also writes data/newsengine/model.npz (used at once)
  python3 scripts/train_news.py --publish    writes backend/newsengine_data/model.npz (versioned)

Labels: backend/newsengine_data/labels.json (600 articles) and the corrections made
in the UI (table news_labels, weight LEO_WEIGHT, they replace the first label).
A new model is refused when it measures worse than the one in service (--force to keep it).
"""
import argparse
import hashlib
import json
import os
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sklearn.linear_model import LogisticRegression, Ridge  # noqa: E402

from backend import newsengine as ne  # noqa: E402
from backend.artcatalog import THEMES  # noqa: E402
from backend.database import SessionLocal  # noqa: E402
from backend.models import NewsLabel, Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

LEO_WEIGHT = 5.0
SEEDS = 4


def load(db):
    """(articles, labels): the text comes from the base, the title alone when it left it."""
    labs = {x["id"]: {**x, "w": 1.0} for x in json.load(open(ne.DATA_DIR / "labels.json"))["labels"]}
    n_first = len(labs)
    mine = db.query(NewsLabel).all()
    for r in mine:
        base = labs.get(r.paper_id)
        new = dict(base) if base else {"id": r.paper_id, "importance": None, "theme": None, "risk": None, "fx": None}
        for k in ("importance", "theme", "risk"):
            if getattr(r, k) is not None:
                new[k] = getattr(r, k)
        if r.fx:
            new["fx"] = {**(new["fx"] or {}), **r.fx}
        labs[r.paper_id] = {**new, "w": LEO_WEIGHT}
    docs, out = [], []
    for pid, x in labs.items():
        p = db.get(Paper, pid)
        if p is None:
            if not x.get("title"):
                continue
            p = SimpleNamespace(id=pid, title=x["title"], abstract="", full_text=None, text_access=None,
                                source=x.get("source") or "")
        docs.append(p)
        out.append(x)
    return docs, out, {"annotés": n_first, "corrections": len(mine)}


def softclf(x, y, w, balanced=False):
    """Three-way heads keep the real frequencies (probabilities, fewer false directions); the 18 themes are balanced."""
    return LogisticRegression(C=10, max_iter=5000, class_weight="balanced" if balanced else None).fit(x, y, sample_weight=w)


def even(y, w):
    """Weights giving rises and falls the same mass, so that zero separates them."""
    up, dn = w[y > 0].sum(), w[y < 0].sum()
    return w * np.where(y > 0, (up + dn) / (2 * up), np.where(y < 0, (up + dn) / (2 * dn), 1.0))


def fit(D, X, idx, pidx):
    """Arrays of a Model fitted on the documents `idx` and the pairs `pidx`. A head only
    sees the articles whose label is known for it (a correction may bear on one point)."""
    a = {}
    everything, whole = idx, idx[D["has"][idx].all(1)]
    idx = everything[D["has"][everything, 0]]
    wi = D["w"][idx]
    m = Ridge(0.5).fit(X["doc"][idx], D["imp"][idx], sample_weight=wi)
    a["imp_w"], a["imp_b"] = m.coef_, m.intercept_
    idx = everything[D["has"][everything, 1]]
    wi = D["w"][idx]
    m = softclf(X["doc"][idx], D["theme"][idx], wi, balanced=True)
    tw, tb = np.zeros((len(D["themes"]), X["doc"].shape[1])), np.full(len(D["themes"]), -50.0)
    tw[m.classes_], tb[m.classes_] = m.coef_, m.intercept_
    a["theme_w"], a["theme_b"] = tw, tb
    idx = everything[D["has"][everything, 2]]
    wi = D["w"][idx]
    m = softclf(X["doc"][idx], D["risk"][idx], wi)
    a["risk_w"], a["risk_b"] = m.coef_, m.intercept_
    m = Ridge(1.0).fit(X["doc"][idx], D["riskv"][idx], sample_weight=even(D["riskv"][idx], wi))
    a["riskreg_w"], a["riskreg_b"] = m.coef_, m.intercept_
    wp = D["pw"][pidx]
    m = softclf(X["fx"][pidx], D["py"][pidx], wp)
    a["fx_w"], a["fx_b"] = m.coef_, m.intercept_
    m = Ridge(1.0).fit(X["fx"][pidx], D["pv"][pidx], sample_weight=even(D["pv"][pidx], wp))
    a["fxreg_w"], a["fxreg_b"] = m.coef_, m.intercept_
    # our space: themes (whitened), importance, tone
    idx, wi = whole, D["w"][whole]
    Y = np.eye(len(D["themes"]))[D["theme"][idx]]
    mu = Y.mean(0)
    Y = np.c_[(Y - mu) / np.sqrt(mu + 0.02), (D["imp"][idx] - D["imp"][idx].mean()) / D["imp"][idx].std() * 1.5,
              D["risk"][idx] * 1.2]
    m = Ridge(0.5).fit(X["doc"][idx], Y, sample_weight=wi)
    a["space_w"], a["space_b"] = m.coef_, m.intercept_
    return {k: np.asarray(v, dtype=np.float32) for k, v in a.items()}


def spearman(a, b):
    from scipy.stats import spearmanr
    return float(spearmanr(a, b)[0])


def evaluate(D, X):
    """Out-of-fold measures: an article is never judged by a model that saw it."""
    n, meta = len(D["imp"]), {"themes": D["themes"], "id": "cv"}
    acc = {k: [] for k in ("imp_rho", "imp_err", "theme", "risk_ok", "risk_contre", "risk_err", "fx_ok", "fx_contre",
                           "fx_err", "fx_sign", "fx_prec", "fx_rec", "fx_when_err", "nn_theme", "nn_raw")}
    for s in range(SEEDS):
        fold = np.random.RandomState(s).randint(0, 5, int(D["pg"].max()) + n)     # pairs follow their article
        imp, th, rk = np.zeros(n), np.empty(n, object), [None] * n
        fx, rawfx = [None] * len(D["py"]), [None] * len(D["py"])
        nn, nr = [], []
        for f in range(5):
            tr, te = np.flatnonzero(fold[:n] != f), np.flatnonzero(fold[:n] == f)
            ptr, pte = np.flatnonzero(fold[D["pg"]] != f), np.flatnonzero(fold[D["pg"]] == f)
            m = ne.Model(fit(D, X, tr, ptr), meta)
            for i, r in zip(te, m.documents(X["doc"][te])):
                imp[i], th[i], rk[i] = r["importance"], r["themes"][0]["theme"], r["risk"]
            for i, r in zip(pte, m.directions(X["fx"][pte])):
                rawfx[i] = r
            a, b = m.space(X["doc"][te]), m.space(X["doc"][tr])
            for sim, sink in ((a @ b.T, nn), (X["doc"][te] @ X["doc"][tr].T, nr)):
                top = np.argsort(-sim, 1)[:, :8]
                sink.append(np.mean(D["theme"][tr][top] == D["theme"][te][:, None]))
        for g in range(D["pg"].max() + 1):               # the whole reading of an article, rules included
            js = np.flatnonzero(D["pg"] == g)
            res = ne.fx_signals(D["titles"][g], {D["pc"][j]: rawfx[j] for j in js}) if len(js) else {}
            for j in js:
                fx[j] = res[D["pc"][j]]
        hi, ht, hr = D["has"].T
        acc["imp_rho"].append(spearman(imp[hi], D["imp"][hi])); acc["imp_err"].append(np.abs(imp - D["imp"])[hi].mean())
        acc["theme"].append(np.mean((th == np.array(D["themes"], object)[D["theme"]])[ht]))
        acc["nn_theme"].append(np.mean(nn)); acc["nn_raw"].append(np.mean(nr))
        for name, res, y in (("risk", [r for r, h in zip(rk, hr) if h], D["risk"][hr]), ("fx", fx, D["py"])):
            lab = np.array([{"positive": 1, "neutral": 0, "negative": -1, "error": 9}[r["label"]] for r in res])
            raw = np.array([np.sign(r.get("raw", r["score"] or 0)) if abs(r.get("raw", r["score"] or 0)) >= ne.DEAD_BAND
                            else 0 for r in res])
            k = lab != 9
            acc[f"{name}_ok"].append(np.mean(lab[k] == y[k])); acc[f"{name}_contre"].append(np.mean(lab[k] * y[k] < 0))
            acc[f"{name}_err"].append(1 - k.mean())
            if name == "fx":
                d = k & (lab != 0)
                acc["fx_sign"].append(np.mean(lab[d & (y != 0)] == y[d & (y != 0)]))
                acc["fx_prec"].append(np.mean(lab[d] == y[d])); acc["fx_rec"].append(np.mean(lab[k & (y != 0)] != 0))
                if (~k).any():
                    acc["fx_when_err"].append(np.mean(raw[~k] == y[~k]))
    return {k: round(float(np.mean(v)), 3) for k, v in acc.items() if v}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    docs, labs, counts = load(db)
    # an article with a direction only (third batch) trains the direction heads, not the others
    whole = [any(x[k] is not None for k in ("importance", "theme", "risk")) for x in labs]
    docs, labs = ([a[i] for i in sorted(range(len(labs)), key=lambda i: not whole[i])] for a in (docs, labs))
    n_docs = sum(whole)
    themes = sorted(THEMES)
    pairs = []
    for i, (p, x) in enumerate(zip(docs, labs)):
        named = {c for c in (x["fx"] or {}) if c in ne.CCY_NAME}
        for c in sorted(named | (set(ne.currencies(p)) if x["importance"] is not None else set())):
            pairs.append((i, c, (x["fx"] or {}).get(c, 0)))
    full = labs[:n_docs]
    D = {"themes": themes, "w": np.array([x["w"] for x in labs]), "imp": np.array([x["importance"] or 0 for x in full], float),
         "theme": np.array([themes.index(x["theme"] or themes[0]) for x in full]),
         "risk": np.sign([x["risk"] or 0 for x in full]).astype(int),
         "riskv": np.clip([(x["risk"] or 0) / 2 for x in full], -1, 1),
         "has": np.array([[x[k] is not None for k in ("importance", "theme", "risk")] for x in full]),
         "pg": np.array([i for i, *_ in pairs]), "py": np.array([int(np.sign(v)) for *_, v in pairs]),
         "pv": np.array([v / 2 for *_, v in pairs])}
    D["pw"] = D["w"][D["pg"]]
    D["pc"], D["titles"] = [c for _, c, _ in pairs], [p.title for p in docs]
    print(f"{n_docs} articles, {len(docs) - n_docs} pour le seul sens, {len(pairs)} couples article-devise, "
          f"{sum(1 for p in docs if ne.basis_of(p) == 'texte')} avec texte intégral ; {counts}")
    X = {"doc": ne.ollama_embed([ne.doc_text(p) for p in docs[:n_docs]]),
         "fx": ne.ollama_embed([ne.fx_text(docs[i], c) for i, c, _ in pairs])}
    db.close()
    met = evaluate(D, X)
    for k, v in met.items():
        print(f"  {k:12} {v}")
    if not (a.save or a.publish):
        return 0
    out = ne.DATA_DIR / "model.npz" if a.publish else ne.LOCAL_MODEL
    if ne.model_path().exists() and not a.force:
        old = ne.get_model().meta.get("metrics") or {}
        worse = [k for k in ("imp_rho", "fx_ok", "theme") if met[k] < old.get(k, 0) - 0.02]
        if worse:
            print(f"refusé : moins bon que le modèle en service sur {worse} (--force pour passer outre)")
            return 1
    arrays = fit(D, X, np.arange(n_docs), np.arange(len(pairs)))
    digest = hashlib.sha1(b"".join(arrays[k].tobytes() for k in sorted(arrays))).hexdigest()[:8]
    meta = {"id": f"{ne.ENGINE}:{digest}", "themes": themes, "trained_at": utcnow().strftime("%Y-%m-%d"),
            "labels": {"articles": n_docs, "direction_only": len(docs) - n_docs, "pairs": len(pairs), **counts}, "metrics": met, "embed_model": ne.EMBED_MODEL}
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, meta=json.dumps(meta, ensure_ascii=False), **arrays)
    print(f"écrit : {out} ({out.stat().st_size // 1024} Ko), modèle {meta['id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
