"""Drivers of the news (backend/drivers.py): closed list, reading, board and stories.

In-memory SQLite, fake model and fake embedder: no Ollama, no network.
"""
import os
import sys
from datetime import timedelta

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from backend import drivers as dv  # noqa: E402
from backend import newsengine as ne  # noqa: E402
from backend.models import Base, NewsVector, Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

DIM = 1024


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def unit(seed, base=None, mix=0.0):
    v = np.random.RandomState(seed).randn(DIM).astype(np.float32)
    if base is not None:
        v = mix * base + (1 - mix) * v / np.linalg.norm(v)
    return v / np.linalg.norm(v)


def fake_model(sens=None, thr=0.5):
    """Presence of driver j = first coordinate j of the vector; direction = sign of coordinate 10."""
    drivers = ["cb", "trade", "nrj", "geo.me"]
    pw = np.zeros((len(drivers), DIM), np.float32)
    for j in range(len(drivers)):
        pw[j, j] = 40.0
    dw = np.zeros((3, DIM), np.float32)
    dw[2, 10], dw[0, 10] = 40.0, -40.0
    rw = np.zeros(DIM, np.float32)
    rw[10] = 5.0
    arrays = {"pres_w": pw, "pres_b": np.full(len(drivers), -4.0, np.float32), "dir_w": dw,
              "dir_b": np.zeros(3, np.float32), "dirreg_w": rw, "dirreg_b": np.float32(0)}
    meta = {"id": "drv:test", "drivers": drivers, "thresholds": [thr] * len(drivers),
            "direction": sens if sens is not None else {"cb": True, "trade": False, "nrj": True, "geo.me": False}}
    return dv.Model(arrays, meta)


def vec(on=(), seed=0, up=None):
    v = np.zeros(DIM, np.float32)
    v[20:] = np.random.RandomState(seed).randn(DIM - 20) * 0.01
    for j in on:
        v[j] = 0.2
    if up is not None:
        v[10] = 0.2 if up else -0.2
    return v


N = [0]


def paper(title, hours=1.0, source="Reuters", **k):
    N[0] += 1
    return Paper(id=f"d{N[0]}", title=title, abstract=k.pop("abstract", ""), source=source, source_url=f"https://x.test/{N[0]}",
                 clean_title_hash=f"h{N[0]}", created_at=utcnow(), published_date=utcnow() - timedelta(hours=hours), **k)


# ── the closed list ──────────────────────────────────────────────────────────
def test_every_driver_says_what_plus_and_minus_mean():
    for d, x in dv.DRIVERS.items():
        assert x["fr"] and x["plus"] and x["minus"] and len(x["q"]) == 2, d
    assert set(dv.ZONES) == set(ne.CCY_NAME) | {"GLB"}


def test_a_global_driver_keeps_no_zone():
    got = dv.label_drivers({"drivers": [{"d": "trade", "z": "USD", "s": 1}, {"d": "cb", "z": "JPY", "s": -1},
                                        {"d": "cb", "z": None, "s": 0}, {"d": "nope", "z": None, "s": 1}]})
    assert got == [{"d": "trade", "z": "GLB", "s": 1}, {"d": "cb", "z": "JPY", "s": -1}, {"d": "cb", "z": "GLB", "s": 0}]


def test_the_question_names_the_zone_and_both_directions():
    p = paper("Fed raises rates", abstract="The Federal Reserve raised its policy rate. Markets fell.")
    q = dv.question(p, "cb", "USD")
    assert "US dollar (USD) area" in q and "tighter" in q and "easier" in q and q.startswith("Instruct:")
    assert "area" not in dv.question(p, "trade", "GLB")


def test_labelled_file_is_well_formed():
    labs = dv.load_labels()
    assert len(labs) >= 1000
    for x in labs.values():
        for d in x["drivers"]:
            assert d["d"] in dv.DRIVERS and d["z"] in dv.ZONES and d["s"] in (-1, 0, 1)


# ── reading ──────────────────────────────────────────────────────────────────
def test_reading_keeps_drivers_over_threshold_and_direction_only_when_measured(monkeypatch):
    m = fake_model()
    monkeypatch.setattr(dv, "get_model", lambda: m)
    p1 = paper("Fed hikes, oil jumps", abstract="The Federal Reserve raised rates.")
    p2 = paper("Tariffs on China", abstract="New duties.")
    p3 = paper("Company results")
    asked = {}

    def vec_of(w):
        asked.update(w)
        return {k: vec(up=k[1].startswith("drv:cb")) for k in w}
    out = dv.read([p1, p2, p3], np.stack([vec((0, 2)), vec((1,)), vec(())]), vec_of)
    assert [x["d"] for x in out[0]] == ["cb", "nrj"] or [x["d"] for x in out[0]] == ["nrj", "cb"]
    cb = next(x for x in out[0] if x["d"] == "cb")
    assert cb["z"] == "USD" and cb["label"] == "positive" and cb["score"] > 0
    ne.check(cb["score"], cb["label"])
    assert out[1] == [{"d": "trade", "z": "GLB", "p": out[1][0]["p"], "sens": False}]
    assert out[2] == []
    assert not any("trade" in k[1] for k in asked)          # no question for a driver whose direction is not read


