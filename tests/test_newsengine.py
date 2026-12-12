"""News engine (backend/newsengine.py) and reading pass (backend/reader.py).

The rule under test: a score and its tone always agree, otherwise it is an error.
In-memory SQLite, fake embedder: no Ollama, no network.
"""
import os
import sys
import zlib
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from backend import newsengine as E  # noqa: E402
from backend import reader as R  # noqa: E402
from backend.models import Base, NewsVector, Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def fake_embed(texts):
    out = np.stack([np.random.RandomState(zlib.crc32(t.encode())).randn(1024) for t in texts]).astype(np.float32)
    return out / np.linalg.norm(out, axis=1, keepdims=True)


N = [0]


def paper(title, hours=1.0, **k):
    N[0] += 1
    k.setdefault("source", "Reuters")
    k.setdefault("clean_title_hash", f"h{N[0]}")
    return Paper(id=f"p{N[0]}", title=title, abstract=k.pop("abstract", ""), source_url=f"https://x.test/{N[0]}",
                 published_date=utcnow() - timedelta(hours=hours), created_at=utcnow(), **k)


# ── the rule ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("s", [-1, -0.5, -0.25, -0.249, 0, 0.1, 0.25, 0.9, 1])
def test_label_derived_from_score_always_passes(s):
    E.check(s, E.label_of(s))


@pytest.mark.parametrize("s,lab", [(0.5, "negative"), (-0.5, "positive"), (0.5, "neutral"), (0.1, "positive"),
                                   (None, "neutral"), (0.4, "error"), (float("nan"), "neutral"), (1.5, "positive")])
def test_contradiction_raises(s, lab):
    with pytest.raises(E.ScoreToneMismatch):
        E.check(s, lab)


def test_two_heads_of_opposite_sign_are_an_error_without_score():
    r = E.signal(0.6, -0.3)
    assert r["score"] is None and r["label"] == "error" and r["raw"] == 0.6
    assert E.signal(0.6, 0.3)["label"] == "positive"
    assert E.signal(0.1, -0.3)["label"] == "neutral"            # no direction stated: nothing to contradict


def test_database_refuses_a_contradictory_row(db):
    p = paper("Stocks fall", analysis_engine="horacle_news_1", sentiment_score=0.6, sentiment_label="negative")
    db.add(p)
    with pytest.raises(E.ScoreToneMismatch):
        db.commit()
    db.rollback()
    p = paper("Stocks rise", analysis_engine="horacle_news_1", sentiment_score=0.6, sentiment_label="positive")
    db.add(p)
    db.commit()
    p.sentiment_score = -0.6                                    # a later update alone is refused as well
    with pytest.raises(E.ScoreToneMismatch):
        db.commit()


# ── headlines ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("title,want", [
    ("Euro falls against US Dollar", {"EUR": -1, "USD": 1}),
    ("EUR/USD drops below 1.08", {"EUR": -1, "USD": 1}),
    ("British Pound gives back gains against Japanese Yen", {"GBP": -1, "JPY": 1}),
    ("Canadian Dollar gains after reaching 20-month lows", {"CAD": 1}),
    ("Dollar firms after Fed; weak yen spurs caution", {"USD": 1}),
    ("USD/JPY tops 160 with no intervention", {}),
    ("Could the euro fall further?", {}),
    ("Dollar General shares jump", {}),
])
def test_direction_written_in_the_headline(title, want):
    assert {c: d for c in E.CCY_NAME if (d := E.written_direction(title, c))} == want


def test_pair_headline_gives_opposite_signs():
    r = E.fx_signals("EUR/USD outlook: what next", {"EUR": (0.6, 0.3), "USD": (0.1, 0.1)})
    assert r["EUR"]["score"] == -r["USD"]["score"] == 0.25


def test_reading_against_the_headline_is_an_error():
    r = E.fx_signals("Euro falls to a one-year low", {"EUR": (0.7, 0.4)})
    assert r["EUR"]["label"] == "error" and r["EUR"]["score"] is None and "baisse" in r["EUR"]["error"]


# ── scoring ───────────────────────────────────────────────────────────────────
def test_scoring_writes_one_reading_and_excludes_datasets(db):
    body = "The euro weakened on Friday after the data. " * 40
    db.add_all([paper("ECB keeps rates", full_text=body, text_access="full"),
                paper("FTSE 100 rises", abstract="UK shares closed higher on Friday after a calm session in London."),
                paper('IRT_ST_M - "Dataset: updated data"', source="Eurostat")])
    db.commit()
    out = E.score_pending(db, days=3, embed=fake_embed, log=lambda *_: None)
    assert out["stats"]["dataset"] == 1 and out["stats"]["ok"] + out["stats"].get("erreur", 0) == 2
    for p in db.query(Paper):
        rd = p.news_read
        if rd["status"] == "dataset":
            assert p.sentiment_score is None and p.sentiment_label is None and rd["fx"] == {}
            continue
        assert p.impact_score == rd["importance"] and p.sentiment_score == rd["risk"]["score"]
        for s in [rd["risk"], *rd["fx"].values()]:
            E.check(s["score"], s["label"])
    assert E.score_pending(db, days=3, embed=fake_embed)["pending"] == 0
    assert E.health(db)["mismatches"] == 0


