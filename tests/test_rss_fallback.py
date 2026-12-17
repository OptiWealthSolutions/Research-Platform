"""Repli User-Agent RSS et verrou non destructif dans scripts/ingest.py."""
from types import SimpleNamespace
import requests

import scripts.ingest as ingest


_VALID_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test</title>
<item><title>Article 1</title><link>https://example.test/1</link></item>
</channel></rss>"""

_CHALLENGE_HTML = b"<html><body>Please enable JavaScript</body></html>"


def _resp(status: int, content: bytes = b"", headers: dict | None = None):
    def raise_for_status():
        if status >= 400:
            err = requests.exceptions.HTTPError(f"HTTP {status}")
            err.response = r
            raise err

    r = SimpleNamespace(
        status_code=status,
        content=content,
        headers=headers or {},
        raise_for_status=raise_for_status,
    )
    return r


def test_rss_fallback_after_403_and_impersonated_html_challenge(monkeypatch):
    monkeypatch.setattr(ingest, "_record_success", lambda *a, **k: None)
    monkeypatch.setattr(ingest, "_record_error", lambda *a, **k: None)

    def fake_get(url, headers=None, timeout=22):
        ua = (headers or {}).get("User-Agent", "")
        if "HoracleResearch" in ua:
            return _resp(200, _VALID_RSS, {"ETag": '"v1"'})
        return _resp(403)

    monkeypatch.setattr(ingest.requests, "get", fake_get)
    monkeypatch.setattr(ingest, "_impersonated", lambda url, hdrs: _resp(200, _CHALLENGE_HTML))

    name, url, status, feed, meta = ingest._fetch_rss_worker(("Japan Today Business", "https://jp.test/rss"), {})
    assert name == "Japan Today Business"
    assert status == "200"
    assert len(feed.entries) == 1
    assert meta["etag"] == '"v1"'


def test_rss_fallback_after_403_and_impersonated_403(monkeypatch):
    monkeypatch.setattr(ingest, "_record_success", lambda *a, **k: None)
    monkeypatch.setattr(ingest, "_record_error", lambda *a, **k: None)

    def fake_get(url, headers=None, timeout=22):
        ua = (headers or {}).get("User-Agent", "")
        if "HoracleResearch" in ua:
            return _resp(200, _VALID_RSS)
        return _resp(403)

    monkeypatch.setattr(ingest.requests, "get", fake_get)
    monkeypatch.setattr(ingest, "_impersonated", lambda url, hdrs: _resp(403))

    _, _, status, feed, _ = ingest._fetch_rss_worker(("NBER", "https://nber.test/rss"), {})
    assert status == "200"
    assert len(feed.entries) == 1


def test_rss_fallback_after_200_empty_feed(monkeypatch):
    monkeypatch.setattr(ingest, "_record_success", lambda *a, **k: None)
    monkeypatch.setattr(ingest, "_record_error", lambda *a, **k: None)

    def fake_get(url, headers=None, timeout=22):
        ua = (headers or {}).get("User-Agent", "")
        if "HoracleResearch" in ua:
            return _resp(200, _VALID_RSS)
        return _resp(200, b"")

    monkeypatch.setattr(ingest.requests, "get", fake_get)

    _, _, status, feed, _ = ingest._fetch_rss_worker(("RNZ Business", "https://rnz.test/rss"), {})
    assert status == "200"
    assert len(feed.entries) == 1


def test_is_running_does_not_truncate_lock(monkeypatch, tmp_path):
    lock_file = tmp_path / ".ingest.lock"
    lock_file.write_text("existing-marker")
    monkeypatch.setattr(ingest, "_LOCK_PATH", str(lock_file))
    assert ingest.is_running() is False
    assert lock_file.read_text() == "existing-marker"
