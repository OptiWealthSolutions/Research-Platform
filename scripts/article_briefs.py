"""Article sheets (backend/articlebriefs.py): catch-up and incremental passes.

Run:  /opt/anaconda3/bin/python3 scripts/article_briefs.py [--days 7] [--budget-min 25] [--max N]
                                                         [--no-llm] [--regroup-only] [-v]

Newest articles first; each pass stops at its time budget and the next pass
resumes where it stopped (articles without a sheet). A file lock makes a
second pass started while one runs a no-op. The ingestion loop
(automate_platform.py) starts one pass in the background after each
ingestion, so a slow or absent LLM never delays ingestion. Stats (time per
article, volume, error) are appended to logs/article_briefs.jsonl; the API
reads the last line for its health (`article_briefs` in /api/health and
/mcp/platform_health).

Exit code 3 when the local LLM is switched off (LOCAL_LLM_ENABLE unset, by
decision since 2026-12-01), 2 when the pass produced no sheet it should have
(LLM unreachable, every LLM call failed): see articlebriefs.run_failure.
"""
import argparse
import fcntl
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(ROOT)

from backend.database import SessionLocal, engine, run_migrations  # noqa: E402
from backend.models import Base  # noqa: E402
from backend import articlebriefs  # noqa: E402

LOCK_PATH = os.path.join(ROOT, ".briefs.lock")
STATS_PATH = articlebriefs.STATS_PATH


def is_running() -> bool:
    try:
        with open(LOCK_PATH, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7, help="lookback window (published date)")
    ap.add_argument("--budget-min", type=float, default=None, help="stop after this many minutes")
    ap.add_argument("--max", type=int, default=None, help="at most N articles")
    ap.add_argument("--no-llm", action="store_true", help="fetch texts and gate only")
    ap.add_argument("--regroup-only", action="store_true", help="recompute dedup groups and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[-] another article-briefs pass is running: skipped")
        return 0
    try:
        Base.metadata.create_all(bind=engine)
        run_migrations()
        db = SessionLocal()
        try:
            if args.regroup_only:
                print(f"[=] {articlebriefs.regroup(db)}")
                return 0
            stats = articlebriefs.run(db, days=args.days, max_articles=args.max, use_llm=not args.no_llm,
                                      budget_seconds=args.budget_min * 60 if args.budget_min else None,
                                      verbose=args.verbose, log=lambda m: print(m, flush=True))
        finally:
            db.close()
        stats["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stats["model"] = articlebriefs.ollama_settings()[1]
        stats["days"] = args.days
        print(f"[=] {json.dumps(stats)}", flush=True)
        try:
            os.makedirs(os.path.dirname(STATS_PATH), exist_ok=True)
            with open(STATS_PATH, "a") as f:
                f.write(json.dumps(stats) + "\n")
        except OSError:
            pass
        if stats.get("llm_enabled") is False:      # switched off by decision: say so, never "ok"
            print(f"[-] {articlebriefs.disabled_detail(stats)}: {stats.get('waiting_llm', 0)} articles "
                  f"without a sheet", flush=True)
            return 3
        if stats.get("error"):                     # nothing produced that should have been: fail loudly
            print(f"[!] article briefs FAILED: {stats['error']}", flush=True)
            return 2
        return 0
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


if __name__ == "__main__":
    print(f"[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] ARTICLE BRIEFS START", flush=True)
    rc = main()
    print(f"[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] ARTICLE BRIEFS DONE", flush=True)
    sys.exit(rc)
