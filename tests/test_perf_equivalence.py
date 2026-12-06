"""Non-regression of the speed work (2026-12): every faster path gives the same
answer as the code it replaced, kept here as the reference.

Run:  /opt/anaconda3/bin/python3 -m pytest tests -q
No network, no Ollama. Route-level check on real data: scripts/perf_bench.py compare.
"""
import os
import random
import re
import sys
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import artcatalog as C  # noqa: E402
from backend import articlebriefs as ab  # noqa: E402
from backend import fxcalls  # noqa: E402


# ---------------------------------------------------------------------------
# references: the code before the speed work
# ---------------------------------------------------------------------------
def ref_assets_in(text):
    out = []
    for a, b in fxcalls._PAIR_RE.findall(text):
        if a != b:
            code = ab.normalize_asset(f"{a}/{b}")[0]
            if code and code not in out:
                out.append(code)
    if fxcalls._DXY_RE.search(text) and "DXY" not in out:
        out.append("DXY")
    low = " " + text.lower() + " "
    for code, words in {**ab.COMMODITIES, **ab.INDICES}.items():
        ws = [w for w in words if w not in C._ASSET_SKIP]
        if code == "WTI":
            ws += ["oil price", "oil prices", "crude oil", "crude prices", "crude futures"]
        if any(re.search(r"(?<![\w])" + re.escape(w) + r"(?![\w])", low) for w in ws) and code not in out:
            out.append(code)
    return out


def ref_group_duplicates(rows, vecs, brief_groups):
    rows_t = sorted(rows, key=lambda r: (r["_av"] or datetime.min, r["id"]))
    leaders, by_title = [], {}
    for r in rows_t:
        gid = None
        tk = C._title_key(r["title"])
        if len(tk) > 12 and tk in by_title:
            gid = by_title[tk]
        v = vecs.get(r["id"])
        if gid is None and v is not None and r["_av"]:
            nums = C.title_numbers(r["title"])
            bgs = brief_groups.get(r["id"], set())
            best, best_cos = None, -1.0
            for ld in leaders:
                lv = vecs.get(ld["id"])
                if lv is None or not ld["_av"] or (r["_av"] - ld["_av"]) > timedelta(hours=C.DUP_HOURS):
                    continue
                c = float(v @ lv)
                thr = C.DUP_COS
                if nums & ld["_nums"]:
                    thr = min(thr, C.DUP_COS_NUMBER)
                if bgs & brief_groups.get(ld["id"], set()):
                    thr = min(thr, C.DUP_COS_SHEET)
                if c >= thr and c > best_cos:
                    best, best_cos = ld, c
            if best is not None:
                gid = best["grp"]
        if gid is None:
            gid = r["ref"]
            r["_nums"] = C.title_numbers(r["title"])
            leaders.append(r)
        r["grp"] = gid
        by_title.setdefault(tk, gid)
    sizes = {}
    for r in rows:
        sizes[r["grp"]] = sizes.get(r["grp"], 0) + 1
    for r in rows:
        r["dup_n"] = sizes[r["grp"]]
        r.pop("_nums", None)


def ref_is_fuzzy_dup(sig, seen_sigs):
    if len(sig) < 4:
        return False
    for s in seen_sigs:
        if not s:
            continue
        inter = len(sig & s)
        union = len(sig | s)
        if union and inter / union >= 0.82:
            return True
    return False


# ---------------------------------------------------------------------------
TEXTS = [
    "EUR/USD slips as the dollar index (DXY) firms; gold and silver gain, Brent crude rises",
    "S&P 500 futures and the Nasdaq 100 rally; Nikkei 225 and DAX follow, oil prices fall",
    "Crude oil inventories drop; natural gas and copper prices climb, WTI at $70",
    "USDJPY breaks 150 while GBP/USD holds; FTSE 100 and CAC 40 mixed",
    "Hang Seng and Euro Stoxx 50 slide; XAU/USD record high, dow jones flat",
    "no asset named here at all, just a macro sentence about inflation",
    "crude futures and crude prices: oil-price shock? gold-mining stocks",
]


