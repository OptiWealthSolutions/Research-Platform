"""Google News search feeds: the catalog URL, the item cleanup at ingest, and the reader that never follows their links."""
import os
import sys
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backend import sources  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402


def test_gnews_url_carries_window_and_english_edition():
    u = urlparse(sources.gnews('site:reuters.com (intitle:"New Zealand" OR intitle:RBNZ)', 1))
    assert u.netloc == "news.google.com" and u.path == "/rss/search"
    q = parse_qs(u.query)
    assert q["q"] == ['site:reuters.com (intitle:"New Zealand" OR intitle:RBNZ) when:1d']
    assert q["hl"] == ["en-US"] and q["ceid"] == ["US:en"]


def test_new_sources_cover_thin_zones():
    by_zone = {}
    for s in sources.CATALOG:
        if s["kind"] == "rss":
            by_zone.setdefault(s["zone"], set()).add(s["name"])
    assert {"Reuters New Zealand", "NZ Herald Business", "interest.co.nz"} <= by_zone["NZD"]
    assert {"Reuters Switzerland", "Swissinfo", "The Local Switzerland"} <= by_zone["CHF"]
    assert {"The Local Sweden", "Reuters Sweden"} <= by_zone["SEK"]
    assert "News in English Norway" in by_zone["NOK"]


def test_gnews_entry_strips_publisher_and_description():
    import ingest
    e = {"title": "RBNZ Wary Sustained Low Currency May Fan Inflation - Bloomberg.com",
         "source": {"title": "Bloomberg.com"}, "summary": '<a href="x">RBNZ Wary</a>&nbsp;<font>Bloomberg.com</font>'}
    assert ingest.gnews_entry(e, "Bloomberg Small Currencies") == (
        "RBNZ Wary Sustained Low Currency May Fan Inflation", "", "Bloomberg.com")
    e = {"title": "Swiss parliament postpones UBS capital rules debate - Reuters", "source": {"title": "Reuters"}}
    assert ingest.gnews_entry(e, "Reuters Switzerland")[0] == "Swiss parliament postpones UBS capital rules debate"
    # a dash inside the title stays
    e = {"title": "Yen - the weak link", "source": {}}
    assert ingest.gnews_entry(e, "Reuters Japan") == ("Yen - the weak link", "", "Reuters Japan")
    assert ingest._is_gnews("https://news.google.com/rss/articles/CBMi?oc=5")
    assert not ingest._is_gnews("https://www.reuters.com/world/") and not ingest._is_gnews(None)


def test_old_items_skipped_for_news_only():
    import ingest
    now = utcnow()
    assert ingest.too_old_for_news("Bloomberg Small Currencies", now - timedelta(days=400))
    assert not ingest.too_old_for_news("Bloomberg Small Currencies", now - timedelta(days=3))
    assert not ingest.too_old_for_news("Bloomberg Small Currencies", None)
    assert not ingest.too_old_for_news("NBER", now - timedelta(days=400))  # research keeps its back catalogue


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


def test_reader_never_fetches_google_news_links(db):
    from backend import reader
    from backend.models import Paper
    now = utcnow()
    for pid, url in (("g", "https://news.google.com/rss/articles/CBMi?oc=5"), ("r", "https://example.org/a")):
        db.add(Paper(id=pid, title=f"Title {pid} about rates", abstract="", source="Reuters China",
                     published_date=now - timedelta(hours=1), created_at=now - timedelta(hours=1),
                     clean_title_hash=pid, source_url=url))
    db.commit()
    asked = []

    def fetch(p, timeout):
        asked.append(p.id)
        return "", "abstract", "abstract"

    out = reader.read_pending(db, fetch=fetch, log=lambda *a: None)
    assert asked == ["r"] and out["stats"]["no_fetch"] == 1
    g = db.get(Paper, "g")
    assert g.text_access == "abstract" and g.text_fetched_at is not None
