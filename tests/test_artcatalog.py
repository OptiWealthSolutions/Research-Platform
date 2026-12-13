"""Tests of backend/artcatalog.py (/mcp/articles_catalog): CSV format, score
order, point-in-time window, duplicate groups (no chains), text access,
vector cache, embedder down, and the route itself.

Run:  /opt/anaconda3/bin/python3 -m pytest tests -q
In-memory SQLite and a fake bag-of-words embedder: no Ollama, no network.
"""
import csv
import io
import os
import re
import sys
import zlib
from datetime import datetime, timedelta

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import artcatalog as C  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

DIM = 256
BODY = "Consumer prices rose 3.1% in November as core inflation accelerated. " * 30


def fake_embed(texts):
    """Bag of words hashed into 256 dims, L2-normalised: texts sharing words
    are close, like a real embedder on headlines."""
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"[a-z]{3,}", t.lower()):
            out[i, zlib.crc32(w.encode()) % DIM] += 1.0
        n = np.linalg.norm(out[i])
        if n:
            out[i] /= n
    return out


class CountingEmbed:
    def __init__(self):
        self.calls = 0
        self.texts = 0

    def __call__(self, texts):
        self.calls += 1
        self.texts += len(texts)
        return fake_embed(texts)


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


def add(db, pid, title, *, source="Investing.com", hours_ago=2.0, abstract="", precision="datetime",
        full_text=None, text_source=None, text_access=None, url="https://example.org/a", created_ago=None):
    from backend.models import Paper
    now = utcnow()
    p = Paper(id=pid, title=title, abstract=abstract, source=source,
              published_date=now - timedelta(hours=hours_ago), published_precision=precision,
              created_at=now - timedelta(hours=created_ago if created_ago is not None else hours_ago),
              clean_title_hash=pid, source_url=url, full_text=full_text, text_source=text_source,
              text_access=text_access)
    db.add(p)
    db.commit()
    return p


def build(db, **kw):
    kw.setdefault("embed", fake_embed)
    kw.setdefault("model", "fake@256")
    return C.build(db, **kw)


def _uuid(n):
    return f"{n:08x}-0000-0000-0000-000000000000"


# ---------------------------------------------------------------------------
# format and order
# ---------------------------------------------------------------------------
class TestCatalogue:
    def test_csv_one_line_per_article_short_columns(self, db):
        add(db, _uuid(1), "Euro zone inflation slowed to 2.1% in November, HICP flash estimate")
        add(db, _uuid(2), "Company quarterly earnings beat estimates, shares jumped")
        add(db, _uuid(3), "Gold prices hit a record as safe-haven demand rose")
        doc = build(db, hours=24)
        rows = list(csv.reader(io.StringIO(C.to_csv(doc))))
        assert rows[0] == C.CSV_COLUMNS
        assert len(rows) == 1 + 3
        refs = [r[1] for r in rows[1:]]
        assert set(refs) == {"RP-00000001", "RP-00000002", "RP-00000003"}
        assert all(len(c) <= 6 for c in C.CSV_COLUMNS)

    def test_macro_ranks_above_company_news(self, db):
        add(db, _uuid(1), "Consumer price inflation rose more than expected in November; core CPI accelerated")
        add(db, _uuid(2), "Analyst upgrades the stock to buy with a new price target; dividend announced")
        doc = build(db, hours=24)
        assert [a["ref"] for a in doc["articles"]] == ["RP-00000001", "RP-00000002"]
        top, low = doc["articles"]
        assert top["score"] > low["score"]
        assert top["themes"][0]["theme"] == "inflation"
        assert low["themes"][0]["theme"] == "company"
        assert len(top["themes"]) == 3

    def test_same_score_newest_first(self, db):
        add(db, _uuid(1), "Swiss franc", hours_ago=5, source="Unknown feed A")
        add(db, _uuid(2), "Kiwi", hours_ago=1, source="Unknown feed B")
        doc = build(db, hours=24, embed=lambda ts: np.ones((len(ts), DIM), np.float32) / np.sqrt(DIM))
        assert [a["ref"] for a in doc["articles"]] == ["RP-00000002", "RP-00000001"]

    def test_filters_and_collapse(self, db):
        add(db, _uuid(1), "Bank of Japan raises rates, yen jumps", hours_ago=3)
        add(db, _uuid(2), "Bank of Japan raises rates, yen jumps", hours_ago=2, source="ForexLive")
        add(db, _uuid(3), "Gold prices hit a record as safe-haven demand rose", hours_ago=1)
        doc = build(db, hours=24, zone="JPY")
        assert {a["ref"] for a in doc["articles"]} == {"RP-00000001", "RP-00000002"}
        col = build(db, hours=24, collapse=True)
        lead = next(a for a in col["articles"] if a["grp"] == "RP-00000001")
        assert sorted([lead["ref"]] + lead["also"]) == ["RP-00000001", "RP-00000002"]
        assert len(col["articles"]) == 2
        doc = build(db, hours=24, limit=1)
        assert doc["count"] == 1 and doc["coverage"]["listed"] == 2 + 1


