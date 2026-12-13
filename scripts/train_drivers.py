#!/usr/bin/env python3
"""Train the drivers heads (backend/drivers.py) and measure them out of fold.

  python3 scripts/train_drivers.py              measures only, nothing written
  python3 scripts/train_drivers.py --save       also writes data/newsengine/drivers.npz (used at once)
  python3 scripts/train_drivers.py --publish    writes backend/newsengine_data/drivers.npz (versioned)

Labels: backend/newsengine_data/driver_labels.json. Vectors come from news_vectors when the text
has not changed (the `doc` vector of the engine), else from Ollama, and are cached there.
A driver with fewer than drivers.MIN_EXAMPLES labelled articles is left out of the model.
"""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sklearn.linear_model import LogisticRegression, Ridge  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from backend import drivers as dv  # noqa: E402
from backend import newsengine as ne  # noqa: E402
from backend.database import SessionLocal  # noqa: E402
from backend.models import Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

SEEDS = 4
FOLDS = 5
C_PRES = 10.0             # 1 and 10 tried: 10 a little more precise at equal recall (2026-12-13)
C_DIR = 10.0              # chosen out of fold among 0.3, 1, 3, 10, 30, 100 (2026-12-13)


def boot(groups, x, n=2000):
    """Mean and 95 % interval, articles resampled."""
    g, x = np.asarray(groups), np.asarray(x, float)
    if not len(x):
        return [None, None, None]
    u, inv = np.unique(g, return_inverse=True)
    s, k = np.bincount(inv, x), np.bincount(inv)
    R = np.random.RandomState(0).randint(0, len(u), (n, len(u)))
    m = s[R].sum(1) / k[R].sum(1)
    return [round(float(q), 3) for q in (x.mean(), *np.percentile(m, [2.5, 97.5]))]


def load(db):
    labs = dv.load_labels()
    docs, out = [], []
    for pid, x in labs.items():
        p = db.get(Paper, pid) or SimpleNamespace(id=pid, title=x["title"], abstract="", full_text=None,
                                                  text_access=None, source=x.get("source") or "")
        docs.append(p)
        out.append(x["drivers"])
    return docs, out


def embed_cached(db, wanted):
    v = ne.vectors(db, wanted, ne.ollama_embed)
    db.commit()
    return v


def fit_presence(X, Y, idx, cls):
    w, b = np.zeros((len(cls), X.shape[1]), np.float32), np.zeros(len(cls), np.float32)
    for j in range(len(cls)):
        m = LogisticRegression(C=C_PRES, max_iter=5000, class_weight="balanced").fit(X[idx], Y[idx, j])
        w[j], b[j] = m.coef_[0], m.intercept_[0]
    return w, b


def fit_direction(Xp, s, idx):
    m = LogisticRegression(C=C_DIR, max_iter=5000).fit(Xp[idx], s[idx] + 1)
    W, B = np.zeros((3, Xp.shape[1]), np.float32), np.full(3, -50.0, np.float32)
    W[m.classes_], B[m.classes_] = m.coef_, m.intercept_
    v = s[idx].astype(float)
    up, dn = (v > 0).sum(), (v < 0).sum()
    wt = np.where(v > 0, (up + dn) / (2 * max(up, 1)), np.where(v < 0, (up + dn) / (2 * max(dn, 1)), 1.0))
    r = Ridge(1.0).fit(Xp[idx], v * 0.5, sample_weight=wt)
    return W, B, r.coef_.astype(np.float32), np.float32(r.intercept_)


