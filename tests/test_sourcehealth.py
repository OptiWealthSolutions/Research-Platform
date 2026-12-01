"""Tests of source health (backend/sourcehealth.py), the sitemap scraper
(backend/scrapers.py) and the conditional-GET rule of scripts/ingest.py.

Run:  /opt/anaconda3/bin/python3 -m pytest tests -q
No network: HTTP calls are replaced by fakes.
"""
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import scrapers, sourcehealth, sources  # noqa: E402
from backend.timeutil import utcnow  # noqa: E402

NOW = datetime(2026, 11, 30, 12, 0)


def src(**kw):
    d = {"name": "X", "kind": "rss", "category": "central_bank", "zone": "USD", "feed": "https://x/feed",
         "max_age": None, "scrape": None}
    d.update(kw)
    return d


class TestStatus:
    def test_default_cadence(self):
        assert sourcehealth.status_of(src(), NOW - timedelta(days=3), NOW) == ("healthy", 3)
        assert sourcehealth.status_of(src(), NOW - timedelta(days=12), NOW) == ("warning", 12)
        assert sourcehealth.status_of(src(), NOW - timedelta(days=31), NOW) == ("error", 31)
        assert sourcehealth.status_of(src(), None, NOW) == ("error", None)

    def test_quarterly_source_not_an_error_after_a_month(self):
        s = src(max_age=100)
        assert sourcehealth.status_of(s, NOW - timedelta(days=60), NOW)[0] == "healthy"
        assert sourcehealth.status_of(s, NOW - timedelta(days=90), NOW)[0] == "warning"
        assert sourcehealth.status_of(s, NOW - timedelta(days=101), NOW)[0] == "error"

    def test_monthly_release_healthy_between_two_prints(self):
        s = src(max_age=45)                          # CPI: one release a month
        assert sourcehealth.status_of(s, NOW - timedelta(days=30), NOW)[0] == "healthy"
        assert sourcehealth.status_of(s, NOW - timedelta(days=40), NOW)[0] == "warning"
        assert sourcehealth.status_of(s, NOW - timedelta(days=46), NOW)[0] == "error"

    def test_portal_and_retired_never_errors(self):
        assert sourcehealth.status_of(src(kind="portal"), None, NOW)[0] == "portal"
        assert sourcehealth.status_of(src(kind="retired"), None, NOW)[0] == "retired"


class TestFix:
    def test_fix_only_for_problems(self):
        assert sourcehealth.fix_hint(src(), "healthy", None) is None
        assert sourcehealth.fix_hint(src(), "portal", None) is None

    def test_rss_fix_names_module_config_and_command(self):
        f = sourcehealth.fix_hint(src(name="Fed Press"), "error", "HTTP 403")
        assert "scripts/ingest.py" in f and "backend/sources.py" in f and '--only "Fed Press"' in f
        assert "netguard" in f                       # 403: anti-bot hint

    def test_scraper_fix(self):
        f = sourcehealth.fix_hint(src(kind="article_scrape", scrape={"sitemap": "https://x/sitemap.xml"}),
                                  "error", "page accessible mais aucun article extrait")
        assert "backend/scrapers.py" in f and "sitemap" in f

    def test_every_catalog_entry_well_formed(self):
        kinds = {"rss", "scrape", "article_scrape", "portal", "retired"}
        for s in sources.CATALOG:
            assert s["kind"] in kinds, s["name"]
            if s["kind"] == "rss":
                assert s["feed"], s["name"]
            if s["kind"] == "retired":
                assert s.get("note"), f"{s['name']}: say why it was retired"

    def test_retired_and_portal_not_ingested(self):
        rss = sources.rss_sources()
        for s in sources.CATALOG:
            if s["kind"] in ("retired", "portal"):
                assert s["name"] not in rss
        assert "Investing Govt Bonds" not in rss and "BoE Bank Underground" in rss