# ---------------------------------------------------------------------------
# point-in-time window
# ---------------------------------------------------------------------------
class TestWindow:
    def test_window_on_available_at(self, db):
        add(db, _uuid(1), "Inflation data", hours_ago=2)
        add(db, _uuid(2), "Older inflation data", hours_ago=30)
        doc = build(db, hours=24)
        assert [a["ref"] for a in doc["articles"]] == ["RP-00000001"]

    def test_end_moves_the_window_back(self, db):
        add(db, _uuid(1), "Inflation data", hours_ago=2)
        add(db, _uuid(2), "Older inflation data", hours_ago=30)
        doc = build(db, hours=24, end=utcnow() - timedelta(hours=12))
        assert [a["ref"] for a in doc["articles"]] == ["RP-00000002"]

    def test_date_only_row_available_at_end_of_day(self, db):
        now = utcnow()
        today = datetime(now.year, now.month, now.day)
        from backend.models import Paper
        db.add(Paper(id=_uuid(1), title="GDP data", source="Investing.com", published_date=today,
                     published_precision="date", created_at=today + timedelta(days=2), clean_title_hash="x"))
        db.commit()
        # before the end of the publication day, the row is not yet available
        assert build(db, hours=24, end=today + timedelta(hours=12))["count"] == 0
        assert build(db, hours=24, end=today + timedelta(days=1, hours=1))["count"] == 1

    def test_suspect_dates_never_listed(self, db):
        add(db, _uuid(1), "Future dated item", precision="suspect")
        assert build(db, hours=24)["count"] == 0


# ---------------------------------------------------------------------------
# duplicates
# ---------------------------------------------------------------------------
def _row(pid, title, hours_ago):
    return {"id": pid, "ref": "RP-" + pid, "title": title, "_av": utcnow() - timedelta(hours=hours_ago)}


def _unit(*xs):
    v = np.zeros(DIM, np.float32)
    for i, x in enumerate(xs):
        v[i] = x
    return v / np.linalg.norm(v)


class TestDuplicates:
    def test_same_title_grouped_first_report_leads(self):
        rows = [_row("b", "Canada GDP grows 2.2%", 1), _row("a", "Canada GDP grows 2.2%", 2)]
        C.group_duplicates(rows, {}, {})
        assert rows[0]["grp"] == rows[1]["grp"] == "RP-a"
        assert rows[0]["dup_n"] == 2

    def test_close_vectors_grouped_far_not(self):
        rows = [_row("a", "x", 3), _row("b", "y", 2), _row("c", "z", 1)]
        vecs = {"a": _unit(1, 0.1), "b": _unit(1, 0.2), "c": _unit(0, 1)}
        C.group_duplicates(rows, vecs, {})
        g = {r["id"]: r["grp"] for r in rows}
        assert g["a"] == g["b"] == "RP-a" and g["c"] == "RP-c"

    def test_no_chain_through_a_middle_article(self):
        # a~b and b~c above the threshold, a~c below: c must not join a's group
        a, b, c = _unit(1, 0), _unit(np.cos(0.5), np.sin(0.5)), _unit(np.cos(1.0), np.sin(1.0))
        assert a @ b >= C.DUP_COS and b @ c >= C.DUP_COS and a @ c < C.DUP_COS
        rows = [_row("a", "x", 3), _row("b", "y", 2), _row("c", "z", 1)]
        C.group_duplicates(rows, {"a": a, "b": b, "c": c}, {})
        g = {r["id"]: r["grp"] for r in rows}
        assert g["b"] == "RP-a" and g["c"] == "RP-c"

    def test_shared_number_lowers_the_threshold(self):
        a, b = _unit(1, 0), _unit(0.7, 0.714)        # cosine ~0.70
        rows = [_row("a", "Canada Q3 annualized GDP 2.2% vs 1.5% expected", 2),
                _row("b", "Canada's third quarter GDP grows 2.2% led by government spending", 1)]
        C.group_duplicates(rows, {"a": a, "b": b}, {})
        assert rows[1]["grp"] == "RP-a"
        rows = [_row("a", "Canada Q3 annualized GDP", 2), _row("b", "Canada's third quarter GDP grows", 1)]
        C.group_duplicates(rows, {"a": a, "b": b}, {})
        assert rows[1]["grp"] == "RP-b"

    def test_shared_sheet_group_lowers_the_threshold(self):
        a, b = _unit(1, 0), _unit(0.8, 0.6)           # cosine 0.80
        rows = [_row("a", "x", 2), _row("b", "y", 1)]
        C.group_duplicates(rows, {"a": a, "b": b}, {"a": {"g7"}, "b": {"g7"}})
        assert rows[1]["grp"] == "RP-a"

    def test_outside_dup_hours_not_grouped(self):
        rows = [_row("a", "x", C.DUP_HOURS + 5), _row("b", "y", 1)]
        C.group_duplicates(rows, {"a": _unit(1), "b": _unit(1)}, {})
        assert rows[1]["grp"] == "RP-b"

    def test_title_numbers(self):
        assert C.title_numbers("Germany October import prices +1.8% vs +1.1% m/m expected") == {"1.8", "1.1"}
        assert C.title_numbers("Fed: 3 hikes in 2027") == set()
        assert "0.5" in C.title_numbers("Retail sales +0.5% vs +1.5% expected")