def test_assets_in_same_as_reference():
    rnd = random.Random(7)
    words = " ".join(TEXTS).split()
    samples = list(TEXTS) + [" ".join(rnd.choice(words) for _ in range(rnd.randint(3, 40))) for _ in range(400)]
    for t in samples:
        assert C.assets_in(t) == ref_assets_in(t), t


def _rows(n, seed):
    rnd = np.random.default_rng(seed)
    centers = rnd.normal(size=(max(3, n // 6), 256)).astype(np.float32)
    t0 = datetime(2026, 12, 1)
    rows, vecs, bgroups = [], {}, {}
    titles = ["CPI rose 2.2% in November", "Fed cuts rates by 0.25", "Oil jumps on OPEC cut",
              "Payrolls rose 150k", "Yen weakens past 150", "ECB holds rates at 2.0%"]
    for i in range(n):
        pid = f"{i:08x}-0000-0000-0000-000000000000"
        c = centers[i % len(centers)]
        v = c + rnd.normal(scale=rnd.choice([0.2, 0.5, 0.9]), size=256).astype(np.float32)
        v = (v / np.linalg.norm(v)).astype(np.float32)
        if i % 11 != 0:                              # some rows without a vector
            vecs[pid] = v
        av = None if i % 17 == 0 else t0 + timedelta(minutes=int(rnd.integers(0, 60 * 24 * 5)))
        title = titles[i % len(titles)] + ("" if i % 5 else f" update {i}")
        if i % 7 == 0:
            bgroups[pid] = {f"g{i % 3}"}
        rows.append({"id": pid, "ref": C._ref(pid), "title": title, "_av": av})
    return rows, vecs, bgroups


def test_group_duplicates_same_as_reference():
    for seed in range(6):
        rows, vecs, bg = _rows(240, seed)
        a = [dict(r) for r in rows]
        b = [dict(r) for r in rows]
        C.group_duplicates(a, vecs, bg)
        ref_group_duplicates(b, vecs, bg)
        assert [(r["grp"], r["dup_n"]) for r in a] == [(r["grp"], r["dup_n"]) for r in b]


def test_sig_index_same_as_list_scan():
    from scripts import ingest
    rnd = random.Random(3)
    vocab = [f"w{i:03d}" for i in range(300)]
    base = [frozenset(rnd.sample(vocab, rnd.randint(0, 14))) for _ in range(1500)]
    idx = ingest.SigIndex(base)
    lst = list(base)
    probes = []
    for _ in range(1500):
        s = set(rnd.choice(base))
        for _ in range(rnd.randint(0, 3)):           # near duplicates: drop / add a word
            if s and rnd.random() < 0.5:
                s.discard(rnd.choice(sorted(s)))
            else:
                s.add(rnd.choice(vocab))
        probes.append(frozenset(s))
    probes += [frozenset(rnd.sample(vocab, k)) for k in (0, 3, 4, 5, 9, 20) for _ in range(30)]
    hits = 0
    for p in probes:
        got = ingest._is_fuzzy_dup(p, idx)
        assert got == ref_is_fuzzy_dup(p, lst), sorted(p)
        hits += got
        idx.append(p)
        lst.append(p)
    assert hits > 100                                # the probes do exercise the positive case
    assert len(idx) == len(lst) and list(idx) == lst


def test_prototypes_disk_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "PROTO_DISK_DIR", str(tmp_path))
    monkeypatch.setattr(C, "_PROTO_CACHE", {})
    calls = []

    def emb(texts):
        calls.append(len(texts))
        return np.ones((len(texts), 8), dtype=np.float32)
    a = C.prototypes("m@8", emb, persist=True)
    monkeypatch.setattr(C, "_PROTO_CACHE", {})
    b = C.prototypes("m@8", emb, persist=True)       # a new process: read from disk
    assert calls == [len(a["names"])]
    assert np.array_equal(a["vecs"], b["vecs"]) and a["names"] == b["names"]
    monkeypatch.setattr(C, "_PROTO_CACHE", {})
    C.prototypes("m@8", emb)                         # not persisted: embeds
    assert len(calls) == 2
