"""Tests of backend/articlebriefs.py: JSON validation against the text read,
asset codes, dedup groups, importance, point-in-time reads, gate, and the
paywall / linked-PDF provenance of backend/fulltext.py.

Run:  /opt/anaconda3/bin/python3 -m pytest tests -q
Everything runs on an in-memory SQLite database; no LLM, no network.
"""
import json
import os
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import articlebriefs as ab  # noqa: E402
from backend import fulltext  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

ING_TEXT = (
    "Equity markets start the week in a better mood. US labour market data is expected to remain robust. "
    "NFP jobs are expected to rise a robust +90k after a +165k gain in October. "
    "We think EUR/USD will fall towards 1.08 over coming months. "
    "DXY can probably consolidate in a 104.00-104.60 range this week. "
    "Switzerland Q3 GDP -0.1% vs +0.2% q/q expected. "
    "The ECB left its deposit rate unchanged at 2.00% on Thursday.")


def paper(pid="p1", source="ING THINK", title="FX Daily: Jobs data to keep dollar supported", hours_ago=1,
          precision="datetime"):
    now = utcnow()
    return SimpleNamespace(id=pid, title=title, abstract="", source=source, published_date=now - timedelta(hours=hours_ago),
                           published_precision=precision, created_at=now - timedelta(hours=hours_ago),
                           source_url="https://example.org/a", pdf_url=None, full_text=None, brief_at=None)


def item(kind="fact", quote="", **kw):
    d = {"kind": kind, "quote": quote, "who": None, "value": None, "consensus": None, "previous": None,
         "asset": None, "direction": None, "driver": "other", "horizon": None}
    d.update(kw)
    return d


# ---------------------------------------------------------------------------
# JSON validation
# ---------------------------------------------------------------------------
class TestValidation:
    def test_malformed_json_raises(self):
        with pytest.raises(ValueError):
            ab.validate("not json at all", ING_TEXT, paper())

    def test_first_object_kept_when_model_comments_after(self):
        raw = json.dumps({"items": [item(quote="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected", value=-0.1,
                                         consensus=0.2, driver="growth")]}) + "\n\nWait, let me explain {the} rules"
        b = ab.validate(raw, ING_TEXT, paper())
        assert len(b.items) == 1 and b.items[0].surprise == pytest.approx(-0.3)

    def test_truncated_answer_keeps_complete_items(self):
        full = item(quote="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected", value=-0.1, consensus=0.2)
        raw = '{"items": [' + json.dumps(full) + ', {"kind": "fact", "quote": "The ECB left its dep'
        b = ab.validate(raw, ING_TEXT, paper())
        assert [i.value for i in b.items] == [-0.1]

    def test_quote_not_in_text_is_dropped(self):
        b = ab.validate({"items": [item(quote="US inflation jumped to 9.9% in November", value=9.9)]},
                        ING_TEXT, paper())
        assert b.items == [] and b.rejected[0]["why"] == "quote_not_in_text"

    def test_near_miss_quote_replaced_by_real_sentence(self):
        b = ab.validate({"items": [item(kind="event", quote="The ECB left the deposit rate unchanged at 2.00% on Thursday",
                                        who="ECB")]}, ING_TEXT, paper())
        assert len(b.items) == 1
        assert b.items[0].quote in ING_TEXT and not b.items[0].quote_exact

    def test_value_not_written_is_dropped(self):
        b = ab.validate({"items": [item(quote="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected", value=3.6,
                                        consensus=3.5)]}, ING_TEXT, paper())
        assert b.items == [] and b.rejected[0]["why"] == "value_not_in_quote"

    def test_k_scaling_is_read_as_written(self):
        assert ab.written_value("payrolls rose +90k in November", 90000) == 90
        assert ab.written_value("payrolls rose +90k in November", 91000) is None

    def test_preview_number_is_consensus_not_print(self):
        b = ab.validate({"items": [item(quote="NFP jobs are expected to rise a robust +90k after a +165k gain in October",
                                        value=90, previous=165)]}, ING_TEXT, paper())
        it = b.items[0]
        assert it.value is None and it.consensus == 90 and it.previous == 165 and it.surprise is None

    def test_we_view_is_signed_opinion_of_the_source(self):
        b = ab.validate({"items": [item(kind="event", quote="We think EUR/USD will fall towards 1.08 over coming months",
                                        asset="EUR/USD", direction="bearish", horizon="over coming months")]},
                        ING_TEXT, paper())
        it = b.items[0]
        assert it.kind == "opinion" and it.who == "ING"
        assert it.assets == [{"asset": "EUR/USD", "direction": "bearish"}]
        assert it.horizon == "over coming months"
        assert b.stances == [{"asset": "EUR/USD", "stance": "bearish", "holder": "ING", "quote": it.quote}]

    def test_direction_not_written_is_removed(self):
        b = ab.validate({"items": [item(quote="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected", value=-0.1,
                                        consensus=0.2, asset="USD/CHF", direction="bullish")]}, ING_TEXT, paper())
        # USD/CHF is named (Switzerland) but nothing says it rises: no direction kept
        assert all(a["direction"] is None for a in b.items[0].assets)
        assert any(r["why"] == "direction_not_written" for r in b.rejected)

    def test_asset_not_named_in_quote_is_dropped(self):
        b = ab.validate({"items": [item(quote="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected", value=-0.1,
                                        asset="XAU/USD", direction="bullish")]}, ING_TEXT, paper())
        assert b.items[0].assets == []

    def test_opinion_without_holder_is_dropped(self):
        txt = "Analysts say gold could rally further into year-end as real yields fall."
        b = ab.validate({"items": [item(kind="opinion", quote=txt, who="analysts", asset="XAU/USD",
                                        direction="bullish")]}, txt, paper(source="FXStreet Analysis"))
        assert b.items == [] and b.rejected[0]["why"] == "opinion_without_holder"

    def test_horizon_not_in_text_is_removed(self):
        b = ab.validate({"items": [item(kind="event", quote="The ECB left its deposit rate unchanged at 2.00% on Thursday",
                                        who="ECB", horizon="Q3 2027")]}, ING_TEXT, paper())
        assert b.items[0].horizon is None

    def test_surprise_needs_an_expectation_cue(self):
        txt = "GDP q/q +0.5% vs +0.8% prior (revised to +1.0%)"
        b = ab.validate({"items": [item(quote=txt, value=0.5, consensus=0.8)]}, txt, paper(source="ForexLive"))
        assert b.items[0].surprise is None and b.items[0].consensus is None

    def test_schema_error_raises(self):
        with pytest.raises(ValueError):
            ab.validate({"items": "nope"}, ING_TEXT, paper())


