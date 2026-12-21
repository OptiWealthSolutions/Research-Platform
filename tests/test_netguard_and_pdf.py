"""Regression tests for SSRF guard on impersonated_get, /api/quant/pdf validation, and atomic watchlist."""
from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import main, netguard, schemas  # noqa: E402


def test_impersonated_get_checks_url_and_blocks_private_ip(monkeypatch):
    called = []

    fake_cr = types.SimpleNamespace(get=lambda *a, **k: called.append((a, k)))
    fake_pkg = types.SimpleNamespace(requests=fake_cr)
    monkeypatch.setitem(sys.modules, "curl_cffi", fake_pkg)

    with pytest.raises(netguard.UnsafeURL):
        netguard.impersonated_get("http://127.0.0.1:8000/api/status")
    assert called == []

    with pytest.raises(netguard.UnsafeURL):
        netguard.impersonated_get("http://169.254.169.254/latest/meta-data/")
    assert called == []


def test_quant_pdf_validates_host_and_catches_unsafe_url(monkeypatch):
    c = TestClient(main.app)
    assert c.get("/api/quant/pdf", params={"url": "https://evil.example/pdf/1234.pdf"}).status_code == 400
    assert c.get("/api/quant/pdf", params={"url": "https://arxiv.org/abs/1234.5678"}).status_code == 400

    def boom(*a, **k):
        raise netguard.UnsafeURL("loopback blocked")

    monkeypatch.setattr(netguard, "safe_get", boom)
    r = c.get("/api/quant/pdf", params={"url": "https://arxiv.org/pdf/2401.00001.pdf"})
    assert r.status_code == 400


def test_save_watchlist_atomic(tmp_path, monkeypatch):
    fake_file = tmp_path / "backend" / "main.py"
    fake_file.parent.mkdir(parents=True)
    monkeypatch.setattr(main, "__file__", str(fake_file))
    res = main.save_watchlist(schemas.DigestRequest(ids=["a", "b"]))
    assert res == {"saved": 2}
    out = tmp_path / "watchlist.json"
    assert json.loads(out.read_text(encoding="utf-8"))["ids"] == ["a", "b"]
    assert list(tmp_path.glob("*.tmp")) == []
    assert Path(out).exists()
