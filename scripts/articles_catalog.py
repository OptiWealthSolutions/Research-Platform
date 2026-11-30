"""Articles catalogue (backend/artcatalog.py): embed the recent articles ahead
of the first call, or print the catalogue.

Run:  /opt/anaconda3/bin/python3 scripts/articles_catalog.py [--hours 48] [--csv] [--limit N]

Without --csv it only fills the `paper_embeddings` cache (Qwen vectors) so
that /mcp/articles_catalog answers at once. The ingestion loop
(automate_platform.py) starts it in the background after each ingestion.
"""
import argparse
import os
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(ROOT)

from backend.database import SessionLocal, engine  # noqa: E402
from backend.models import Base  # noqa: E402
from backend import artcatalog  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=48)
    ap.add_argument("--csv", action="store_true", help="print the catalogue as CSV")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        t0 = time.monotonic()
        doc = artcatalog.build(db, hours=args.hours, limit=args.limit, embed_budget_seconds=900)
        if args.csv:
            sys.stdout.write(artcatalog.to_csv(doc))
        else:
            c = doc["coverage"]
            print(f"[=] {c['articles']} articles, {c['embedded']} embedded in {c['embed_seconds']} s "
                  f"({time.monotonic() - t0:.1f} s total), error={c['embed_error']}", flush=True)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    if "--csv" not in sys.argv:
        print(f"[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] ARTICLES CATALOG WARM", flush=True)
    sys.exit(main())