SITEMAP = """<?xml version="1.0"?><urlset>
<url><loc>https://bank.example/insights/global-research/fx/dollar-outlook</loc><lastmod>2026-11-24</lastmod></url>
<url><loc>https://bank.example/insights/global-research/rates/old-piece</loc><lastmod>2025-01-02</lastmod></url>
<url><loc>https://bank.example/insights/global-research/fx/known-piece</loc><lastmod>2026-11-20</lastmod></url>
<url><loc>https://bank.example/careers/jobs</loc><lastmod>2026-11-29</lastmod></url>
<url><loc>https://bank.example/insights/global-research/eco/no-date</loc></url>
</urlset>"""

PAGES = {
    "https://bank.example/insights/global-research/fx/dollar-outlook":
        '<html><head><meta property="og:title" content="Dollar outlook: strength ahead | Bank"></head></html>',
    "https://bank.example/insights/global-research/eco/no-date":
        '<html><head><title>Consumer spending trends</title>'
        '<meta property="article:published_time" content="2026-11-27T08:00:00Z"></head></html>',
}


class _Resp:
    def __init__(self, text, code=200):
        self.text, self.status_code, self.content = text, code, text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class TestSitemap:
    @pytest.fixture(autouse=True)
    def fake_http(self, monkeypatch):
        calls = []

        def get(url, timeout):
            calls.append(url)
            if url.endswith("sitemap.xml"):
                return _Resp(SITEMAP)
            return _Resp(PAGES.get(url, "<html></html>"))
        monkeypatch.setattr(scrapers, "_get", get)
        self.calls = calls

    def cfg(self, **kw):
        c = {"url": "", "base": "https://bank.example", "sitemap": "https://bank.example/sitemap.xml",
             "link_re": r"/insights/global-research/[a-z]+/[a-z0-9-]+$", "max_new": 10, "max_age_days": 120}
        c.update(kw)
        return c

    def test_new_recent_pages_with_title_and_date(self):
        rej = []
        rows = scrapers.scrape_site(self.cfg(), known=frozenset(
            {"https://bank.example/insights/global-research/fx/known-piece"}), rejected=rej)
        by_url = {r["url"].rsplit("/", 1)[1]: r for r in rows}
        assert set(by_url) == {"dollar-outlook", "no-date"}
        assert by_url["dollar-outlook"]["title"] == "Dollar outlook: strength ahead"
        assert by_url["dollar-outlook"]["date"] == datetime(2026, 11, 24)        # lastmod, no page date
        assert by_url["no-date"]["date"] == datetime(2026, 11, 27, 8, 0)          # page date wins
        assert "https://bank.example/insights/global-research/rates/old-piece" in rej
        assert not any("known-piece" in c or "careers" in c for c in self.calls)  # not fetched

    def test_page_date_title(self):
        t, d = scrapers.page_title_date('<title>Warsh opens new chapter | Man Group</title>'
                                        '<script>{"datePublished": "2026-10-29T12:00:00Z"}</script>')
        assert t == "Warsh opens new chapter" and d == datetime(2026, 10, 29, 12, 0)