# ---------------------------------------------------------------------------
# columns
# ---------------------------------------------------------------------------
class TestColumns:
    def test_access(self, db):
        add(db, _uuid(1), "a", full_text="x" * 5000, text_source="html", text_access="full")
        add(db, _uuid(2), "b", abstract="Teaser only", text_access="paywall")
        add(db, _uuid(3), "c", abstract="Feed summary", text_access="abstract", text_source="abstract")
        add(db, _uuid(4), "d", abstract="Not fetched yet")
        add(db, _uuid(5), "e", abstract="Not fetched, paywall site", url="https://www.ft.com/content/x")
        acc = {a["ref"][-1]: (a["access"], a["chars"]) for a in build(db, hours=24)["articles"]}
        assert acc["1"] == ("full", 5000)
        assert acc["2"] == ("gated", len("Teaser only"))
        assert acc["3"][0] == "abstract" and acc["4"][0] == "unread" and acc["5"][0] == "gated"

    def test_assets_and_zones(self, db):
        add(db, _uuid(1), "EUR/USD falls as the Fed signals hikes; gold and oil prices slip, Nikkei up")
        a = build(db, hours=24)["articles"][0]
        assert {"EUR/USD", "XAU/USD", "WTI", "JP225"} <= set(a["assets"])
        assert "USD" in a["zones"] and "EUR" in a["zones"]

    def test_bare_ambiguous_words_are_not_assets(self):
        assert C.assets_in("Dow Chemical cuts jobs; Cac Corp hires") == []

    def test_types(self, db):
        add(db, _uuid(1), "Monetary policy statement", source="Federal Reserve Press")
        add(db, _uuid(2), "FX Daily: dollar", source="ING THINK")
        add(db, _uuid(3), "AUD/USD Price Forecast: pair under pressure", source="FXStreet Macro")
        add(db, _uuid(4), 'ENV_WASELV - "Dataset: updated structure and data"', source="Eurostat Euro Indicators")
        add(db, _uuid(5), "Acme Corp Inc. notice of delisting", source="Investing.com")
        add(db, _uuid(6), "Federal Reserve: Policy divisions cloud December decision - Rabobank", source="FXStreet Macro")
        arts = {a["ref"][-1]: a for a in build(db, hours=24)["articles"]}
        from backend import sources
        if sources.category_of("Federal Reserve Press") == "central_bank":
            assert arts["1"]["type"] == "cb"
        if sources.category_of("ING THINK") == "commercial_bank":
            assert arts["2"]["type"] == "opinion"
        assert arts["3"]["type"] == "opinion"
        assert arts["4"]["type"] == "other" and arts["4"]["score"] == 0
        assert arts["5"]["type"] == "company"
        assert arts["6"]["type"] == "opinion"         # desk byline after the dash