def test_new_text_is_scored_again_and_vectors_are_cached(db):
    db.add(paper("ECB keeps rates"))
    db.commit()
    E.score_pending(db, embed=fake_embed)
    n = db.query(NewsVector).count()
    p = db.query(Paper).one()
    assert p.news_read["basis"] == "titre" and n >= 1
    p.full_text, p.text_access, p.text_fetched_at = "The ECB held. " * 80, "full", utcnow() + timedelta(seconds=1)
    db.commit()
    assert E.score_pending(db, embed=fake_embed)["pending"] == 1
    assert db.query(Paper).one().news_read["basis"] == "texte" and db.query(NewsVector).count() == n


def test_currency_question_reads_the_sentences_that_name_it():
    p = SimpleNamespace(id="1", title="Markets wrap", abstract="", source="Reuters", text_access="full",
                        full_text="Stocks were mixed across the region in thin trading today. "
                                  "The Japanese yen weakened after the Bank of Japan meeting ended. " + "Oil was flat on the day. " * 40)
    t = E.fx_text(p, "JPY")
    assert "yen weakened" in t and "Stocks were mixed" not in t and "Japanese yen (JPY)" in t


# ── board ─────────────────────────────────────────────────────────────────────
def read(imp=60.0, basis="texte", status="ok", **fx):
    f = {c: ({"score": None, "label": "error", "check": 0, "error": "x"} if v is None else
             {"score": v, "label": E.label_of(v), "check": v}) for c, v in fx.items()}
    return {"importance": imp, "themes": [{"theme": "rates", "p": 0.9}], "risk": {"score": 0.0, "label": "neutral", "check": 0},
            "fx": f, "basis": basis, "status": status, "errors": [], "model": "t"}


def test_direction_needs_events_and_a_margin_without_zero():
    assert E.weighted([])["label"] == "muet"
    assert E.weighted([(0.9, 1)] * 7)["label"] == "trop peu"
    assert E.weighted([(0.9, 1)] * 8)["label"] == "hausse"
    assert E.weighted([(0.9, 1), (-0.9, 1)] * 6)["label"] == "partagé"


def test_board_counts_copies_once_and_leaves_errors_out(db):
    rows = [paper(f"Story number {i}", news_read=read(USD=-0.5)) for i in range(9)]
    rows += [paper("Same story everywhere", source=f"S{i}", news_read=read(USD=0.9)) for i in range(5)]
    rows += [paper("Broken", news_read=read(status="erreur", USD=None))]
    db.add_all(rows)
    db.commit()
    z = {x["zone"]: x for x in E.zone_board(db)["zones"]}["USD"]
    assert z["n"] == 10 and z["net"] == pytest.approx((0.9 - 9 * 0.5) / 10, abs=0.01) and z["label"] == "baisse"
    assert z["coverage"]["erreurs"] == 1 and z["errors"][0]["title"] == "Broken"
    assert z["up"][0]["media"] == 5 and len(z["down"]) == 4
    gbp = {x["zone"]: x for x in E.zone_board(db)["zones"]}["GBP"]
    assert gbp["net"] is None and gbp["label"] == "muet"


# ── reading pass ──────────────────────────────────────────────────────────────
def test_reading_pass_never_asks_a_paywall_and_stops_on_a_blocked_site(db, monkeypatch):
    monkeypatch.setattr(R, "PAUSE", 0)
    monkeypatch.setattr(R, "WORKERS", 1)
    monkeypatch.setattr(R.fulltext, "is_paywall_domain", lambda u: "pay" in u)
    good = [paper(f"Inflation story number {i}") for i in range(2)]
    pay = paper("Paywalled story here")
    pay.source_url = "https://pay.test/1"
    wall = [paper(f"Blocked story number {i}") for i in range(R.BLOCK_AFTER + 4)]
    for w in wall:
        w.source_url = "https://wall.example/" + w.id
    db.add_all(good + [pay] + wall)
    db.commit()
    asked = []

    def fetch(p, timeout):
        asked.append(p.source_url)
        if "wall" in p.source_url:
            return "", "abstract", "abstract"
        return "Inflation story with a real body. " * 30, "html", "full"
    out = R.read_pending(db, fetch=fetch, log=lambda *_: None)
    assert out["stats"]["full"] == 2 and out["stats"]["paywall"] == 1
    assert not any("pay.test" in u for u in asked) and sum("wall" in u for u in asked) == R.BLOCK_AFTER
    assert R.read_pending(db, fetch=fetch, log=lambda *_: None)["pending"] == 0        # no retry before RETRY_HOURS


def test_a_cookie_wall_is_not_the_article():
    assert not R.matches_title("Fed raises rates again", "Please accept cookies to continue on this site")
    assert R.matches_title("Fed raises rates again", "The Fed raises its policy rate")
