"""Reading pass: fetch and store the body of every article that is free to read.

Until 2026-12-01 the only step that fetched article bodies was the local-LLM
sheets pass; turning lfm3 off silently stopped the reading (2 % of the free
articles were read in the week to 2026-12-12). This pass has no LLM: it runs
after each ingestion, before the scoring (backend/newsengine.py).

Rules:
  * paywalled domains are never requested: title + feed abstract, `paywall`;
  * statistical dataset updates (Eurostat codes) are not articles: skipped;
  * a domain that refuses BLOCK_AFTER times in a row (403/429, empty body) is
    left alone for the rest of the pass: no hammering;
  * at most PER_DOMAIN requests at a time on one domain, with a pause;
  * a page whose body shares no significant word with the title is a cookie
    wall or a site page, not the article: `abstract`, never `full`;
  * a failed read is retried after RETRY_HOURS, MAX_AGE_DAYS at most.
"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import or_

from . import fulltext
from .models import Paper
from .timeutil import utcnow

WORKERS = 8
PER_DOMAIN = 2
PAUSE = 0.4
BLOCK_AFTER = 6
RETRY_HOURS = 12
# Links that only redirect through a script page: never fetched, the item keeps its title.
NO_FETCH = ("news.google.com",)
COMMIT_EVERY = 25
DATASET = re.compile(r"dataset:\s*(updated|new|deleted|reinstated)", re.I)
_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
# furniture found at the tail of free pages: the article ends where it starts
_TAIL = re.compile(r"\n(?:Latest comments|Trade With A Regulated Broker|Trending Stocks|Join our investing challenges|"
                   r"This article was generated with the support of AI|Read (?:more|next):|Information on these pages contains "
                   r"forward-looking|\(This (?:article|story) was (?:created|generated) with).*", re.S)


def is_dataset(title: str | None, abstract: str | None = None) -> bool:
    """Eurostat & co. `IRT_ST_M - "Dataset: updated data"`: a code, not an article."""
    return bool(DATASET.search(f"{title or ''} {abstract or ''}"))


def trim(text: str) -> str:
    """Drop the site furniture that follows the article, when what is left is still an article."""
    cut = _TAIL.sub("", text or "").strip()
    return cut if len(cut) >= 300 else (text or "").strip()


def matches_title(title: str, body: str) -> bool:
    words = {w.lower() for w in _WORD.findall(title or "")}
    if len(words) < 2:
        return True
    head = (body or "")[:6000].lower()
    return any(w in head for w in words)


def todo(db, *, days: float = 7, limit: int | None = None):
    """Recent articles never read (or whose last attempt failed more than RETRY_HOURS ago), newest first."""
    now = utcnow()
    q = (db.query(Paper.id, Paper.title, Paper.abstract, Paper.source, Paper.source_url, Paper.pdf_url)
         .filter(or_(Paper.published_date >= now - timedelta(days=days),
                     Paper.created_at >= now - timedelta(days=days)))
         .filter(or_(Paper.text_access.is_(None), Paper.text_access == "abstract"))
         .filter(or_(Paper.text_source.is_(None), Paper.text_source.notin_(("pdf", "html"))))
         .filter(or_(Paper.text_fetched_at.is_(None),
                     Paper.text_fetched_at < now - timedelta(hours=RETRY_HOURS)))
         .order_by(Paper.published_date.desc()))
    out = []
    for r in q.all():
        if is_dataset(r.title, r.abstract) or not (r.source_url or r.pdf_url):
            continue
        out.append(SimpleNamespace(id=r.id, title=r.title, abstract=r.abstract, source=r.source,
                                   source_url=r.source_url, pdf_url=r.pdf_url))
        if limit and len(out) >= limit:
            break
    return out


def read_pending(db, *, days: float = 7, limit: int | None = None, budget_seconds: float = 900,
                 fetch=None, log=print) -> dict:
    """Read what can be read within the budget; returns the counts by outcome and by source."""
    fetch = fetch or fulltext.fetch_with_access
    t0 = time.monotonic()
    stats: Counter = Counter()
    by_source: dict[str, Counter] = defaultdict(Counter)
    pending = todo(db, days=days, limit=limit)
    free = []
    for p in pending:
        dom = fulltext._domain(p.source_url or p.pdf_url)
        if any(dom == d or dom.endswith("." + d) for d in NO_FETCH):
            db.query(Paper).filter(Paper.id == p.id).update(
                {"text_access": "abstract", "text_fetched_at": utcnow()}, synchronize_session=False)
            stats["no_fetch"] += 1
            by_source[p.source]["no_fetch"] += 1
        elif fulltext.is_paywall_domain(p.source_url or p.pdf_url):
            # known paywall: never requested, the row says so
            db.query(Paper).filter(Paper.id == p.id).update(
                {"text_access": "paywall", "text_fetched_at": utcnow()}, synchronize_session=False)
            stats["paywall"] += 1
            by_source[p.source]["paywall"] += 1
        else:
            free.append(p)
    db.commit()

    sems: dict[str, threading.Semaphore] = defaultdict(lambda: threading.Semaphore(PER_DOMAIN))
    fails: Counter = Counter()
    lock = threading.Lock()

    def one(p):
        dom = fulltext._domain(p.source_url or p.pdf_url)
        with lock:
            sem = sems[dom]
        with sem:
            if fails[dom] >= BLOCK_AFTER:
                return p, None, None, "blocked"
            if time.monotonic() - t0 > budget_seconds:
                return p, None, None, "budget"
            try:
                text, src, access = fetch(p, timeout=20)
            except Exception as e:                       # one bad page never stops the pass
                text, src, access = "", "abstract", "abstract"
                stats[f"error:{type(e).__name__}"] += 1
            time.sleep(PAUSE)
        if access == "full":
            text = trim(text)
            if not matches_title(p.title, text):
                text, src, access = fulltext._fallback(p), "abstract", "abstract"
        with lock:
            fails[dom] = 0 if access == "full" else fails[dom] + 1
        return p, text, src, access

    done = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for fut in as_completed([ex.submit(one, p) for p in free]):
            p, text, src, access = fut.result()
            stats[access] += 1
            by_source[p.source][access] += 1
            if access == "blocked":                      # left alone: not asked again before RETRY_HOURS
                db.query(Paper).filter(Paper.id == p.id).update(
                    {"text_access": "abstract", "text_fetched_at": utcnow()}, synchronize_session=False)
            if text is None:
                continue
            db.query(Paper).filter(Paper.id == p.id).update(
                {"full_text": text, "text_source": src, "text_access": access, "text_fetched_at": utcnow()},
                synchronize_session=False)
            done += 1
            if done % COMMIT_EVERY == 0:
                db.commit()
                if done % 200 == 0:
                    log(f"    {done}/{len(free)} lus en {time.monotonic() - t0:.0f} s : {dict(stats)}")
    db.commit()
    return {"pending": len(pending), "free": len(free), "stats": dict(stats), "seconds": round(time.monotonic() - t0),
            "by_source": {s: dict(c) for s, c in sorted(by_source.items())}}