class TestAssets:
    @pytest.mark.parametrize("raw,code,flipped", [
        ("EURUSD", "EUR/USD", False), ("CHF/USD", "USD/CHF", True), ("USD", "DXY", False), ("JPY", "USD/JPY", True),
        ("gold", "XAU/USD", False), ("Brent", "BRENT", False), ("S&P 500", "SPX", False), ("Nikkei", "JP225", False),
        ("PLN/USD", None, False)])
    def test_normalize(self, raw, code, flipped):
        assert ab.normalize_asset(raw) == (code, flipped)

    def test_flipped_direction(self):
        txt = "The yen should strengthen sharply as the BoJ hikes."
        b = ab.validate({"items": [item(kind="opinion", quote=txt, who="MUFG", asset="JPY", direction="bullish")]},
                        txt + " MUFG", paper(source="FXStreet Analysis"))
        assert b.items[0].assets == [{"asset": "USD/JPY", "direction": "bearish"}]


# ---------------------------------------------------------------------------
# chunks / gate / provenance
# ---------------------------------------------------------------------------
def test_chunks_cover_text_in_order():
    text = "\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(12))
    parts = ab.chunks(text, size=500, limit=50)
    assert all(len(p) <= 500 for p in parts)
    assert parts[0].startswith("Paragraph 0") and "Paragraph 11" in parts[-1]
    assert len(ab.chunks(text, size=500, limit=3)) == 3


def test_gate():
    p = paper(source="Seeking Alpha", title="Nvidia: A 15x Forward PE Makes This Stock A No Brainer")
    assert ab.gate(p, "Nvidia revenue grew strongly. " * 10) == "single_company"
    p = paper(source="ForexLive", title="Switzerland Q3 GDP -0.1% vs +0.2% q/q expected")
    assert ab.gate(p, "Switzerland Q3 GDP -0.1% vs +0.2% q/q expected. Prior +1.9%; revised to +1.7%") is None
    p = paper(source="NBER", title="Inflation expectations of households")
    assert ab.gate(p, "x" * 500) == "academic"
    p = paper(source="Bloomberg Markets", title="Short")
    assert ab.gate(p, "Short.") == "too_short"


