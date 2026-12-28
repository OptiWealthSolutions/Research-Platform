"""Regression tests for Research Platform RAM optimizations."""
import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from sqlalchemy import create_engine, inspect  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from backend import artcatalog as C  # noqa: E402
from backend import articlebriefs as AB  # noqa: E402
from backend import respcache as R  # noqa: E402
from backend.database import Base  # noqa: E402
from backend.models import Paper  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402


def test_text_caches_keyed_by_digest_not_raw_text():
    AB._ZONES_CACHE.clear()
    C._ASSETS_CACHE.clear()

    big = "Federal Reserve and ECB discuss EUR/USD outlook. " + ("padding " * 2000)
    z = AB.zones_in_text(big)
    a = C.assets_in(big)
    assert "USD" in z and "EUR" in z
    assert "EUR/USD" in a

    assert len(AB._ZONES_CACHE) == 1
    assert len(C._ASSETS_CACHE) == 1
    for k in AB._ZONES_CACHE:
        assert isinstance(k, bytes) and len(k) == 16
    for k in C._ASSETS_CACHE:
        assert isinstance(k, bytes) and len(k) == 16


def test_respcache_compresses_in_ram(tmp_path, monkeypatch):
    p = tmp_path / "c.db"
    p.write_text("x")
    monkeypatch.setattr(R, "DB_PATH", str(p))
    R._kept.clear()

    payload = {"items": [{"title": "Central bank statement on inflation", "n": i} for i in range(400)]}
    resp = R.reply("big", lambda: payload)
    raw = resp.body
    stored = R._kept["big"][2]
    assert len(stored) < len(raw) // 3
    assert json.loads(R.reply("big", lambda: {"should": "not_run"}).body) == payload


def test_window_papers_defers_full_text_while_preserving_access_and_embed():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    now = utcnow()
    body = "ECB policy decision on euro area inflation. " + ("x" * 15000)

    with Session() as db:
        db.add(Paper(
            id="p1",
            title="ECB decision",
            abstract="Short.",
            source="ECB",
            published_date=now - timedelta(hours=2),
            published_precision="datetime",
            created_at=now - timedelta(hours=1),
            clean_title_hash="h1",
            full_text=body,
            text_source="html",
            text_access="full",
        ))
        db.commit()

    with Session() as db:
        papers, _ = C.window_papers(db, hours=24, end=now + timedelta(minutes=1))
        assert len(papers) == 1
        p = papers[0][0]
        assert "full_text" in inspect(p).unloaded
        assert C.access_of(p) == ("full", len(body))
        emb = C.embed_text(p)
        assert "ECB policy decision" in emb
        # Still deferred after access_of + embed_text!
        assert "full_text" in inspect(p).unloaded


def test_artcatalog_get_embedder_does_not_load_hybrid_indexes():
    from backend import embedding_engine

    embedding_engine._SERVICE = None
    embedding_engine._EMBEDDER = None
    model_name, fn = C.get_embedder()
    assert "@256" in model_name
    assert callable(fn)
    # Neither HybridIndex nor the heavy EmbeddingPropService was instantiated.
    assert embedding_engine._SERVICE is None

