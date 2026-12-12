"""Read the bodies of the recent free articles (no LLM). See backend/reader.py.

Run:  /opt/anaconda3/bin/python3 scripts/read_texts.py [--days 7] [--budget 900] [--limit N]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import reader  # noqa: E402
from backend.database import SessionLocal  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--budget", type=float, default=900)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    db = SessionLocal()
    try:
        res = reader.read_pending(db, days=a.days, limit=a.limit, budget_seconds=a.budget)
    finally:
        db.close()
    print(f"[=] lecture : {res['pending']} en attente, {res['free']} libres, {res['stats']} en {res['seconds']} s", flush=True)
    for s, c in res["by_source"].items():
        print(f"    {s:32} {c}", flush=True)


if __name__ == "__main__":
    main()