def test_source_tier():
    assert ab.source_tier(paper(source="Fed Press")) == 1
    assert ab.source_tier(paper(source="Eurostat Euro Indicators")) == 1
    assert ab.source_tier(paper(source="ING THINK")) == 2
    assert ab.source_tier(paper(source="Financial Times")) == 2
    assert ab.source_tier(paper(source="Investing.com")) == 3
    assert ab.source_tier(paper(source="Investing.com"), "TOKYO (Reuters) - The yen fell") == 2


def test_paywall_detection_and_bad_pdf():
    teaser = ("Join FT Edit. Subscribe now for complete digital access. Cancel anytime. "
              "Already have an account? Sign in to continue reading.")
    assert fulltext.looks_paywalled(teaser, "https://www.ft.com/content/x")
    assert fulltext.looks_paywalled("Short teaser of a story.", "https://www.bloomberg.com/news/x")
    assert not fulltext.looks_paywalled("The dollar rose on Monday. " * 60, "https://www.investing.com/news/x")
    assert fulltext._BAD_PDF.search("https://cdn.investing.com/about-us/risk_warning.pdf")
    assert not fulltext._BAD_PDF.search("https://www.ecb.europa.eu/pub/pdf/other/ecb.ces202611.en.pdf")


def test_linked_pdfs_only_for_research_sources():
    assert not fulltext._follows_linked_pdfs(paper(source="Investing.com"))
    assert fulltext._follows_linked_pdfs(paper(source="ECB Press"))


# ---------------------------------------------------------------------------
# storage, dedup, importance, point-in-time
# ---------------------------------------------------------------------------
@pytest.fixture
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from backend.models import Base
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _add(db, pid, source, title, text, items, hours_ago, sentiment=0.0):
    from backend.models import Paper
    now = utcnow()
    p = Paper(id=pid, title=title, abstract="", source=source, published_date=now - timedelta(hours=hours_ago),
              published_precision="datetime", created_at=now - timedelta(hours=hours_ago),
              clean_title_hash=pid, sentiment_score=sentiment, sentiment_label="neutral",
              analysis_engine="embedding_prop_v3")
    db.add(p)
    db.flush()
    b = ab.validate({"items": items}, text, p)
    ab.store(db, p, status="ok", brief=b, text_access="full", chars_read=len(text), model="test")
    db.commit()
    return p


CPI_FL = "UK CPI 3.6% y/y vs 3.4% expected. Prior 3.8%."
CPI_INV = "UK inflation came in at 3.6% in October, above the 3.4% expected by economists."
CPI_ONS = "The Consumer Prices Index rose by 3.6% in the 12 months to October 2026, down from 3.8% in September."


def _cpi(db):
    _add(db, "fl", "ForexLive", "UK October CPI 3.6% vs 3.4% expected", CPI_FL,
         [item(quote="UK CPI 3.6% y/y vs 3.4% expected", value=3.6, consensus=3.4, driver="inflation")], 5)
    _add(db, "inv", "Investing.com", "UK inflation tops forecasts", CPI_INV,
         [item(quote=CPI_INV, value=3.6, consensus=3.4, driver="inflation")], 4)
    _add(db, "ons", "ONS Release Calendar", "Consumer price inflation, UK: October 2026", CPI_ONS,
         [item(quote=CPI_ONS, value=3.6, previous=3.8, driver="inflation")], 3)
    # a different number about the same zone: another group
    _add(db, "boe", "Bank of England News", "Bank Rate maintained at 4%", "The MPC voted to maintain Bank Rate at 4%.",
         [item(kind="event", quote="The MPC voted to maintain Bank Rate at 4%", who="Bank of England",
               value=4, driver="rates")], 2)


def test_dedup_groups_same_number(db):
    from backend.models import BriefItem
    _cpi(db)
    ab.regroup(db)
    rows = {r.paper_id: r for r in db.query(BriefItem).all()}
    assert rows["fl"].group_id == rows["inv"].group_id == rows["ons"].group_id
    assert rows["boe"].group_id != rows["fl"].group_id
    assert rows["fl"].is_first == 1 and rows["inv"].is_first == 0 and rows["ons"].is_first == 0