def best_threshold(p, y):
    """Threshold of the best F1 on out-of-fold probabilities (says so: a little optimistic)."""
    best = (0.5, -1)
    for t in np.arange(0.2, 0.96, 0.025):
        pr = p >= t
        tp = (pr & y).sum()
        f1 = 2 * tp / max(pr.sum() + y.sum(), 1)
        if f1 > best[1]:
            best = (float(round(t, 3)), f1)
    return best[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--publish", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    docs, labs = load(db)
    n = len(docs)
    counts = Counter(d for x in labs for d in {y["d"] for y in x})
    cls = [d for d in dv.DRIVERS if counts[d] >= dv.MIN_EXAMPLES]
    left = {d: counts[d] for d in dv.DRIVERS if d not in cls}
    print(f"{n} articles ; moteurs retenus {[(d, counts[d]) for d in cls]} ; écartés (< {dv.MIN_EXAMPLES}) {left}")
    Y = np.array([[d in {y['d'] for y in x} for d in cls] for x in labs])
    vd = embed_cached(db, {(p.id, "doc"): ne.doc_text(p) for p in docs})
    X = np.stack([vd[p.id, "doc"] for p in docs])
    pairs = [(i, y["d"], y["z"], y["s"]) for i, x in enumerate(labs) for y in x if y["d"] in cls]
    vq = embed_cached(db, {(docs[i].id, f"drv:{d}:{z}"): dv.question(docs[i], d, z) for i, d, z, _ in pairs})
    Xp = np.stack([vq[docs[i].id, f"drv:{d}:{z}"] for i, d, z, _ in pairs])
    S = np.array([s for *_, s in pairs])
    G = np.array([i for i, *_ in pairs])
    D = np.array([d for _, d, _, _ in pairs])
    zoned = {i: dv.zones_of(p) for i, p in enumerate(docs)}
    db.close()

    # out of fold: an article is never judged by a model that saw it
    P = np.zeros((SEEDS, n, len(cls)))
    R = np.zeros((SEEDS, len(pairs), 2))
    for s in range(SEEDS):
        fold = np.random.RandomState(s).randint(0, FOLDS, n)
        for f in range(FOLDS):
            tr, te = np.flatnonzero(fold != f), np.flatnonzero(fold == f)
            w, b = fit_presence(X, Y, tr, cls)
            P[s, te] = 1 / (1 + np.exp(-(X[te] @ w.T + b)))
            ptr, pte = np.flatnonzero(fold[G] != f), np.flatnonzero(fold[G] == f)
            W, B, rw, rb = fit_direction(Xp, S, ptr)
            z = Xp[pte] @ W.T + B
            z = np.exp(z - z.max(1, keepdims=True))
            pr = z / z.sum(1, keepdims=True)
            R[s, pte, 0], R[s, pte, 1] = pr[:, 2] - pr[:, 0], Xp[pte] @ rw + rb
    Pm = P.mean(0)
    thr = [best_threshold(Pm[:, j], Y[:, j]) for j in range(len(cls))]
    met = {"articles": n, "pairs": len(pairs), "drivers": {}}
    print(f"\n{'moteur':8} {'n':>4} {'AUC':>6} {'seuil':>6}  précision [IC95]        rappel [IC95]")
    for j, d in enumerate(cls):
        auc = roc_auc_score(Y[:, j], Pm[:, j])
        on, y = Pm[:, j] >= thr[j], Y[:, j]
        prec = boot(np.flatnonzero(on), y[on])
        rec = boot(np.flatnonzero(y), on[y])
        met["drivers"][d] = {"n": int(y.sum()), "auc": round(float(auc), 3), "threshold": thr[j], "precision": prec, "recall": rec}
        print(f"{d:8} {int(y.sum()):4} {auc:6.3f} {thr[j]:6.3f}  {prec}  {rec}")
    # direction: the checked reading (two heads agree) against the label
    sig = [[ne.signal(*R[s, k]) for k in range(len(pairs))] for s in range(SEEDS)]
    lab = np.array([[{"positive": 1, "neutral": 0, "negative": -1, "error": 9}[x["label"]] for x in row] for row in sig])
    print(f"\n{'moteur':8} {'n':>4} {'+/0/-':>10}  juste [IC95]           à rebours [IC95]       base   illisible")
    sens = {}
    for d in cls + ["tous"]:
        k = np.ones(len(pairs), bool) if d == "tous" else D == d
        if not k.any():
            continue
        ok = lab[:, k] != 9
        right = [(G[k][j], float(lab[s, k][j] == S[k][j])) for s in range(SEEDS) for j in np.flatnonzero(ok[s])]
        contra = [(G[k][j], float(lab[s, k][j] * S[k][j] < 0)) for s in range(SEEDS) for j in np.flatnonzero(ok[s])]
        c = Counter(S[k])
        base = max(c.values()) / k.sum()
        rr, cc = boot(*zip(*right)), boot(*zip(*contra))
        # the direction of a driver is read only when its lower bound beats always answering its commonest sign
        if d != "tous":
            sens[d] = bool(rr[1] > base)
        met["drivers"].setdefault(d, {}).update({"direction_ok": rr, "direction_contre": cc, "base": round(base, 3),
                                                 "illisible": round(1 - ok.mean(), 3), "signs": {str(k2): v for k2, v in c.items()}})
        print(f"{d:8} {k.sum():4} {c[1]:>3}/{c[0]:>2}/{c[-1]:>2}  {rr}  {cc}  {base:.2f}   {1 - ok.mean():.2f}")
    # zone: the currencies the article is about, against the zone labelled
    zl = [(i, y["z"]) for i, x in enumerate(labs) for y in x if dv.DRIVERS[y["d"]]["zoned"]]
    hit = [float(z in zoned[i]) for i, z in zl]
    print(f"sens établi (borne basse au-dessus de la base) : {[d for d, v in sens.items() if v]}")
    met["zone_recall"] = boot([i for i, _ in zl], hit)
    print(f"\nzone étiquetée parmi les zones lues : {met['zone_recall']} sur {len(zl)} couples")
    if not (a.save or a.publish):
        return 0
    w, b = fit_presence(X, Y, np.arange(n), cls)
    W, B, rw, rb = fit_direction(Xp, S, np.arange(len(pairs)))
    arrays = {"pres_w": w, "pres_b": b, "dir_w": W, "dir_b": B, "dirreg_w": rw, "dirreg_b": np.asarray(rb)}
    digest = hashlib.sha1(b"".join(arrays[k].tobytes() for k in sorted(arrays)) + json.dumps(thr).encode()).hexdigest()[:8]
    meta = {"id": f"drv:{digest}", "drivers": cls, "thresholds": thr, "direction": sens, "trained_at": utcnow().strftime("%Y-%m-%d"),
            "left_out": left, "metrics": met, "embed_model": ne.EMBED_MODEL}
    out = dv.DATA if a.publish else dv.LOCAL
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, meta=json.dumps(meta, ensure_ascii=False), **arrays)
    print(f"écrit : {out} ({out.stat().st_size // 1024} Ko), modèle {meta['id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
