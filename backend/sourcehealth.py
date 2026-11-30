"""Health of each catalogued source, shared by `/api/health` (UI) and
`/mcp/platform_health` (agents, Horacle Orchestrator freshness guard).

Status of an ingested source, from the newest of (a) its newest stored item
and (b) the newest item seen in its feed / listing at the last read (items
deduplicated into another source still prove the feed is alive), and from the
source's cadence:
  no `max_age` (daily sources): healthy <= 7 days, warning <= 30, error beyond;
  `max_age` set (monthly / quarterly publications, backend/sources.py):
      healthy <= 3/4 of max_age, warning <= max_age, error beyond;
  error as well when nothing was ever stored or seen.
`portal` (link-only desks) and `retired` (feeds that died upstream, kept so
that their stored rows keep their category) are never errors.

Every error / warning row carries `fix`: where to look (module, config,
command), written for a human or an agent; the orchestrator shows it as is.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from . import sources as catalog

DEFAULT_MAX_AGE = 30
NOT_INGESTED = ("portal", "retired")
PY = "/opt/anaconda3/bin/python3"


def status_of(src: dict, last: Optional[datetime], now: datetime) -> tuple[str, Optional[int]]:
    kind = src.get("kind")
    if kind in NOT_INGESTED:
        return kind, None
    if last is None:
        return "error", None
    days = (now - last).days
    max_age = src.get("max_age") or DEFAULT_MAX_AGE
    healthy = round(0.75 * max_age) if src.get("max_age") else 7
    if days <= healthy:
        return "healthy", days
    if days <= max_age:
        return "warning", days
    return "error", days


def fix_hint(src: dict, status: str, last_error: Optional[str]) -> Optional[str]:
    """Where to look when a source is late or failing."""
    if status not in ("error", "warning"):
        return None
    name, kind = src["name"], src.get("kind")
    test = f'{PY} scripts/ingest.py --only "{name}" --no-analyze'
    err = (last_error or "").lower()
    cause = ""
    if "403" in err or "429" in err:
        cause = "Le site refuse le client (anti-bot) : backend/netguard.py impersonated_get. "
    elif "timeout" in err or "connection" in err:
        cause = "Réseau ou site lent : relancer ; si cela dure, vérifier l'URL. "
    elif "vide" in err:
        cause = "Le flux répond sans entrée : vérifier l'URL du flux. "
    if kind == "rss":
        return (f"{cause}Flux {src.get('feed')} lu par scripts/ingest.py (_fetch_rss_worker ; cache HTTP "
                f".rss_http_cache.json). Configuration : backend/sources.py, entrée « {name} ». Tester : {test}. "
                f"Si l'amont ne publie plus (curl -s {src.get('feed')}), remplacer le flux par une source "
                f"officielle équivalente ou passer l'entrée en kind=\"retired\".")
    if kind == "article_scrape":
        how = "sitemap + page (scrape_sitemap)" if (src.get("scrape") or {}).get("sitemap") else "liste HTML (link_re, date_mode)"
        return (f"{cause}Scraper {how} : backend/scrapers.py ; configuration : backend/sources.py, entrée « {name} ». "
                f"Tester : {PY} -m backend.scrapers puis {test}. Site bloqué ou rendu en JavaScript : passer en "
                f"kind=\"portal\".")
    if kind == "scrape":
        return (f"{cause}Scraper de liens : scripts/ingest.py scrape_html (href_contains) ; configuration : "
                f"backend/sources.py, entrée « {name} ». Tester : {test}.")
    return f"{cause}Configuration : backend/sources.py, entrée « {name} »."


def rows(db, now: datetime) -> list[dict]:
    """One dict per catalogued source (errors first)."""
    from sqlalchemy import func
    from . import models
    from scripts import ingest as ingest_mod
    counts = dict(db.query(models.Paper.source, func.count(models.Paper.id)).group_by(models.Paper.source).all())
    last_dates = dict(db.query(models.Paper.source, func.max(models.Paper.published_date))
                      .filter(models.Paper.published_date <= now)
                      .group_by(models.Paper.source).all())
    errors = ingest_mod.get_source_errors()
    seen_upstream = ingest_mod.get_feed_newest()
    out = []
    for s in catalog.CATALOG:
        stored = last_dates.get(s["name"])
        up = seen_upstream.get(s["name"])
        up = datetime.fromisoformat(up) if up else None
        last = max([d for d in (stored, up) if d is not None], default=None)
        status, days = status_of(s, last, now)
        err = errors.get(s["name"]) if status not in NOT_INGESTED else None
        out.append({"name": s["name"], "kind": s["kind"], "category": s["category"], "zone": s["zone"],
                    "last_published": last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else None,
                    "last_stored": stored.strftime("%Y-%m-%dT%H:%M:%SZ") if stored else None,
                    "last_seen_upstream": up.strftime("%Y-%m-%dT%H:%M:%SZ") if up else None,
                    "days_since_last": days, "max_age_days": s.get("max_age") or DEFAULT_MAX_AGE,
                    "status": status, "total_docs": counts.get(s["name"], 0), "last_error": err,
                    "fix": fix_hint(s, status, err), "note": s.get("note"),
                    "feed": s.get("feed"), "portal": s.get("portal")})
    order = {"error": 0, "warning": 1, "healthy": 2, "portal": 3, "retired": 4}
    out.sort(key=lambda x: (order.get(x["status"], 9), x["name"]))
    return out