def test_reprise_does_not_raise_importance(db):
    _cpi(db)
    ab.regroup(db)
    g1 = next(g for g in ab.aggregate(db, hours=24)["groups"] if g["n_sources"] == 3)
    # same group with one source only: same importance
    from backend.models import ArticleBrief, BriefItem
    for pid in ("inv", "ons"):
        db.query(BriefItem).filter(BriefItem.paper_id == pid).delete()
        db.query(ArticleBrief).filter(ArticleBrief.paper_id == pid).delete()
    db.commit()
    ab.regroup(db)
    g2 = next(g for g in ab.aggregate(db, hours=24)["groups"] if "3.6" in g["headline"])
    assert g2["n_sources"] == 1
    # the ONS (official) member raised the rank, never the count: recompute with ForexLive + Investing only
    assert g1["importance"] >= g2["importance"]


def test_reprise_count_alone_never_counts(db):
    _add(db, "a", "ForexLive", "UK CPI", CPI_FL,
         [item(quote="UK CPI 3.6% y/y vs 3.4% expected", value=3.6, consensus=3.4, driver="inflation")], 5)
    ab.regroup(db)
    one = ab.aggregate(db, hours=24)["groups"][0]["importance"]
    for k in range(4):
        _add(db, f"r{k}", "Investing.com", "UK inflation tops forecasts", CPI_INV,
             [item(quote=CPI_INV, value=3.6, consensus=3.4, driver="inflation")], 4 - k * 0.5)
    ab.regroup(db)
    g = ab.aggregate(db, hours=24)["groups"][0]
    assert g["n_sources"] == 5 and g["importance"] == one


def test_importance_criteria(db):
    _cpi(db)
    ab.regroup(db)
    gs = ab.aggregate(db, hours=24)["groups"]
    cpi = next(g for g in gs if g["n_sources"] == 3)
    assert cpi["importance"] == 3                     # official source + driver + news (+ surprise)
    assert gs[0]["importance"] >= gs[-1]["importance"]   # sorted by importance first
    txt = "Nigeria's economy grew 4.99% in the third quarter, its fastest pace in five years."
    _add(db, "ng", "Investing Macro & Economy", "Nigeria GDP", txt, [item(quote=txt, value=4.99, driver="growth")], 1)
    ab.regroup(db)
    ng = next(g for g in ab.aggregate(db, hours=24)["groups"] if "Nigeria" in g["headline"])
    assert ng["importance"] == 1                       # outside the traded universe


def test_point_in_time(db):
    _cpi(db)
    ab.regroup(db)
    end = utcnow() - timedelta(hours=4, minutes=30)    # only the ForexLive print (5 h ago) existed
    d = ab.aggregate(db, hours=24, end=end)
    srcs = [s["source"] for g in d["groups"] for s in g["sources"]]
    assert srcs == ["ForexLive"]
    # strict: the sheets were written now, after `end` -> nothing
    assert ab.aggregate(db, hours=24, end=end, strict=True)["groups"] == []
    # group of an earlier item does not depend on later items
    from backend.models import BriefItem
    fl = db.query(BriefItem).filter(BriefItem.paper_id == "fl").one()
    assert fl.group_id == f"g{fl.id}" and fl.is_first == 1


