"""Recurring institutional publications: same title, another meeting."""
import os
import sys
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.models import Base, Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402
from scripts import ingest  # noqa: E402

FED, BOC = "Fed Monetary Policy", "Bank of Canada Press"
FOMC = "Federal Reserve issues FOMC statement"


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, autoflush=False)()
    yield s
    s.close()


@pytest.fixture
def add(db):
    seen, sigs = set(), ingest.SigIndex()

    def _add(title, source, url, date, precision="datetime"):
        ok = ingest.add_paper(db, seen, sigs, title=title, source=source, source_url=url,
                              published_date=date, precision=precision)
        db.commit()
        return ok
    return _add


def test_sources_exist():
    assert {ingest.catalog.category_of(s) for s in (FED, BOC)} == {"central_bank"}


def test_each_fomc_statement_is_stored_once(db, add):
    oct_, dec = datetime(2026, 10, 28, 18), datetime(2026, 12, 9, 19)
    assert add(FOMC, FED, "https://x/monetary20261028a.htm", oct_)
    assert add(FOMC, FED, "https://x/monetary20261209a.htm", dec)
    assert not add(FOMC, FED, "https://x/monetary20261209a.htm", dec)          # next pass
    assert not add(FOMC, FED, "https://x/monetary20261028a.htm", oct_)
    assert not add(FOMC, "Fed Press Releases", "https://x/monetary20261209a.htm", dec)   # second feed
    assert db.query(Paper).count() == 2


def test_near_identical_rate_decision(add):
    t = "Bank of Canada raises the policy rate by 25 basis points to {}"
    assert add(t.format("2½%"), BOC, "https://b/2026/10/fad", datetime(2026, 10, 28, 13))
    assert add(t.format("2¾%"), BOC, "https://b/2026/12/fad", datetime(2026, 12, 9, 14))


def test_same_week_or_undated_stays_a_duplicate(add):
    assert add(FOMC, FED, "https://x/a", datetime(2026, 12, 9, 19))
    assert not add(FOMC, FED, "https://x/b", datetime(2026, 12, 11, 19))
    assert not add(FOMC, FED, "https://x/c", None, None)


def test_papers_and_press_keep_the_strict_rule(add):
    t = "Exchange rate disconnect revisited across monetary regimes"
    assert add(t, "SSRN", "https://s/1", datetime(2026, 1, 5))
    assert not add(t, "SSRN", "https://s/2", datetime(2026, 6, 5))
    assert not add(t, FED, "https://x/wp", datetime(2026, 6, 5))      # reprint of a known paper


def test_empty_date_field_uses_the_page_name():
    e = {"published": "Sat, 30 Dec 1899 10:00:00 -0500", "link": "https://f/testimony/barr20241120a.htm"}
    assert ingest._parse_date(e) == (datetime(2024, 11, 20), "date")
    assert ingest._parse_date({**e, "link": "https://f/x.htm"}) == (None, "seen")


def test_calendar_lines_are_not_publications():
    fut = {"published_parsed": (utcnow() + timedelta(days=40)).timetuple()}
    assert ingest.is_announced(BOC, fut)
    assert not ingest.is_announced("SSRN", fut)          # journal issue dated ahead
    assert not ingest.is_announced(BOC, {"published_parsed": utcnow().timetuple()})


def test_bank_of_canada_clock_is_ottawa_time():
    e = {"updated": "2026-12-09T09:47:11+00:00", "link": "https://www.bankofcanada.ca/2026/12/fad/"}
    assert ingest._parse_date(e) == (datetime(2026, 12, 9, 14, 47, 11), "datetime")


def test_migration_moves_stored_rows_once(tmp_path, monkeypatch):
    from backend import database
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    Base.metadata.create_all(eng)
    monkeypatch.setattr(database, "engine", eng)
    s = sessionmaker(bind=eng)()
    s.add(Paper(id="boc", title="a", source=BOC, clean_title_hash="a", published_precision="datetime",
                source_url="https://www.bankofcanada.ca/x/", published_date=datetime(2026, 12, 9, 9, 47)))
    s.add(Paper(id="fed", title="b", source=FED, clean_title_hash="b", published_precision="datetime",
                source_url="https://f/testimony/barr20241120a.htm", published_date=datetime(1899, 12, 30, 15)))
    s.commit()
    for _ in range(2):
        database.run_migrations()
    s.expire_all()
    assert s.get(Paper, "boc").published_date == datetime(2026, 12, 9, 14, 47)
    assert s.get(Paper, "fed").published_date == datetime(2024, 11, 20)
    assert s.get(Paper, "fed").published_precision == "date"
