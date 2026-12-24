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
    k.setdefault("created_at", utcnow())
    return Paper(id=f"p{N[0]}", title=title, abstract=k.pop("abstract", ""), source_url=f"https://x.test/{N[0]}",
                 published_date=utcnow() - timedelta(hours=hours), **k)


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
    assert r["EUR"]["score"] == -r["USD"]["score"] == 0.6           # the first currency decides
    assert E.title_pair("EURUSD slides") == ("EUR", "USD")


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


def test_sign_is_stated_only_when_the_interval_leaves_zero_out():
    for vals in ([(0.5 + 0.1 * (i % 3), 1) for i in range(20)], [(0.3 if i % 3 else -0.5, 1) for i in range(20)]):
        m = E.weighted(vals)
        assert m["lo"] <= m["net"] <= m["hi"]
        assert (m["sign"] != 0) == (m["lo"] > 0 or m["hi"] < 0)
    assert m["sign"] == 0 and m["label"] == "partagé"


def test_articles_of_one_story_or_one_outlet_are_not_independent():
    vals = [(0.4, 1)] * 10 + [(-0.1, 1)] * 10
    alone = E.weighted([(s, w, i, i) for i, (s, w) in enumerate(vals)])
    story = E.weighted([(s, w, i // 4, i) for i, (s, w) in enumerate(vals)])
    outlet = E.weighted([(s, w, i, i // 4) for i, (s, w) in enumerate(vals)])
    assert alone["sign"] == 1 and story["err"] > alone["err"] and outlet["err"] > alone["err"]
    assert E.weighted([(0.9, 1, i, "one outlet") for i in range(20)])["label"] == "trop peu"


def test_student_quantile():
    assert [round(E.t95(d), 2) for d in (5, 10, 30, 1000)] == [2.57, 2.23, 2.04, 1.96]


def test_one_scale_for_every_article_keeps_the_sign():
    reads = [{"importance": i % 100, "fx": {"USD": {"score": s}, "NZD": {"score": s / 2}}} for i in range(1, 200) for s in (0.6, -0.4)]
    n = E.norm_constants(reads)
    r = E.normalise({"importance": 80.0, "fx": {"USD": {"score": -0.6}, "NZD": {"score": 0.3}, "EUR": {"score": None, "label": "error"}}}, n)
    assert r["fx"]["USD"]["z"] == pytest.approx(-r["fx"]["NZD"]["z"], abs=0.02) and r["fx"]["USD"]["z"] < 0
    assert 75 <= r["pct"] <= 85 and "z" not in r["fx"]["EUR"]
    assert "z" not in E.normalise({"importance": 80.0, "fx": {"USD": {"score": 1.0}}}, None)["fx"]["USD"]


def test_extremes_mark_the_first_hour_of_an_episode():
    def p(i, z, sign=None):
        return {"t": i, "z": z, "net": z, "lo": 0, "hi": 0, "n": 9, "sign": (1 if z > 0 else -1) if sign is None and z else sign or 0}
    s = [p(0, 1.5), p(1, 2.2), p(2, 2.8), p(3, 1.4), p(4, 2.1), p(5, 0.4), p(6, 2.3), p(7, -2.4), p(8, -2.5, sign=0)]
    assert [(e["t"], e["dir"]) for e in E.extremes(s)] == [(1, 1), (6, 1), (7, -1)]
    assert E.extremes([p(0, 3.0, sign=0), p(1, None and 0 or 0.0)]) == []          # sign not established: no mark


def test_pulse_never_looks_ahead(db):
    now = utcnow().replace(microsecond=0)
    rows = []
    for h in range(0, 24 * 16, 2):
        t = now - timedelta(hours=h + 3)
        rows.append(paper(f"Daily story {h}", source=f"S{h % 7}", created_at=t, hours=h + 3,
                          news_read=read(USD=0.1 * ((h // 2) % 5 - 2))))
    db.add_all(rows)
    db.commit()
    def usd(at):
        return {z["zone"]: z for z in E.pulse(db, days=30, now=at)["zones"]}["USD"]
    before = usd(now - timedelta(hours=30))
    late = [paper(f"Shock {i}", source=f"T{i % 6}", hours=2, created_at=now - timedelta(hours=2),
                  news_read={**read(USD=0.9), "themes": [{"theme": f"t{i % 9}", "p": 1.0}]}) for i in range(30)]
    db.add_all(late)
    db.commit()
    assert usd(now - timedelta(hours=30)) == before                       # the past is not rewritten
    z = usd(now)
    assert z["extremes"] and z["extremes"][-1]["dir"] == 1 and z["extremes"][-1]["why"][0]["title"].startswith("Shock")
    assert all(p["z"] is None for p in z["series"][:24 * 10])              # 10 days of past are needed

def test_board_counts_copies_once_and_leaves_errors_out(db):
    rows = [paper(f"Story number {i}", source=f"M{i}", hours=1 + 5 * i, news_read=read(USD=-0.5)) for i in range(9)]
    rows += [paper("Same story everywhere", source=f"S{i}", news_read=read(USD=0.3)) for i in range(5)]
    rows += [paper("Broken", news_read=read(status="erreur", USD=None))]
    db.add_all(rows)
    db.commit()
    z = {x["zone"]: x for x in E.zone_board(db)["zones"]}["USD"]
    assert z["n"] == 10 and z["net"] == pytest.approx(-0.39, abs=0.05) and z["label"] == "baisse"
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


# --- rang de sélection des articles à lire -----------------------------------------------------------
def _rd(imp, risk=0.0, fx=None):
    return {"status": "ok", "importance": imp, "risk": {"score": risk}, "fx": {c: {"z": z} for c, z in (fx or {}).items()}}


def _ref():
    import random
    rnd = random.Random(0)
    reads = []
    for i in range(2000):
        fx = {}
        if i % 2:
            fx[rnd.choice(["USD", "EUR"])] = rnd.uniform(-3, 3)
        reads.append(_rd(rnd.uniform(0, 100), rnd.uniform(-1, 1), fx))
    return E.selection_reference(reads)


def test_selection_counts_importance_and_impact_not_risk():
    ref = _ref()
    a = E.selection(_rd(95, 0.0, {"USD": 2.5}), ref)
    b = E.selection(_rd(95, 0.99, {"USD": 2.5}), ref)
    c = E.selection(_rd(95, 0.0), ref)
    assert a["sel"] == b["sel"] and b["risk"] > a["risk"]          # tone given, not counted
    assert a["sel"] > c["sel"] and c["impact"] == 0                 # no currency read: no impact
    assert a["sel"] >= 90 and 0 <= c["sel"] <= 100


def test_selection_ticker_legs():
    ref = _ref()
    r = _rd(80, 0.2, {"EUR": 2.0})
    assert E.selection(r, ref, ["USD"])["impact"] == 0
    assert E.selection(r, ref, ["EUR", "USD"])["impact"] > 50
    s = E.selection(r, ref, [])                                     # asset the engine does not read
    assert s["impact"] is None and s["sel"] == s["importance"]
    assert E.selection({"status": "erreur"}, ref) is None and E.selection(r, None) is None


def test_ticker_legs():
    from backend import artcatalog as ac
    assert ac.ticker_legs("EURUSD") == (["EUR", "USD"], "EUR/USD")
    assert ac.ticker_legs("eur/usd") == (["EUR", "USD"], "EUR/USD")
    assert ac.ticker_legs("JPY") == (["JPY"], None)
    assert ac.ticker_legs("DXY") == (["USD"], "DXY")
    assert ac.ticker_legs("NAS100") == ([], "NDX")
    assert ac.ticker_legs("XAUUSD") == ([], "XAU/USD")
    assert ac.ticker_legs(None) == (None, None)


def test_fx_calls_read_the_headline_and_the_quote_side():
    from types import SimpleNamespace as NS
    from backend.fxcalls import extract_calls
    def calls(t, abstract=""):
        return [(c["pair"], c["bias"]) for c in extract_calls(NS(title=t, abstract=abstract, currency_pairs=["USD/JPY"]))]
    assert calls("Yen strengthens after BoJ hike") == [("USD/JPY", "bearish")]
    assert calls("Euro falls against the US dollar") == [("EUR/USD", "bearish")]
    assert calls("EUR/USD: downside risks into year-end") == [("EUR/USD", "bearish")]
    assert calls("Global equity outlook 2027", "The dollar rallies and the yen is weaker") == []


def test_down_verbs_of_december():
    from backend.newsengine import written_direction as w
    for t in ("Euro surrenders gains", "Pound struggles near lows", "Kiwi languishes below 0.58", "Dollar corrects lower"):
        c = {"E": "EUR", "P": "GBP", "K": "NZD", "D": "USD"}[t[0]]
        assert w(t, c) == -1, t
    assert w("Dollar corrects higher", "USD") != -1


def test_projection_is_not_a_print():
    from datetime import datetime
    from backend.macrofacts import _published
    d = datetime(2026, 12, 10)
    assert not _published("2027", d) and not _published("2027-Q1", d)
    assert not _published("2026", d, "GDP is projected at 1.2% in 2026")
    assert _published("2026-11", d, "CPI rose 2.1%, above forecasts") and _published("", d)


def test_ollama_embed_limits_context_and_keep_alive(monkeypatch):
    import httpx
    from backend import newsengine

    captured = {}

    class DummyResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"embeddings": [[3.0, 4.0]]}

    class DummyClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, path, json=None):
            captured["path"] = path
            captured["json"] = json
            return DummyResp()

    monkeypatch.setattr(httpx, "Client", DummyClient)
    out = newsengine.ollama_embed(["Fed holds rates"])
    assert out.shape == (1, 2)
    assert captured["path"] == "/api/embed"
    assert captured["json"]["keep_alive"] == "60s"
    assert captured["json"]["options"] == {"num_ctx": 2048}