def test_zone_and_asset_filters_and_desk_consensus(db):
    t1 = "We think EUR/USD will fall towards 1.08 over coming months."
    t2 = "Commerzbank expects EUR/USD to rise to 1.15 by mid-2027."
    t3 = "ING still sees EUR/USD falling to 1.08 over coming months."
    _add(db, "i1", "ING THINK", "FX Daily", t1, [item(kind="opinion", quote=t1, asset="EUR/USD",
                                                      direction="bearish", driver="rates")], 3, sentiment=0.4)
    _add(db, "c1", "FXStreet Analysis", "EUR/USD view", t2, [item(kind="opinion", quote=t2, who="Commerzbank",
                                                              asset="EUR/USD", direction="bullish")], 2, sentiment=0.6)
    _add(db, "i2", "FXStreet Macro", "ING on EUR/USD", t3, [item(kind="opinion", quote=t3, who="ING",
                                                            asset="EUR/USD", direction="bearish")], 1, sentiment=-0.2)
    ab.regroup(db)
    d = ab.aggregate(db, hours=24, asset="EURUSD")
    assert d["filters"]["asset"] == "EUR/USD" and d["groups"]
    c = d["desk_consensus"][0]
    assert c["asset"] == "EUR/USD" and c["holders"] == 2 and c["bullish"] == 1 and c["bearish"] == 1
    assert c["tone"]["articles"] == 3 and c["gap_desk_minus_tone"] == pytest.approx(0.0 - c["tone"]["mean"])
    assert ab.aggregate(db, hours=24, zone="JPY")["groups"] == []
    # every item points back to a quote of its article
    for g in d["groups"]:
        for it in g["items"]:
            assert it["quote"] in {t1, t2, t3} or any(it["quote"] in t for t in (t1, t2, t3))


def test_store_is_idempotent(db):
    from backend.models import ArticleBrief, BriefItem
    _cpi(db)
    p = db.get(__import__("backend.models", fromlist=["Paper"]).Paper, "fl")
    b = ab.validate({"items": [item(quote="UK CPI 3.6% y/y vs 3.4% expected", value=3.6, consensus=3.4)]}, CPI_FL, p)
    ab.store(db, p, status="ok", brief=b, text_access="full")
    db.commit()
    assert db.query(ArticleBrief).filter_by(paper_id="fl").count() == 1
    assert db.query(BriefItem).filter_by(paper_id="fl").count() == 1


def test_named_expectation_is_opinion():
    txt = "Rabobank now expects the RBA to begin cutting interest rates in August 2027, prompting a downward revision."
    b = ab.validate({"items": [item(kind="event", quote=txt, who="Rabobank", driver="rates")]}, txt,
                    paper(source="FXStreet Analysis"))
    assert b.items[0].kind == "opinion" and b.items[0].who == "Rabobank"


def test_boilerplate_is_dropped():
    txt = "The FXStreet Insights Team is a group of journalists that handpicks market observations by 3 experts."
    b = ab.validate({"items": [item(kind="event", quote=txt)]}, txt, paper(source="FXStreet Macro"))
    assert b.items == [] and b.rejected[0]["why"] == "boilerplate"


# ---------------------------------------------------------------------------
# failure visibility: a pass that writes no sheet is an error, health says so
# ---------------------------------------------------------------------------
def _stats(**kw):
    d = {"pending": 10, "ok": 0, "empty": 0, "gated": 0, "invalid": 0, "llm_error": 0, "waiting_llm": 0,
         "llm_ok": True, "llm": "lfm3:latest", "llm_enabled": True}
    d.update(kw)
    return d


def test_run_failure():
    assert ab.run_failure(_stats(ok=3, gated=5)) is None
    assert ab.run_failure(_stats(gated=10)) is None                       # nothing worth reading
    assert ab.run_failure(_stats(llm_ok=False, waiting_llm=4), use_llm=False) is None
    off = ab.run_failure(_stats(llm_ok=False, llm_enabled=False, llm="lfm3 off", gated=6, waiting_llm=4))
    assert off and "LLM unavailable" in off and "4 articles" in off
    assert "3 LLM errors" in ab.run_failure(_stats(llm_error=3))
    assert ab.run_failure(_stats(invalid=2)) is not None
    assert ab.run_failure(_stats(invalid=2, empty=1)) is None


def test_run_reports_llm_switched_off(db, monkeypatch):
    from backend.models import Paper
    monkeypatch.delenv("LOCAL_LLM_ENABLE", raising=False)
    monkeypatch.setattr(ab.fulltext, "ensure", lambda p, retry_after_hours=6: (ING_TEXT, "html"))
    monkeypatch.setattr(ab.fulltext, "access_of", lambda p: "full")
    import backend.database as database
    from sqlalchemy.orm import sessionmaker
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind()))
    now = utcnow()
    db.add(Paper(id="fx1", title="FX Daily: Jobs data to keep dollar supported", abstract="", source="ING THINK",
                 published_date=now - timedelta(hours=1), published_precision="datetime",
                 created_at=now - timedelta(hours=1), clean_title_hash="fx1"))
    db.commit()
    st = ab.run(db, days=1, log=lambda m: None)
    assert st["llm_enabled"] is False and st["llm_ok"] is False
    assert st["error"] and "LLM unavailable" in st["error"]


