import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base

# Absolute path: the DB no longer depends on the working directory of whoever
# imports this module (uvicorn, scheduler, scripts, tests).
BOC_TZ = ZoneInfo("America/Toronto")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("RP_DB_PATH", os.path.join(ROOT, "research.db"))
SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 30}
)


def restrict_permissions(db_path: str = DB_PATH) -> None:
    """Base et clés lisibles par le seul propriétaire (600). SQLite crée le -wal et le -shm
    avec les droits de la base."""
    for f in (db_path, f"{db_path}-wal", f"{db_path}-shm", os.path.join(ROOT, ".env")):
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):
    # WAL: readers (API, MCP) never block on the ingest writer; busy_timeout
    # absorbs the short write locks instead of raising "database is locked".
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA cache_size=-8000")
    cur.execute("PRAGMA temp_store=FILE")
    cur.close()
    restrict_permissions()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def run_migrations():
    """Lightweight additive migration: add new columns to an existing
    SQLite `papers` table without dropping data. Safe to run repeatedly."""
    inspector = inspect(engine)
    if "papers" not in inspector.get_table_names():
        return  # create_all will build the full schema
    existing = {c["name"] for c in inspector.get_columns("papers")}
    new_columns = {
        "currency_pairs": "JSON",
        "created_at": "DATETIME",
        "summary": "TEXT",
        "keywords": "JSON",
        "sentiment_label": "VARCHAR",
        "sentiment_score": "FLOAT",
        "sentiment_detail": "JSON",
        "interest_score": "INTEGER",
        "impact_score": "FLOAT",
        "analyzed_at": "DATETIME",
        "thesis": "VARCHAR",
        "thesis_tags": "JSON",
        "area": "JSON",
        "image_url": "VARCHAR",
        "published_precision": "VARCHAR",
        "full_text": "TEXT",
        "text_source": "VARCHAR",
        "text_fetched_at": "DATETIME",
        "doc_kind": "VARCHAR",
        "analysis_tier": "VARCHAR",
        "analysis_engine": "VARCHAR",
        "relevance_score": "FLOAT",
        "content_depth": "VARCHAR",
        "asset_impacts": "JSON",
        "quant_taxonomy": "JSON",
        "macro_facts_at": "DATETIME",
        "text_access": "VARCHAR",
        "brief_at": "DATETIME",
        "news_read": "JSON",
        "news_model": "VARCHAR",
        "news_scored_at": "DATETIME",
    }
    added = []
    with engine.begin() as conn:
        for name, coltype in new_columns.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE papers ADD COLUMN {name} {coltype}"))
                added.append(name)
        if "published_precision" in added:
            # Rows ingested before 2026-11-13 had their time of day overwritten
            # with the Paris ingest clock: only their calendar date is true.
            conn.execute(text("UPDATE papers SET published_precision='date'"))
            conn.execute(text(
                "UPDATE papers SET published_precision='suspect' "
                "WHERE published_date > datetime('now', '+1 day')"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_papers_source_pub ON papers (source, published_date)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_papers_analyzed ON papers (analyzed_at)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_papers_source_url ON papers (source_url)"))
        # Bank of Canada feeds write Ottawa time with a UTC label: rows stored before
        # 2026-12-21 are moved once to true UTC (user_version is the marker).
        if conn.execute(text("PRAGMA user_version")).scalar() < 1:
            for pid, d in conn.execute(text(
                    "SELECT id, published_date FROM papers WHERE published_precision='datetime' "
                    "AND source_url LIKE '%//www.bankofcanada.ca/%'")).all():
                utc = datetime.fromisoformat(d).replace(tzinfo=BOC_TZ).astimezone(timezone.utc)
                conn.execute(text("UPDATE papers SET published_date=:d WHERE id=:i"),
                             {"d": utc.strftime("%Y-%m-%d %H:%M:%S.%f"), "i": pid})
            conn.execute(text("PRAGMA user_version = 1"))
        # empty date field of a feed stored as 1899-12-30: the page name carries the true date
        # (federalreserve.gov/.../barr20260318a.htm), else the row is only "first seen"
        for pid, url, created in conn.execute(text(
                "SELECT id, source_url, created_at FROM papers WHERE published_date < '1950-01-01'")).all():
            m = re.search(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})[a-z]?\.(?:html?|pdf)$", url or "")
            conn.execute(text("UPDATE papers SET published_date=:d, published_precision=:p WHERE id=:i"),
                         {"d": "-".join(m.groups()) + " 00:00:00.000000" if m else created,
                          "p": "date" if m else "seen", "i": pid})
    # macro_facts (backend/macrofacts.py): create_all builds the table; later
    # columns are added here the same additive way.
    if "macro_facts" in inspect(engine).get_table_names():
        have = {c["name"] for c in inspect(engine).get_columns("macro_facts")}
        with engine.begin() as conn:
            for name, coltype in {"event_id": "VARCHAR", "horizon": "VARCHAR"}.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE macro_facts ADD COLUMN {name} {coltype}"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_macro_facts_zone_ind "
                              "ON macro_facts (zone, indicator, published_date)"))