def test_two_heads_of_opposite_sign_make_an_unreadable_direction(monkeypatch):
    m = fake_model()
    m.a["dirreg_w"] = -m.a["dirreg_w"]
    monkeypatch.setattr(dv, "get_model", lambda: m)
    out = dv.read([paper("Fed hikes", abstract="The Federal Reserve raised rates.")], np.stack([vec((0,))]),
                  lambda w: {k: vec(up=True) for k in w})
    assert out[0][0]["label"] == "error" and out[0][0]["score"] is None
    assert dv.word("cb", out[0][0]) == "illisible"


def test_at_most_three_drivers(monkeypatch):
    m = fake_model(sens={})
    monkeypatch.setattr(dv, "get_model", lambda: m)
    out = dv.read([paper("Everything")], np.stack([vec((0, 1, 2, 3))]), lambda w: {})
    assert len(out[0]) == dv.MAX_DRIVERS


def test_no_model_no_drivers(monkeypatch):
    monkeypatch.setattr(dv, "get_model", lambda: None)
    assert dv.read([paper("x")], np.zeros((1, DIM)), lambda w: {}) == [[]]


def test_reading_identity_carries_both_models(monkeypatch):
    m = fake_model()
    monkeypatch.setattr(dv, "get_model", lambda: m)
    assert ne.current_id() == f"{ne.get_model().id}+drv:test"
    assert ne.engine_part(ne.current_id()) == ne.get_model().id
    monkeypatch.setattr(dv, "get_model", lambda: None)
    assert ne.current_id() == ne.get_model().id


# ── board and stories ────────────────────────────────────────────────────────
def put(db, title, hours, drivers, source="Reuters", v=None, imp=60.0):
    p = paper(title, hours=hours, source=source)
    p.news_read = {"importance": imp, "themes": [], "risk": {"score": 0.0, "label": "neutral", "check": 0.0}, "fx": {},
                   "drivers": drivers, "basis": "titre", "status": "ok", "errors": [], "model": "x"}
    p.news_model = "x"
    db.add(p)
    if v is not None:
        db.add(NewsVector(paper_id=p.id, kind="doc", text_hash="h", vec=v.astype(np.float16).tobytes(), created_at=utcnow()))
    return p


def test_board_heat_direction_and_stories(db, monkeypatch):
    m = fake_model()
    monkeypatch.setattr(dv, "get_model", lambda: m)
    fed, oil = unit(1), unit(2)
    cb_up = {"d": "cb", "z": "USD", "p": 0.9, "score": 0.8, "label": "positive", "check": 0.5}
    k = 0
    for day in range(2, 20):                                # the past: a steady flow, little Fed
        for i in range(60):
            k += 1
            put(db, f"filler {k}", 24 * day + i % 24, [cb_up] if i <= day % 3 else [], source=f"S{i % 7}")
    for i in range(12):                                     # now: one Fed story told by many outlets
        put(db, f"Fed raises rates, version {i}", 1 + 3 * i, [cb_up], source=f"M{i}", v=unit(100 + i, fed, 0.8))
    for i in range(3):
        put(db, f"Oil supply tightens {i}", 2 + i, [{"d": "nrj", "z": "GLB", "p": 0.8, "score": 0.6, "label": "positive",
                                                    "check": 0.4}], source=f"O{i}", v=unit(200 + i, oil, 0.8))
    for i in range(50):
        put(db, f"other now {i}", 1 + i % 40, [], source="Z")
    db.commit()
    b = dv.board(db, hours=48, history_days=18)
    assert b["ok"] and b["events"] == 65
    cb = next(r for r in b["drivers"] if r["driver"] == "cb")
    assert cb["n"] == 12 and cb["heat_z"] is not None and cb["heat_z"] > 2
    assert cb["net"]["sign"] == 1 and cb["net"]["lo"] > 0
    assert cb["zones"][0]["zone"] == "USD"
    assert len(cb["stories"]) == 1 and cb["stories"][0]["media"] == 12
    nrj = next(r for r in b["drivers"] if r["driver"] == "nrj")
    assert nrj["stories"][0]["articles"] == 3 and nrj["net"]["label"] == "trop peu"
    trade = next(r for r in b["drivers"] if r["driver"] == "trade")
    assert trade["direction_read"] is False and "net" not in trade
    assert b["drivers"][0]["driver"] == "cb"                # hottest first


def test_copies_count_once(db, monkeypatch):
    m = fake_model()
    monkeypatch.setattr(dv, "get_model", lambda: m)
    d = [{"d": "nrj", "z": "GLB", "p": 0.8, "score": 0.6, "label": "positive", "check": 0.4}]
    for s in ("A", "B", "C"):
        put(db, "Oil jumps on Hormuz attack", 2, d, source=s, v=unit(5))
    db.commit()
    nrj = next(r for r in dv.board(db)["drivers"] if r["driver"] == "nrj")
    assert nrj["n"] == 1 and nrj["stories"][0]["media"] == 3


def test_no_model_says_what_is_missing(db, monkeypatch):
    monkeypatch.setattr(dv, "get_model", lambda: None)
    b = dv.board(db)
    assert b["ok"] is False and "train_drivers" in b["error"]