def _write_pass(tmp_path, **kw):
    p = tmp_path / "ab.jsonl"
    p.write_text(json.dumps({"at": "2000-01-01T00:00:00Z"}) + "\n" + json.dumps(kw) + "\n")
    return str(p)


def test_health(db, tmp_path):
    now = utcnow()
    at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    # never ran
    h = ab.health(db, now, stats_path=str(tmp_path / "none.jsonl"))
    assert h["status"] == "error" and "no article-briefs pass" in h["detail"]
    # ran long ago (loop stopped, BRIEFS_DISABLE)
    old = (now - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert ab.health(db, now, stats_path=_write_pass(tmp_path, at=old, error=None))["status"] == "error"
    # recent pass, LLM switched off
    h = ab.health(db, now, stats_path=_write_pass(tmp_path, at=at, llm_enabled=False, llm="off", error="x"))
    assert h["status"] == "disabled"
    # recent pass that failed
    h = ab.health(db, now, stats_path=_write_pass(tmp_path, at=at, llm_enabled=True, error="no sheet written"))
    assert h["status"] == "error" and h["detail"] == "no sheet written"
    # recent good pass, nothing waiting
    assert ab.health(db, now, stats_path=_write_pass(tmp_path, at=at, llm_enabled=True, error=None))["status"] == "ok"
    # recent good pass, but articles wait and no sheet ever written
    from backend.models import Paper
    db.add(Paper(id="w1", title="t", abstract="", source="ING THINK", published_date=now - timedelta(hours=1),
                 published_precision="datetime", created_at=now, clean_title_hash="w1"))
    db.commit()
    h = ab.health(db, now, stats_path=_write_pass(tmp_path, at=at, llm_enabled=True, error=None))
    assert h["status"] == "error" and "1 articles wait" in h["detail"]
    # then a sheet lands
    _add(db, "s1", "ING THINK", "FX Daily", ING_TEXT,
         [item(quote="The ECB left its deposit rate unchanged at 2.00% on Thursday", value=2.0, driver="rates")], 1)
    h = ab.health(db, utcnow(), stats_path=_write_pass(tmp_path, at=at, llm_enabled=True, error=None))
    assert h["status"] == "ok" and h["sheets_24h"] == 1


def test_disabled_by_decision(db, tmp_path, monkeypatch):
    """BRIEFS_DISABLE heartbeat from the loop, or a pass with lfm3 off: health says
    `briefs: disabled (...)`, never ok, and does not count as an error."""
    import importlib
    now = utcnow()
    path = str(tmp_path / "ab.jsonl")
    line = ab.record_skip("BRIEFS_DISABLE=1", llm_enabled=False, path=path, now=now)
    assert ab.disabled_detail(line) == "briefs: disabled (LOCAL_LLM_ENABLE=0, BRIEFS_DISABLE=1)"
    h = ab.health(db, now, stats_path=path)
    assert h["status"] == "disabled" and h["detail"] == "briefs: disabled (LOCAL_LLM_ENABLE=0, BRIEFS_DISABLE=1)"
    # a real pass with lfm3 switched off
    path2 = _write_pass(tmp_path, at=now.strftime("%Y-%m-%dT%H:%M:%SZ"), llm_enabled=False, error="LLM unavailable")
    assert ab.health(db, now, stats_path=path2)["detail"] == "briefs: disabled (LOCAL_LLM_ENABLE=0)"
    # the ingestion loop writes the same line without importing the backend
    monkeypatch.setenv("BRIEFS_DISABLE", "1")
    monkeypatch.delenv("LOCAL_LLM_ENABLE", raising=False)
    ap = importlib.import_module("automate_platform")
    path3 = str(tmp_path / "loop.jsonl")
    monkeypatch.setattr(ap, "BRIEFS_STATS", path3)
    ap.start_briefs()
    lp = ab.last_pass(path3)
    assert lp["skipped"] == "BRIEFS_DISABLE=1" and lp["llm_enabled"] is False
    assert ab.health(db, utcnow(), stats_path=path3)["status"] == "disabled"
