"""Replies kept encoded: reused while the base is unchanged, never after a write, never for an error."""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("RP_DB_PATH", ":memory:")

import pytest  # noqa: E402

from backend import respcache as R  # noqa: E402


@pytest.fixture
def base(tmp_path, monkeypatch):
    p = tmp_path / "x.db"
    p.write_text("a")
    monkeypatch.setattr(R, "DB_PATH", str(p))
    R._kept.clear()
    return p


def _reply(key, out, calls):
    def build():
        calls.append(1)
        return out
    return json.loads(R.reply(key, build).body)


def test_reused_until_the_base_moves(base):
    calls = []
    assert _reply("k", {"n": 1}, calls) == {"n": 1}
    assert _reply("k", {"n": 2}, calls) == {"n": 1} and len(calls) == 1
    base.write_text("ab")
    assert _reply("k", {"n": 2}, calls) == {"n": 2}
    (base.parent / "x.db-wal").write_text("w")
    assert _reply("k", {"n": 3}, calls) == {"n": 3}


def test_expires_with_the_clock(base, monkeypatch):
    calls = []
    _reply("k", {"n": 1}, calls)
    monkeypatch.setattr(R, "TTL_S", 0.0)
    assert _reply("k", {"n": 2}, calls) == {"n": 2}


def test_error_is_not_kept(base):
    calls = []
    assert _reply("k", {"ok": False}, calls) == {"ok": False}
    assert _reply("k", {"ok": True}, calls) == {"ok": True}


def test_no_file_no_reuse(monkeypatch):
    monkeypatch.setattr(R, "DB_PATH", ":memory:")
    calls = []
    _reply("m", {"n": 1}, calls)
    assert _reply("m", {"n": 2}, calls) == {"n": 2}


def test_bounded(base):
    for i in range(3 * R.KEEP):
        R.reply(f"k{i}", lambda: {})
    assert len(R._kept) <= R.KEEP