class TestConditionalGet:
    def test_only_fresh_sources_send_validators(self, monkeypatch):
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))
        import ingest
        sent = {}

        class R:
            status_code = 304
            headers = {}

        def fake_get(url, headers, timeout):
            sent[url] = dict(headers)
            return R()
        monkeypatch.setattr(ingest.requests, "get", fake_get)
        cache = {"https://a/feed": {"etag": "E1", "newest": "2026-11-29T10:00:00"},
                 "https://b/feed": {"etag": "E2", "newest": "2026-11-29T10:00:00"},
                 "https://c/feed": {"etag": "E3"}}
        ingest._fetch_rss_worker(("A", "https://a/feed"), cache, fresh={"A"})
        ingest._fetch_rss_worker(("B", "https://b/feed"), cache, fresh={"A"})
        assert sent["https://a/feed"].get("If-None-Match") == "E1"
        assert "If-None-Match" not in sent["https://b/feed"]       # nothing recent stored: full feed
        ingest._fetch_rss_worker(("C", "https://c/feed"), cache, fresh={"A", "C"})
        assert "If-None-Match" not in sent["https://c/feed"]       # feed date unknown: full feed
        assert ingest.SOURCE_FEED_NEWEST.get("A") == "2026-11-29T10:00:00"   # 304 keeps the feed date

    def test_fresh_sources_from_db(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        from backend.models import Base, Paper
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))
        import ingest
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=eng)
        db = sessionmaker(bind=eng)()
        now = utcnow()
        db.add(Paper(id="1", title="a", source="Fed Press", clean_title_hash="1", created_at=now - timedelta(hours=5)))
        db.add(Paper(id="2", title="b", source="RBA Media Releases", clean_title_hash="2",
                     created_at=now - timedelta(days=20)))
        db.commit()
        assert ingest._fresh_sources(db) == {"Fed Press"}


FEED = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'
        b'<item><title>Policy rate kept unchanged</title><link>https://x/1</link>'
        b'<pubDate>Mon, 30 Nov 2026 09:00:00 GMT</pubDate></item></channel></rss>')


class TestChromeFallback:
    """requests fails (TLS reset, 503 front end) -> one curl_cffi retry as Chrome."""

    def _ingest(self, monkeypatch):
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))
        import ingest
        monkeypatch.setattr(ingest, "HTTP_MAX_RETRIES", 0)
        return ingest

    class Ok:
        status_code = 200
        headers = {}
        content = FEED

        def raise_for_status(self):
            pass

    def test_ssl_error_retried_as_chrome(self, monkeypatch):
        ingest = self._ingest(monkeypatch)

        def boom(url, headers, timeout):
            raise ingest.requests.exceptions.SSLError("EOF occurred in violation of protocol")
        monkeypatch.setattr(ingest.requests, "get", boom)
        monkeypatch.setattr(ingest.netguard, "impersonated_get", lambda url, headers, timeout: self.Ok())
        name, _, status, feed, _ = ingest._fetch_rss_worker(("ING THINK", "https://t/rss"), {}, fresh=set())
        assert status == "200" and len(feed.entries) == 1

    def test_503_retried_as_chrome(self, monkeypatch):
        ingest = self._ingest(monkeypatch)

        class Busy:
            status_code = 503
            headers = {}

            def raise_for_status(self):
                raise ingest.requests.exceptions.HTTPError(response=self)
        monkeypatch.setattr(ingest.requests, "get", lambda url, headers, timeout: Busy())
        monkeypatch.setattr(ingest.netguard, "impersonated_get", lambda url, headers, timeout: self.Ok())
        assert ingest._fetch_rss_worker(("SNB Press", "https://s/rss"), {}, fresh=set())[2] == "200"

    def test_both_fail_reports_the_first_error(self, monkeypatch):
        ingest = self._ingest(monkeypatch)

        def boom(url, headers, timeout):
            raise ingest.requests.exceptions.ConnectionError("reset")

        def boom2(url, headers, timeout):
            raise RuntimeError("curl: (35)")
        monkeypatch.setattr(ingest.requests, "get", boom)
        monkeypatch.setattr(ingest.netguard, "impersonated_get", boom2)
        status = ingest._fetch_rss_worker(("X", "https://x/rss"), {}, fresh=set())[2]
        assert status.startswith("err: ConnectionError")


class TestCatalog:
    def test_names_unique_and_feeds_set(self):
        names = [s["name"] for s in sources.CATALOG]
        assert len(names) == len(set(names))
        assert all(s["feed"] for s in sources.CATALOG if s["kind"] == "rss")

    def test_every_zone_is_declared(self):
        assert set(sources.ZONE_ORDER) == set(sources.ZONES)
        assert {s["zone"] for s in sources.CATALOG} <= set(sources.ZONES)
        assert "NOK" in sources.ZONES      # Norges Bank