# ---------------------------------------------------------------------------
# vector cache and embedder down
# ---------------------------------------------------------------------------
class TestVectors:
    def test_cache_reused_and_refreshed_when_text_changes(self, db):
        add(db, _uuid(1), "Inflation rose")
        add(db, _uuid(2), "GDP grew")
        emb = CountingEmbed()
        C.ensure_vectors(db, db.query(__import__("backend.models", fromlist=["Paper"]).Paper).all(),
                         embed=emb, model="fake@256")
        assert emb.texts == 2
        from backend.models import Paper
        C.ensure_vectors(db, db.query(Paper).all(), embed=emb, model="fake@256")
        assert emb.texts == 2                         # nothing re-embedded
        p = db.get(Paper, _uuid(1))
        p.abstract = "New abstract"
        db.commit()
        C.ensure_vectors(db, db.query(Paper).all(), embed=emb, model="fake@256")
        assert emb.texts == 3                         # only the changed one
        C.ensure_vectors(db, db.query(Paper).all(), embed=emb, model="other@256")
        assert emb.texts == 5                         # another model: all again

    def test_embedder_down_rows_listed_unscored(self, db):
        add(db, _uuid(1), "Inflation rose", hours_ago=3)
        add(db, _uuid(2), "GDP grew", hours_ago=1)

        def down(texts):
            raise ConnectionError("ollama down")
        C._PROTO_CACHE.clear()
        doc = build(db, hours=24, embed=down, model="down@256")
        assert doc["count"] == 2 and all(a["score"] is None for a in doc["articles"])
        assert doc["coverage"]["embed_error"].startswith("ConnectionError")
        assert [a["ref"] for a in doc["articles"]] == ["RP-00000002", "RP-00000001"]

    def test_embedder_dies_after_prototypes_is_reported(self, db):
        add(db, _uuid(1), "Inflation rose", hours_ago=3)
        C._PROTO_CACHE[("late@256", C.PROTO_VERSION)] = {"names": [], "vecs": None}

        def down(texts):
            raise ConnectionError("ollama down")
        doc = build(db, hours=24, embed=down, model="late@256")
        assert doc["coverage"]["embedded"] == 0
        assert "Ollama" in doc["coverage"]["embed_error"]


# ---------------------------------------------------------------------------
# route
# ---------------------------------------------------------------------------
class TestRoute:
    @pytest.fixture
    def client(self, db, monkeypatch):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import mcp
        from backend.database import get_db
        monkeypatch.setattr(C, "get_embedder", lambda: ("fake@256", fake_embed))
        app = FastAPI()
        app.include_router(mcp.router)
        app.dependency_overrides[get_db] = lambda: db
        add(db, _uuid(1), "Consumer price inflation rose more than expected; core CPI accelerated",
            abstract="Consumer prices and core inflation accelerated in November, above expectations.",
            full_text=BODY, text_source="html", text_access="full")
        add(db, _uuid(2), "Company quarterly earnings beat estimates, shares jumped")
        return TestClient(app)

    def test_json_and_csv(self, client):
        r = client.get("/mcp/articles_catalog", params={"hours": 24})
        assert r.status_code == 200
        d = r.json()
        assert d["count"] == 2 and d["articles"][0]["ref"] == "RP-00000001" and "score" in d["method"]
        r = client.get("/mcp/articles_catalog", params={"format": "csv"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        lines = r.text.strip().split("\n")
        assert lines[0].startswith("rank,ref,sel,score,type") and len(lines) == 3
        assert r.headers["x-articles"] == "2"

    def test_bad_params(self, client):
        assert client.get("/mcp/articles_catalog", params={"types": "nope"}).status_code == 422
        assert client.get("/mcp/articles_catalog", params={"zone": "XXX"}).status_code == 422
        assert client.get("/mcp/articles_catalog", params={"format": "xml"}).status_code == 422

    def test_capability_listed(self):
        from backend import mcp
        assert "articles_catalog" in mcp.CAPABILITIES
        assert mcp.CAPABILITIES["articles_catalog"].path == "/mcp/articles_catalog"

    def test_picked_ref_reads_with_paper_fulltext(self, client):
        ref = client.get("/mcp/articles_catalog").json()["articles"][0]["ref"]
        r = client.get("/mcp/paper_fulltext", params={"paper_id": ref, "max_chars": 500})
        assert r.status_code == 200
        d = r.json()
        assert d["ref"] == ref and d["text_source"] == "html" and d["chars"] == len(BODY)
