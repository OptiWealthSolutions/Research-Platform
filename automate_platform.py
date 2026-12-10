"""Ingestion loop (launchd agent io.optiwealth.research.ingest).

One pass every INGEST_INTERVAL seconds (default 1800). scripts/ingest.py holds
a file lock, so a pass started from the UI or the MCP while this loop runs is
skipped instead of racing on SQLite.

After each pass, the article sheets (scripts/article_briefs.py, local LLM) are
started in the background with a time budget (BRIEFS_BUDGET_MIN, default 25):
the loop never waits for them, so a slow or absent LLM never delays
ingestion. Their own lock makes a start while the previous pass still runs a
no-op. BRIEFS_DISABLE=1 turns them off.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

INTERVAL = int(os.environ.get("INGEST_INTERVAL", "1800"))
PYTHON_PATH = os.environ.get("PYBIN", sys.executable)
ROOT = os.path.dirname(os.path.abspath(__file__))


BRIEFS_BUDGET_MIN = os.environ.get("BRIEFS_BUDGET_MIN", "25")
BRIEFS_LOG = os.path.join(ROOT, "logs", "article_briefs.log")
BRIEFS_STATS = os.path.join(ROOT, "logs", "article_briefs.jsonl")      # backend/articlebriefs.STATS_PATH


def start_briefs():
    """Start one article-briefs pass in the background (never waited for)."""
    if os.environ.get("BRIEFS_DISABLE") == "1":
        # heartbeat in logs/article_briefs.jsonl (same line as articlebriefs.record_skip): the API
        # health then says `briefs: disabled (...)`, not `error: no pass since ...`
        llm_on = os.environ.get("LOCAL_LLM_ENABLE", "").strip() == "1"     # backend/localllm.enabled
        line = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "skipped": "BRIEFS_DISABLE=1",
                "llm_enabled": llm_on, "error": None}
        try:
            os.makedirs(os.path.dirname(BRIEFS_STATS), exist_ok=True)
            with open(BRIEFS_STATS, "a") as f:
                f.write(json.dumps(line) + "\n")
        except OSError as e:
            print(f"[!] briefs heartbeat not written: {e}", flush=True)
        why = ", ".join((["LOCAL_LLM_ENABLE=0"] if not llm_on else []) + ["BRIEFS_DISABLE=1"])
        print(f"[-] briefs: disabled ({why}): sheets not started", flush=True)
        return
    try:
        os.makedirs(os.path.dirname(BRIEFS_LOG), exist_ok=True)
        log = open(BRIEFS_LOG, "a")
        subprocess.Popen([PYTHON_PATH, "-u", os.path.join(ROOT, "scripts", "article_briefs.py"),
                          "--days", "7", "--budget-min", BRIEFS_BUDGET_MIN],
                         cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
        log.close()
    except Exception as e:                          # never let the sheets stop the ingestion loop
        print(f"[!] article briefs not started: {type(e).__name__}: {e}", flush=True)


def start_catalog_warm():
    """Embed the new articles for /mcp/articles_catalog in the background."""
    if os.environ.get("CATALOG_WARM_DISABLE") == "1":
        return
    try:
        log = open(os.path.join(ROOT, "logs", "articles_catalog.log"), "a")
        subprocess.Popen([PYTHON_PATH, "-u", os.path.join(ROOT, "scripts", "articles_catalog.py"), "--hours", "48"],
                         cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
        log.close()
    except Exception as e:                          # never let the catalogue stop the ingestion loop
        print(f"[!] catalogue warm-up not started: {type(e).__name__}: {e}", flush=True)


def run_worker():
    script_path = os.path.join(ROOT, "scripts", "ingest.py")
    print(f"[*] ingestion loop, every {INTERVAL}s", flush=True)
    while True:
        print(f"\n[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] sync", flush=True)
        try:
            subprocess.run([PYTHON_PATH, "-u", script_path], check=True, cwd=ROOT, timeout=3 * 3600)
        except subprocess.CalledProcessError as e:
            print(f"[!] ingestion exited {e.returncode}", flush=True)
        except subprocess.TimeoutExpired:
            print("[!] ingestion pass exceeded 3 h, killed", flush=True)
        start_catalog_warm()
        start_briefs()
        time.sleep(INTERVAL)


if __name__ == "__main__":
    run_worker()
