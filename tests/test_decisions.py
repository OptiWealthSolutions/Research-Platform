"""Rattrapage des décisions, pages de cotation, coupure par date de disponibilité, vecteurs concurrents."""
import os
import sys
from datetime import datetime
from types import SimpleNamespace as NS

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend import artcatalog, decisions, mcp  # noqa: E402
from backend.models import Base, Paper, PaperEmbedding  # noqa: E402
from scripts import ingest  # noqa: E402

RBA = """<!-- Media Release - 3 November 2026, 14:30 - Statement --> <article id="mr-26-30"> <a href="/media-releases/2026/mr-26-30.html" itemprop="url">
<span itemprop="headline">Statement by the Monetary Policy Board: Monetary Policy Decision</span></a></article>
<!-- Media Release - 14 October 2026, 14:00 - Officer --> <article><a href="/media-releases/2026/mr-26-29.html"><span itemprop="headline">Appointment of Chief Risk Officer</span></a></article>"""
ECB = '<dt isoDate="2026-10-29"><div class="date">29 October 2026</div></dt><dd><div class="title"><a href="/press/pr/date/2026/html/ecb.mp261029~9a.en.html" >Monetary policy&nbsp;decisions</a></div>'
NOW = datetime(2026, 12, 23, 12)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, autoflush=False)()
    yield s
    s.close()


def paper(i, **k):
    return Paper(id=i, title=k.pop("title", i), clean_title_hash=i, **k)


def test_parsers():
    r, = decisions.parse_rba(RBA)
    assert r["at"] == datetime(2026, 11, 3, 3, 30) and r["precision"] == "datetime" and r["url"].endswith("mr-26-30.html")
    # une entrée sans lien anglais ne donne pas sa date à la suivante
    e, = decisions.parse_ecb('<dt isoDate="2026-12-17"></dt><dd><a href="/x/ecb.mp261217~1.de.html">Beschlüsse</a></dd>' + ECB)
    assert e["at"] == datetime(2026, 10, 29)
    assert e["title"] == "Monetary policy decisions" and e["precision"] == "date"
    t, = decisions.fed_transcripts(["https://x/newsevents/pressreleases/monetary20261209a.htm", "https://x/monetary20261209b.htm"])
    assert t["url"].endswith("FOMCpresconf20261209.pdf") and "December 9, 2026" in t["title"]


def test_collect_keeps_only_what_is_missing(db):
    db.add_all([paper("e", source="ECB Press", published_date=datetime(2026, 10, 29, 13, 15), source_url="https://www.ecb.europa.eu//press/pr/date/2026/html/ecb.mp261029~9a.en.html"),
                paper("f", source="Fed Press", published_date=datetime(2026, 12, 9, 19), source_url="https://f/monetary20261209a.htm")])
    db.commit()

    def get(u):
        if "monetary-policy-statement" in u:
            raise OSError("panne")
        body = RBA if "rba" in u else ECB
        return NS(status_code=200, text=body, content=b"%PDF-1.7", raise_for_status=lambda: None)
    got, errors = decisions.collect(db, get, NOW)
    assert sorted(i["source"] for i in got) == ["Fed Press", "RBA Media Releases"] and len(errors) == 1


def test_quote_pages_are_not_articles():
    bad = ("Ajisen (China) Holdings Ltd (0538.F) | Stock Price & Latest News", "US Dollar/Bahraini Dinar FX Spot Rate (BHD=X) | Stock Price & Latest News")
    ok = ("Casey's General Stores stock price target raised to $820 by Stifel", "Swiss franc hits record as stock prices slide",
          "Reuters: China stock price rout deepens")
    assert all(ingest.is_quote_page(t) for t in bad) and not any(ingest.is_quote_page(t) for t in ok)


def test_cut_uses_the_available_date(db):
    d = datetime(2026, 11, 3)
    late = datetime(2026, 12, 1)
    db.add_all([paper("jour", source="s", published_date=d, published_precision="date", created_at=late),
                paper("heure", source="s", published_date=datetime(2026, 11, 3, 9), published_precision="datetime", created_at=late),
                paper("vu", source="s", published_date=d, published_precision="seen", created_at=late)])
    db.commit()
    ids = lambda end: {p.id for p in mcp.query_papers(db, end=end)[0]}
    assert ids(datetime(2026, 11, 3, 12)) == {"heure"}                       # la date seule n'est sûre qu'en fin de journée
    assert ids(datetime(2026, 11, 3, 23, 59, 59)) == {"heure", "jour"} and ids(datetime(2026, 12, 2)) == {"heure", "jour", "vu"}


def test_vectors_written_by_another_pass_are_replaced(db):
    p = paper("a", title="Fed holds", abstract="x")
    db.add(p)
    db.commit()

    def embed(texts):  # un autre passage écrit la même ligne pendant le calcul
        db.execute(PaperEmbedding.__table__.insert().values(paper_id="a", model="m", dim=1, text_hash="z", vec=b"\0\0\0\0"))
        return [np.ones(2, dtype=np.float32) for _ in texts]
    out = artcatalog.ensure_vectors(db, [p], embed=embed, model="m")
    assert list(out) == ["a"] and db.query(PaperEmbedding).one().dim == 2
