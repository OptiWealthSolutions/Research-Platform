"""Accès depuis le réseau local ou depuis un site ouvert dans le navigateur."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RP_DB_PATH", ":memory:")

from backend import main, netguard  # noqa: E402

LOCAL = "http://127.0.0.1:8001"


def test_every_launch_mode_listens_on_loopback_only():
    launch = json.loads((ROOT / ".claude" / "launch.json").read_text())["configurations"]
    commands = [" ".join(c["runtimeArgs"]) for c in launch]
    for name in ("run.sh", "start.sh", "scripts/launchd/install.sh"):
        script = (ROOT / name).read_text().replace("\\\n", " ")
        commands += [ln.strip() for ln in script.splitlines()
                     if re.search(r"-m (uvicorn|http\.server)\b", ln) and not ln.lstrip().startswith(("#", "pkill"))]
    assert len(commands) == 8          # API + site, pour launch.json, run.sh, start.sh et launchd
    for cmd in commands:
        flag = "--host" if "uvicorn" in cmd else "--bind"
        assert f"{flag} 127.0.0.1" in cmd, cmd


@pytest.mark.parametrize("path", ["/api/stats", "/mcp/status", "/.well-known/mcp-capabilities", "/docs"])
def test_foreign_host_is_refused(path):
    c = TestClient(main.app, base_url=LOCAL)
    for host in ("evil.example", "evil.example:8001", "192.168.1.20:8001", "127.0.0.1.evil.example",
                 "localhost.evil.example:8001", "[::1].evil.example", ""):
        r = c.get(path, headers={"Host": host})
        assert r.status_code == 400, (host, r.status_code)


def test_local_hosts_are_served():
    c = TestClient(main.app, base_url=LOCAL)
    for host in ("127.0.0.1:8001", "localhost:8001", "127.0.0.1", "[::1]:8001"):
        assert c.get("/mcp/status", headers={"Host": host}).status_code == 200, host


def test_post_from_another_origin_is_refused_on_api_and_mcp():
    c = TestClient(main.app, base_url=LOCAL)
    for origin in ("https://evil.example", "http://192.168.1.20:3001", "null"):
        for path in ("/api/digest", "/api/ingest", "/mcp/get_digest", "/mcp/ingest_trigger", "/mcp/news_score"):
            r = c.post(path, json={"ids": []}, headers={"Origin": origin})
            assert r.status_code == 403, (origin, path)
    # l'orchestrateur, le Hub et les clients MCP n'envoient pas d'Origin ; le site local envoie la sienne
    assert c.post("/api/digest", json={"ids": []}).status_code == 200
    assert c.post("/api/digest", json={"ids": []}, headers={"Origin": "http://127.0.0.1:3001"}).status_code == 200
    assert c.post("/mcp/news_score", json={}).status_code == 422


def test_cors_has_no_wildcard():
    c = TestClient(main.app, base_url=LOCAL)
    assert "*" not in main.ALLOWED_ORIGINS
    ask = {"Access-Control-Request-Method": "POST"}
    for path in ("/api/digest", "/mcp/get_digest"):
        r = c.options(path, headers={**ask, "Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in r.headers
    r = c.options("/api/digest", headers={**ask, "Origin": "http://localhost:3001"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3001"


class _Upstream:
    def __init__(self, ctype, url):
        self.headers, self.url = {"Content-Type": ctype}, url

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b"%PDF-1.4"

    def close(self):
        pass


def test_pdf_proxy_never_serves_third_party_html_under_this_origin(monkeypatch):
    url = "https://arxiv.org/pdf/2401.00001.pdf"
    c = TestClient(main.app, base_url=LOCAL)
    for ctype in ("text/html; charset=utf-8", "image/svg+xml", "application/xhtml+xml"):
        monkeypatch.setattr(netguard, "safe_get", lambda *a, _c=ctype, **k: _Upstream(_c, url))
        r = c.get("/api/quant/pdf", params={"url": url}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == url, ctype
    monkeypatch.setattr(netguard, "safe_get", lambda *a, **k: _Upstream("application/octet-stream", url))
    r = c.get("/api/quant/pdf", params={"url": url})
    assert r.headers["content-type"] == "application/pdf" and r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.skipif(not shutil.which("node"), reason="node absent")
def test_frontend_escapes_external_text_and_keeps_only_web_links():
    app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    funcs = "".join(re.search(rf"^function {n}\(.*?^}}\n", app, re.M | re.S).group(0) for n in ("esc", "safeUrl"))
    inputs = ["javascript:alert(1)", " JaVaScRiPt:alert(1)", "data:text/html,<script>", "vbscript:x", "/relatif", "",
              "https://ex.com/a?b=1&c=2", "https://ex.com/a');x:url('b\\"]
    js = funcs + (f"const u = {json.dumps(inputs)}.map(safeUrl);"
                  "console.log(JSON.stringify([u, esc('<img src=x onerror=a()> \"q\"')]));")
    urls, text = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert urls[:6] == [""] * 6
    assert urls[6] == "https://ex.com/a?b=1&c=2"
    assert urls[7].startswith("https://ex.com/") and "'" not in urls[7] and "\\" not in urls[7]
    assert text == "&lt;img src=x onerror=a()&gt; &quot;q&quot;"
    # aucun lien de flux ne reçoit une adresse non filtrée
    assert not re.search(r'href="\$\{esc\(p\.(source_url|pdf_url|abs_url)|\.href = p\.|iframe\.src = p\.', app)


def test_database_files_are_owner_only(tmp_path):
    db = tmp_path / "r.db"
    db.touch(mode=0o644)
    code = ("from sqlalchemy import text\nfrom backend.database import engine\n"
            "with engine.begin() as c:\n    c.execute(text('create table t (x)'))\n"
            "    import os, stat\n"
            "    print(*[oct(stat.S_IMODE(os.stat(os.environ['RP_DB_PATH'] + s).st_mode)) for s in ('', '-wal', '-shm')])")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
                       env={**os.environ, "RP_DB_PATH": str(db)})
    assert r.stdout.split() == ["0o600"] * 3
    assert stat.S_IMODE(db.stat().st_mode) == 0o600


def test_no_key_written_in_tracked_files():
    files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.split(b"\0")
    literal = re.compile(rb"(?i)(api[_-]?key|x-els-apikey|secret|token|passw(or)?d|smtp_pass)"
                         rb"[\"']?\s*[=:]\s*[\"'][A-Za-z0-9_\-]{16,}[\"']")
    found = [f.decode() for f in files if f and (ROOT / f.decode()).is_file() and literal.search((ROOT / f.decode()).read_bytes())]
    assert found == []
    tracked = [f.decode() for f in files]
    assert not [f for f in tracked if re.search(r"\.(db|sqlite|pem|key|log)($|-)|(^|/)\.env", f)]
