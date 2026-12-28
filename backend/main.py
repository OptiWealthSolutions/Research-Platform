from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import desc, func
from typing import Dict, List, Optional
from datetime import datetime, timedelta
from urllib.parse import urlparse
import os
import tempfile
import time
import threading
import requests
from fastapi.responses import RedirectResponse, StreamingResponse, Response
from starlette.background import BackgroundTask

from . import models, schemas, analysis, reports, fxcalls, pdfscrape, quant, macrofacts, articlebriefs
from . import sources as catalog
from . import search as search_mod
from . import netguard, respcache
from . import newsengine
from . import events as events_mod
from . import mcp as mcp_mod
from .timeutil import utcnow
from sqlalchemy.orm import defer
from starlette.responses import JSONResponse
from .database import SessionLocal, engine, get_db, run_migrations
from scripts import ingest as ingest_mod  # noqa: WPS433

# Create / migrate DB tables
models.Base.metadata.create_all(bind=engine)
run_migrations()

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # One scheduler only. The launchd agent io.optiwealth.research.ingest
    # (automate_platform.py) is the default; the in-process loop ran in
    # parallel with it before 2026-11-13. Opt in with RP_INAPP_SCHEDULER=1.
    if os.environ.get("RP_INAPP_SCHEDULER", "0") == "1":
        threading.Thread(target=_scheduler_loop, daemon=True).start()
    yield


app = FastAPI(title="Macroeconomic Research Aggregator API", lifespan=_lifespan)

# --- MCP surface for LLM integration (backend/mcp.py, one router) ---
app.include_router(mcp_mod.router)

# Local-only service: the browser UI is served on :3001. `allow_origins=["*"]`
# with credentials let any web page the user visits drive the API (ingest,
# watchlist overwrite, thesis tags). Only the local UI origins are allowed, and
# state-changing requests carrying a foreign Origin header are refused (CORS
# alone does not stop a "simple" cross-site POST from being executed).
_UI_PORT = os.environ.get("WEB_PORT", "3001")
ALLOWED_ORIGINS = [f"http://localhost:{_UI_PORT}", f"http://127.0.0.1:{_UI_PORT}"] + [
    o.strip() for o in os.environ.get("RP_EXTRA_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type"],
)


class _JsonGZip:
    """gzip (level 1: ~1.6 ms per 300 KB) for the large JSON / CSV answers when the client
    accepts it (httpx and browsers do; the body they decode is unchanged). PDFs and
    downloads are passed through: they do not compress and are streamed."""

    def __init__(self, app, minimum_size: int = 32_000):
        from starlette.middleware.gzip import GZipMiddleware
        self.app = app
        self.gz = GZipMiddleware(app, minimum_size=minimum_size, compresslevel=1)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path.startswith(("/api/", "/mcp/")) and not path.endswith(("/pdf", "/download", "/report")):
            await self.gz(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(_JsonGZip)


# The socket listens on 127.0.0.1 only, but a web page whose domain is re-pointed to
# 127.0.0.1 (DNS rebinding) still reaches it and reads the answers as same-origin:
# only local Host names are served.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"} | {
    h.strip().lower() for h in os.environ.get("RP_EXTRA_HOSTS", "").split(",") if h.strip()}


def _host_name(header: str) -> str:
    """Host header without its port ("[::1]:8001" -> "[::1]")."""
    h = header.strip().lower()
    if h.startswith("["):
        name, sep, port = h.partition("]")
        return name + sep if not port or (port[0] == ":" and port[1:].isdigit()) else h
    name, sep, port = h.partition(":")
    return name if not sep or port.isdigit() else h


@app.middleware("http")
async def _origin_guard(request, call_next):
    host = request.headers.get("host", "")
    if _host_name(host) not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "host refused"}, status_code=400)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"detail": f"origin {origin} refused"}, status_code=403)
    return await call_next(request)

# ---------------------------------------------------------------------------
# Scheduler automatique d'ingestion (toutes les 30 min par défaut, avec retry)
# ---------------------------------------------------------------------------
SYNC_INTERVAL_SEC = 30 * 60          # 30 minutes : bon compromis réactivité / ressources
SYNC_MAX_RETRIES = 3                 # tentatives en cas d'échec
SYNC_RETRY_BACKOFF_SEC = 60          # attente entre deux tentatives


def _sync_once():
    """Une passe d'ingestion dans le contexte applicatif."""
    try:
        models.Base.metadata.create_all(bind=engine)
        run_migrations()
        db = SessionLocal()
        try:
            ingest_mod.run(do_analyze=True, days=7)
        finally:
            db.close()
    except Exception as e:
        print(f"[!] auto-sync error: {e}")


def _sync_with_retry():
    last_err = None
    for attempt in range(1, SYNC_MAX_RETRIES + 1):
        try:
            _sync_once()
            print(f"[*] auto-sync OK (tentative {attempt})")
            return
        except Exception as e:
            last_err = e
            wait = SYNC_RETRY_BACKOFF_SEC * attempt
            print(f"[!] auto-sync tentative {attempt} échouée: {e} — retry dans {wait}s")
            time.sleep(wait)
    print(f"[!] auto-sync échoué après {SYNC_MAX_RETRIES} tentatives: {last_err}")


def _scheduler_loop():
    print(f"[*] scheduler d'ingestion démarré (intervalle={SYNC_INTERVAL_SEC//60} min)")
    # Première passe immédiatement au démarrage
    _sync_with_retry()
    while True:
        time.sleep(SYNC_INTERVAL_SEC)
        _sync_with_retry()


PDF_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
}


@app.get("/api/papers", response_model=List[schemas.PaperResponse])
def get_papers(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    horizon_days: Optional[int] = Query(None),
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    thematic_tags: Optional[List[str]] = Query(None),
    country_tags: Optional[List[str]] = Query(None),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    zone: Optional[str] = Query(None),
    sentiment: Optional[str] = Query(None),
    pair: Optional[str] = Query(None),
    author: Optional[str] = Query(None),
    doi: Optional[str] = Query(None),
    domain: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(models.Paper).options(defer(models.Paper.full_text))

    # Drop bad/future-dated rows: feeds sometimes emit garbage dates (e.g. 2035)
    # because the real date lives in a field the parser missed.
    query = query.filter(models.Paper.published_date <= utcnow())

    if horizon_days:
        cutoff = utcnow() - timedelta(days=int(horizon_days))
        query = query.filter(models.Paper.published_date >= cutoff)
    else:
        if start_date:
            query = query.filter(models.Paper.published_date >= start_date)
        if end_date:
            query = query.filter(models.Paper.published_date <= end_date)

    if source:
        query = query.filter(models.Paper.source.ilike(f"%{source}%"))
    if category:
        names = catalog.sources_in_category(category)
        query = query.filter(models.Paper.source.in_(names)) if names else query.filter(False)
    zone_u = zone.upper() if zone else None
    if sentiment:
        query = query.filter(models.Paper.sentiment_label == sentiment.lower())
    if author:
        query = query.filter(models.Paper.authors.ilike(f"%{author}%"))
    if doi:
        query = query.filter(models.Paper.doi.ilike(f"%{doi}%"))
    if domain:
        query = query.filter(models.Paper.source.ilike(f"%{domain}%"))

    query = query.order_by(desc(models.Paper.published_date))

    # JSON-array tag filtering + recherche plein texte booléenne (Python, SQLite-friendly).
    # Rows are streamed in the same SQL order and the scan stops once skip + limit rows
    # passed the filters (it used to load every paper of the window, 15k rows unfiltered).
    # With a Python-side filter, the scan reads only the columns that filter needs, then
    # loads the full rows of the papers kept (was: every column, 9 JSON decodes per row).
    tree = search_mod.parse(search) if search else None
    pair_n = mcp_mod.norm_pair(pair)
    need = skip + limit if limit > 0 else None
    P = models.Paper
    cols = [P.id, P.source]
    if zone_u:
        cols.append(P.area)
    if thematic_tags:
        cols.append(P.thematic_tags)
    if country_tags:
        cols.append(P.country_tags)
    if pair_n:
        cols.append(P.currency_pairs)
    if tree is not None:
        cols += [P.title, P.abstract, P.summary, P.authors]
    lite = len(cols) > 2
    scan = query.with_entities(*cols) if lite else query
    out = []
    for p in (scan.yield_per(500) if need else scan.all()):
        if zone_u and not mcp_mod._zone_ok(p, zone_u):
            continue
        if thematic_tags and not any(t in (p.thematic_tags or []) for t in thematic_tags):
            continue
        if country_tags and not any(t in (p.country_tags or []) for t in country_tags):
            continue
        if pair_n and pair_n not in (p.currency_pairs or []):
            continue
        if tree is not None and not search_mod.match(tree, search_mod.text_blob(p, with_full_text=False)):
            continue
        out.append(p)
        if need and len(out) >= need:
            break
    out = out[skip:skip + limit]
    if not lite:
        return out
    ids = [r.id for r in out]
    full = {}
    for i in range(0, len(ids), 500):
        for p in (db.query(P).options(defer(P.full_text)).filter(P.id.in_(ids[i:i + 500]))):
            full[p.id] = p
    return [full[i] for i in ids]


@app.get("/api/stats", response_model=schemas.StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    now = utcnow()
    valid = models.Paper.published_date <= now
    total = db.query(func.count(models.Paper.id)).filter(valid).scalar() or 0
    analyzed = (
        db.query(func.count(models.Paper.id))
        .filter(valid)
        .filter(models.Paper.analyzed_at.isnot(None))
        .scalar()
        or 0
    )
    week_cutoff = now - timedelta(days=7)
    last_week = (
        db.query(func.count(models.Paper.id))
        .filter(models.Paper.published_date >= week_cutoff)
        .filter(valid)
        .scalar()
        or 0
    )
    sentiment = {}
    for label, count in (
        db.query(models.Paper.sentiment_label, func.count(models.Paper.id))
        .filter(valid)
        .filter(models.Paper.sentiment_label.isnot(None))
        .group_by(models.Paper.sentiment_label)
        .all()
    ):
        sentiment[label] = count
    sources = {}
    for src, count in (
        db.query(models.Paper.source, func.count(models.Paper.id))
        .filter(valid)
        .group_by(models.Paper.source)
        .all()
    ):
        sources[src or "Unknown"] = count
    return schemas.StatsResponse(
        total=total, analyzed=analyzed, sentiment=sentiment,
        sources=sources, last_week=last_week,
    )





@app.get("/api/compare", response_model=schemas.CompareResponse)
def get_compare(
    days: int = Query(30, ge=1, le=365),
    zones: str = Query("US,EU", description="Zones séparées par des virgules, ex: US,EU"),
    db: Session = Depends(get_db),
):
    """Compare le ton/biais (EmbeddingProp) par source sur une fenêtre de temps,
    filtré par zone monétaire (ex: US et EU)."""
    now = utcnow()
    cutoff = now - timedelta(days=int(days))
    zone_list = [z.strip().upper() for z in zones.split(",") if z.strip()]
    if not zone_list:
        zone_list = ["US", "EU"]

    rows = (
        db.query(models.Paper)
        .options(defer(models.Paper.full_text))
        .filter(models.Paper.published_date >= cutoff)
        .filter(models.Paper.published_date <= now)
        .all()
    )

    def in_zones(p):
        tags = p.country_tags or []
        return any(z in tags for z in zone_list)

    by_source = {}
    for p in rows:
        if not in_zones(p):
            continue
        src = p.source or "Unknown"
        meta = catalog.META.get(src, {})
        g = by_source.setdefault(
            src,
            {
                "source": src,
                "institution": meta.get("institution", src),
                "zone": meta.get("zone", "GLB"),
                "count": 0,
                "analyzed": 0,
                "sentiment_sum": 0.0,
                "positive": 0,
                "negative": 0,
                "neutral": 0,
            },
        )
        g["count"] += 1
        if p.sentiment_score is not None:
            g["analyzed"] += 1
            g["sentiment_sum"] += p.sentiment_score
            lbl = (p.sentiment_label or "neutral").lower()
            if lbl == "positive":
                g["positive"] += 1
            elif lbl == "negative":
                g["negative"] += 1
            else:
                g["neutral"] += 1

    out = []
    for src, g in by_source.items():
        analyzed = g["analyzed"] or 1
        avg = round(g["sentiment_sum"] / analyzed, 4) if g["analyzed"] else 0.0
        net = round((g["positive"] - g["negative"]) / analyzed, 4) if g["analyzed"] else 0.0
        out.append(
            schemas.SourceCompare(
                source=g["source"],
                institution=g["institution"],
                zone=g["zone"],
                count=g["count"],
                analyzed=g["analyzed"],
                avg_sentiment=avg,
                positive=g["positive"],
                negative=g["negative"],
                neutral=g["neutral"],
                net_score=net,
            )
        )
    out.sort(key=lambda x: x.net_score, reverse=True)
    return schemas.CompareResponse(window_days=int(days), zones=zone_list, sources=out)

@app.get("/api/sources", response_model=schemas.SourceCatalogResponse)
def get_sources(db: Session = Depends(get_db)):
    """The provenance map: every desk/institution we aggregate, what kind it is,
    which monetary zone it speaks to, its portal, and how many docs we hold.
    Mirrors DataTradingPro's `_source`/`url` transparency."""
    counts = dict(
        db.query(models.Paper.source, func.count(models.Paper.id))
        .group_by(models.Paper.source).all()
    )
    items = [
        schemas.SourceItem(
            name=s["name"], institution=s["institution"], domain=s["domain"],
            kind=s["kind"], category=s["category"], zone=s["zone"],
            portal=s["portal"], feed=s["feed"], count=counts.get(s["name"], 0),
        )
        for s in catalog.CATALOG
    ]
    return schemas.SourceCatalogResponse(
        categories=catalog.CATEGORIES, zones=catalog.ZONES, sources=items,
    )


@app.get("/healthz")
def healthz():
    """Sonde légère (< 1 ms, sans scan SQLite) pour l'orchestrateur."""
    return {"ok": True}


@app.get("/api/health", response_model=schemas.HealthResponse)
def get_health(db: Session = Depends(get_db)):
    """Indicateur de santé des sources : date du dernier article, statut
    (healthy / warning / error selon la cadence de la source, portal, retired)
    et, en cas de problème, où regarder (`fix`). Voir backend/sourcehealth.py."""
    from . import sourcehealth
    rows = sourcehealth.rows(db, utcnow())
    keep = ("name", "kind", "zone", "last_published", "days_since_last", "status", "total_docs",
            "last_error", "fix", "note")
    sources_health = [schemas.SourceHealth(**{k: r[k] for k in keep}) for r in rows]
    n_err = sum(r["status"] == "error" for r in rows)
    n_warn = sum(r["status"] == "warning" for r in rows)
    overall = "error" if n_err else "degraded" if n_warn else "healthy"
    briefs = articlebriefs.safe_health(db)
    if briefs["status"] == "error" and overall == "healthy":
        overall = "degraded"
    return schemas.HealthResponse(overall=overall, sources=sources_health, article_briefs=briefs)


@app.get("/api/central-banks", response_model=schemas.CentralBankResponse)
def get_central_banks(
    days: int = Query(30, ge=1, le=365),
    per_zone: int = Query(6, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """Recent central-bank output grouped by monetary zone (press releases,
    speeches, publications). Powers the Central Banks view."""
    now = utcnow()
    cutoff = now - timedelta(days=days)
    cb_sources = catalog.sources_in_category("central_bank")
    rows = (
        db.query(models.Paper)
        .options(defer(models.Paper.full_text))
        .filter(models.Paper.source.in_(cb_sources))
        .filter(models.Paper.published_date <= now)
        .filter(models.Paper.published_date >= cutoff)
        .order_by(desc(models.Paper.published_date))
        .all()
    )
    by_zone = {}
    for p in rows:
        by_zone.setdefault(catalog.zone_of(p.source), []).append(p)

    zones_out = []
    for code in catalog.ZONE_ORDER:
        meta = catalog.ZONES.get(code)
        if not meta:
            continue
        # only emit zones that actually host central-bank sources
        zone_srcs = [s for s in catalog.CATALOG
                     if s["zone"] == code and s["category"] == "central_bank"]
        if not zone_srcs:
            continue
        papers = by_zone.get(code, [])
        scored = [p for p in papers if p.sentiment_score is not None]
        net = round(sum(p.sentiment_score for p in scored) / len(scored), 4) if scored else None
        latest = [
            schemas.CBItem(
                id=p.id, title=p.title, source=p.source,
                published_date=p.published_date,
                sentiment_label=p.sentiment_label, sentiment_score=p.sentiment_score,
                source_url=p.source_url, pdf_url=p.pdf_url,
            )
            for p in papers[:per_zone]
        ]
        zones_out.append(schemas.CBZone(
            zone=code, label=meta["label"], ccy=meta["ccy"], flag=meta["flag"],
            authority=meta["authority"], count=len(papers), net_score=net,
            institutions=sorted({s["institution"] for s in zone_srcs}),
            latest=latest,
        ))
    return schemas.CentralBankResponse(window_days=days, zones=zones_out)


@app.get("/api/by-institution", response_model=schemas.ByInstitutionResponse)
def get_by_institution(
    category: str = Query(..., description="commercial_bank | fund | ..."),
    days: int = Query(180, ge=1, le=730),
    per: int = Query(8, ge=1, le=40),
    db: Session = Depends(get_db),
):
    """Recent articles for a category, grouped by institution and sorted by
    publication date. Powers the Banks and Funds column views."""
    now = utcnow()
    cutoff = now - timedelta(days=days)
    cat_sources = catalog.sources_in_category(category)
    rows = (
        db.query(models.Paper)
        .options(defer(models.Paper.full_text))
        .filter(models.Paper.source.in_(cat_sources))
        .filter(models.Paper.published_date <= now)
        .filter(models.Paper.published_date >= cutoff)
        .order_by(desc(models.Paper.published_date))
        .all()
    )
    # group by institution (one institution may span several sources)
    groups = {}
    for p in rows:
        meta = catalog.META.get(p.source, {})
        inst = meta.get("institution", p.source)
        groups.setdefault(inst, []).append(p)

    out = []
    for inst, papers in groups.items():
        meta = catalog.META.get(papers[0].source, {})
        scored = [p for p in papers if p.sentiment_score is not None]
        net = round(sum(p.sentiment_score for p in scored) / len(scored), 4) if scored else None
        latest = [
            schemas.CBItem(
                id=p.id, title=p.title, source=p.source,
                published_date=p.published_date,
                sentiment_label=p.sentiment_label, sentiment_score=p.sentiment_score,
                source_url=p.source_url, pdf_url=p.pdf_url,
            )
            for p in papers[:per]
        ]
        out.append(schemas.InstitutionGroup(
            institution=inst, zone=meta.get("zone", "GLB"),
            kind=meta.get("kind", "portal"), portal=meta.get("portal"),
            count=len(papers), net_score=net, latest=latest,
        ))
    out.sort(key=lambda g: g.count, reverse=True)
    return schemas.ByInstitutionResponse(
        window_days=days, category=category,
        label=catalog.CATEGORIES.get(category, category), groups=out,
    )


@app.get("/api/quant/meta")
def quant_meta():
    """Presets for the quant research center: arXiv categories, asset classes,
    strategies — drive the chips/filters."""
    return {
        "categories": quant.CATEGORIES,
        "assets": list(quant.ASSETS.keys()),
        "strategies": list(quant.STRATEGIES.keys()),
    }


@app.get("/api/quant/search")
def quant_search(
    q: str = Query("", description="free text"),
    cats: Optional[List[str]] = Query(None),
    assets: Optional[List[str]] = Query(None),
    strategies: Optional[List[str]] = Query(None),
    sort: str = Query("submittedDate", description="submittedDate | relevance"),
    limit: int = Query(40, ge=1, le=100),
):
    """Search academic databases (arXiv q-fin) for quant/algo trading papers by
    asset and strategy. Defaults to recent Trading & Microstructure papers."""
    if not (q or assets or strategies):
        cats = cats or ["q-fin.TR"]  # sensible default feed: newest microstructure/trading
    papers = quant.search(q=q, cats=cats, assets=assets, strategies=strategies,
                          max_results=limit, sort=sort)
    return {"count": len(papers), "query": quant.build_query(q, cats, assets, strategies),
            "papers": papers}


def _pdf_response(upstream, url: str, filename: str):
    """Relay a third-party PDF. Anything else (an HTML page) is not served under this
    origin, where its scripts could read the API: the browser is sent to its own address."""
    ctype = upstream.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if ctype not in ("", "application/pdf", "application/x-pdf", "application/octet-stream", "binary/octet-stream"):
        upstream.close()
        return RedirectResponse(upstream.url or url, status_code=302)
    return StreamingResponse(
        upstream.iter_content(chunk_size=8192),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
        background=BackgroundTask(upstream.close),
    )


@app.get("/api/quant/pdf")
def quant_pdf(url: str = Query(...)):
    """Proxy an arXiv PDF so it can be embedded inline (arXiv blocks framing).
    Restricted to arxiv.org to avoid an open proxy."""
    parsed = urlparse(url or "")
    if (
        parsed.scheme not in ("http", "https")
        or (parsed.hostname or "").lower() not in ("arxiv.org", "export.arxiv.org")
        or not parsed.path.startswith("/pdf/")
    ):
        raise HTTPException(status_code=400, detail="Only arxiv.org PDFs allowed")
    try:
        upstream = netguard.safe_get(url, stream=True, headers=PDF_HEADERS, timeout=30)
        final_host = (urlparse(upstream.url or url).hostname or "").lower()
        if final_host not in ("arxiv.org", "export.arxiv.org"):
            upstream.close()
            raise HTTPException(status_code=400, detail="Redirect outside arxiv.org refused")
        upstream.raise_for_status()
        return _pdf_response(upstream, url, "paper.pdf")
    except netguard.UnsafeURL as e:
        raise HTTPException(status_code=400, detail=f"URL refused: {e}")
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch PDF: {e}")


@app.get("/api/transactions", response_model=schemas.TransactionsResponse)
def get_transactions(
    days: int = Query(120, ge=1, le=730),
    limit: int = Query(150, ge=1, le=400),
    category: Optional[str] = Query(None, description="commercial_bank | fund"),
    pair: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Published FX calls extracted from bank/fund research: institution, pair,
    directional bias and the note's thesis. No fabricated entry/TP/SL — those
    are a licensed trade-rec product."""
    now = utcnow()
    cutoff = now - timedelta(days=days)
    cats = [category] if category else ["commercial_bank", "fund"]
    src_names = [s for c in cats for s in catalog.sources_in_category(c)]
    rows = (
        db.query(models.Paper)
        .options(defer(models.Paper.full_text))
        .filter(models.Paper.source.in_(src_names))
        .filter(models.Paper.published_date <= now)
        .filter(models.Paper.published_date >= cutoff)
        .order_by(desc(models.Paper.published_date))
        .all()
    )
    calls = []
    for p in rows:
        meta = catalog.META.get(p.source, {})
        for call in fxcalls.extract_calls(p):
            if pair and call["pair"] != pair:
                continue
            calls.append(schemas.FxCall(
                paper_id=p.id, institution=meta.get("institution", p.source),
                source=p.source, category=meta.get("category", "commercial_bank"),
                zone=meta.get("zone", "GLB"), date=p.published_date,
                pair=call["pair"], bias=call["bias"], score=p.sentiment_score,
                thesis=p.title, url=p.source_url or p.pdf_url,
            ))
            if len(calls) >= limit:
                break
        if len(calls) >= limit:
            break
    return schemas.TransactionsResponse(window_days=days, count=len(calls), calls=calls)


# Region tag -> currency bloc shown on the cockpit board.
CURRENCY_BLOCS = mcp_mod.CURRENCY_BLOCS


@app.get("/api/board", response_model=schemas.BoardResponse)
def get_board(
    days: int = Query(7, ge=1, le=365),
    lookback_days: int = Query(90, ge=14, le=365),
    db: Session = Depends(get_db),
):
    """Weighted EmbeddingProp news sentiment per currency bloc over the window."""
    ind = mcp_mod.build_market_sentiment(db, days=days, lookback_days=lookback_days)
    region_map = dict(CURRENCY_BLOCS)
    blocs = [
        schemas.BlocSentiment(
            bloc=z["zone"],
            region=region_map.get(z["zone"], z["zone"]),
            score=z["raw_score"],
            count=z["doc_count"],
            positive=z["positive_count"],
            negative=z["negative_count"],
            neutral=z["neutral_count"],
        )
        for z in ind["zones"]
    ]
    return schemas.BoardResponse(window_days=days, blocs=blocs)


@app.get("/api/market-sentiment")
def get_market_sentiment(
    days: int = Query(7, ge=1, le=90),
    lookback_days: int = Query(90, ge=14, le=365),
    half_life_hours: float = Query(72.0, ge=6.0, le=360.0),
    db: Session = Depends(get_db),
):
    """Normalized 0-100 Market Sentiment Indicator with historical percentile & z-score."""
    return mcp_mod.build_market_sentiment(
        db, days=days, lookback_days=lookback_days, half_life_hours=half_life_hours
    )


@app.get("/api/semantic-search")
def get_semantic_search(
    q: str = Query(..., min_length=2),
    track: str = Query("news", pattern="^(news|papers)$"),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """Hybrid 256d int8 dense + BM25 search over Market News or Quant Papers."""
    return mcp_mod.mcp_semantic_search(q=q, track=track, limit=limit, db=db)


@app.get("/api/quant-taxonomy")
def get_quant_taxonomy(
    days: int = Query(30, ge=1, le=365),
    family: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Research papers grouped by quantitative strategy families and concepts."""
    return mcp_mod.mcp_quant_taxonomy(days=days, family=family, limit=limit, db=db)


# --- Macro event calendar: ForexFactory weekly feed (backend/events.py) ---
@app.get("/api/events", response_model=List[schemas.MacroEvent])
def get_events(limit: int = Query(12, ge=1, le=40), db: Session = Depends(get_db)):
    rows, _err = events_mod.upcoming(limit=limit)
    # only the two JSON columns the count needs (was every column of 3 weeks of papers)
    recent = (db.query(models.Paper.area, models.Paper.thematic_tags)
              .filter(models.Paper.published_date >= utcnow() - timedelta(days=21))
              .filter(models.Paper.published_date <= utcnow()).all()) if rows else []
    out = []
    for e in rows:
        related = sum(1 for p in recent if e["bloc"] in (p.area or []) and e["theme"] in (p.thematic_tags or []))
        out.append(schemas.MacroEvent(id=e.get("id"), date=e["date"], days_until=e["days_until"], name=e["name"],
                                      bloc=e["bloc"], region=e["region"], importance=e["importance"],
                                      theme=e["theme"], related_count=related))
    return out


# --- Macro facts quoted in articles (backend/macrofacts.py, axis D2) ---
@app.get("/api/macro/facts")
def get_macro_facts(
    zone: Optional[str] = Query(None, description="USD EUR GBP JPY… (same codes as /api/transactions)"),
    indicator: Optional[str] = Query(None, description="one of macrofacts.INDICATORS"),
    kind: Optional[str] = Query(None, pattern="^(actual|forecast|consensus|previous|decision)$"),
    geo: Optional[str] = Query(None, description="US EA DE FR ES IT UK JP JP-TKY…"),
    days: int = Query(30, ge=1, le=730),
    paper_id: Optional[str] = None,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """Numbers quoted in the articles: each fact carries its exact quote."""
    if indicator and indicator not in macrofacts.INDICATORS:
        raise HTTPException(status_code=422, detail=f"unknown indicator; one of {sorted(macrofacts.INDICATORS)}")
    facts = macrofacts.query_facts(db, zone=zone, indicator=indicator, kind=kind, geo=geo, days=days,
                                   paper_id=paper_id, limit=limit)
    return {"window_days": days, "count": len(facts), "indicators": macrofacts.INDICATORS,
            "rule": "quote is an exact excerpt of the article and contains value; nothing is derived",
            "facts": facts}


@app.get("/api/macro/board")
def get_macro_board(
    days: int = Query(14, ge=1, le=365),
    zones: Optional[str] = Query(None, description="comma-separated, e.g. USD,EUR,GBP,JPY"),
    db: Session = Depends(get_db),
):
    """Per zone / geo / indicator: last actual, consensus, surprise, forecasts
    (median and dispersion). Method documented in the response."""
    zs = [z.strip() for z in zones.split(",") if z.strip()] if zones else None
    return macrofacts.build_board(db, days=days, zones=zs)


# --- Article sheets (backend/articlebriefs.py): same body as /mcp/article_briefs ---
@app.get("/api/briefs")
def get_briefs(f: dict = Depends(mcp_mod._briefs_params), db: Session = Depends(get_db)):
    """Groups of articles reporting the same thing, sorted by importance then date, with exact quotes,
    desks' consensus per asset and the desks / tone gap."""
    return articlebriefs.aggregate(db, **f)


@app.post("/api/digest", response_model=schemas.DigestResponse)
def build_digest(req: schemas.DigestRequest, db: Session = Depends(get_db)):
    """Net sentiment summary over a set of paper ids (the user's watchlist)."""
    papers = (
        db.query(models.Paper)
        .options(defer(models.Paper.full_text))
        .filter(models.Paper.id.in_(req.ids))
        .all()
        if req.ids else []
    )
    scored = [p for p in papers if p.sentiment_score is not None]
    net = round(sum(p.sentiment_score for p in scored) / len(scored), 4) if scored else 0.0
    label = "bullish" if net > 0.03 else "bearish" if net < -0.03 else "neutral"

    bloc_acc = {}
    for p in scored:
        for code, region in CURRENCY_BLOCS:
            if region in (p.country_tags or []):
                bloc_acc.setdefault(code, []).append(p.sentiment_score)
    by_bloc = [
        schemas.DigestBloc(bloc=c, score=round(sum(v) / len(v), 4), count=len(v))
        for c, v in bloc_acc.items()
    ]
    by_bloc.sort(key=lambda x: x.score)

    def brief(p):
        return {"id": p.id, "title": p.title, "source": p.source,
                "score": p.sentiment_score, "label": p.sentiment_label}
    ranked = sorted(scored, key=lambda p: p.sentiment_score, reverse=True)
    return schemas.DigestResponse(
        count=len(papers), analyzed=len(scored), net_score=net, net_label=label,
        positive=sum(1 for p in scored if p.sentiment_label == "positive"),
        negative=sum(1 for p in scored if p.sentiment_label == "negative"),
        neutral=sum(1 for p in scored if p.sentiment_label == "neutral"),
        by_bloc=by_bloc,
        top_bullish=[brief(p) for p in ranked[:3]],
        top_bearish=[brief(p) for p in ranked[-3:][::-1]],
        generated_at=utcnow(),
    )


@app.post("/api/watchlist")
def save_watchlist(req: schemas.DigestRequest):
    """Persist the watchlist ids server-side so the digest cron can email them."""
    import json
    base_dir = os.path.dirname(os.path.dirname(__file__))
    path = os.path.join(base_dir, "watchlist.json")
    payload = json.dumps({"ids": req.ids[:5000], "updated_at": utcnow().isoformat() + "Z"})
    fd, tmp_path = tempfile.mkstemp(dir=base_dir, prefix=".watchlist.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return {"saved": len(req.ids)}


@app.get("/api/papers/{paper_id}", response_model=schemas.PaperResponse)
def get_paper(paper_id: str, db: Session = Depends(get_db)):
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return paper


class ThesisUpdate(BaseModel):
    thesis: Optional[str] = None
    thesis_tags: List[str] = []


@app.patch("/api/papers/{paper_id}/thesis", response_model=schemas.PaperResponse)
def set_paper_thesis(paper_id: str, req: ThesisUpdate, db: Session = Depends(get_db)):
    """Attach (or detach) a paper from a macro research thesis of the hub."""
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    paper.thesis = req.thesis
    paper.thesis_tags = req.thesis_tags or []
    db.commit()
    db.refresh(paper)
    return paper


@app.get("/api/news/zones")
def get_news_zones(hours: float = Query(48, gt=0, le=24 * 7), db: Session = Depends(get_db)):
    """Direction of each currency in the news, with its error (backend/newsengine.py)."""
    return respcache.reply(f"zones:{hours}", lambda: newsengine.zone_board(db, hours=hours))


@app.get("/api/news/pulse")
def get_news_pulse(days: float = Query(14, gt=0, le=45), db: Session = Depends(get_db)):
    """Net of the last 24 hours, hour by hour, against its own past; extremes beyond 2 standard deviations."""
    return respcache.reply(f"pulse:{days}", lambda: newsengine.pulse(db, days=days))


@app.get("/api/news/drivers")
def get_news_drivers(hours: float = Query(48, gt=0, le=24 * 7), db: Session = Depends(get_db)):
    """Drivers of the news: heat, direction of the driver, stories (backend/drivers.py)."""
    from . import drivers
    return respcache.reply(f"drivers:{hours}", lambda: drivers.board(db, hours=hours))


@app.get("/api/news/engine")
def get_news_engine(days: float = Query(7, gt=0, le=30), db: Session = Depends(get_db)):
    """What was read and scored, score-tone errors, measures of the model."""
    return newsengine.health(db, days=days)


@app.get("/api/papers/{paper_id}/neighbours")
def get_neighbours(paper_id: str, k: int = Query(6, ge=1, le=20), db: Session = Depends(get_db)):
    """Closest articles in the Qwen space and in ours."""
    return {"articles": newsengine.neighbours(db, paper_id, k=k)}


class NewsLabelIn(BaseModel):
    importance: Optional[float] = Field(None, ge=0, le=100)
    theme: Optional[str] = None
    risk: Optional[int] = Field(None, ge=-1, le=1)
    fx: Dict[str, int] = {}


@app.post("/api/papers/{paper_id}/label")
def post_label(paper_id: str, req: NewsLabelIn, db: Session = Depends(get_db)):
    """A correction by the reader: kept apart from the reading, used by the next training (weight 5)."""
    if db.get(models.Paper, paper_id) is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    if req.theme is not None and req.theme not in newsengine.get_model().themes:
        raise HTTPException(status_code=422, detail="unknown theme")
    if any(c not in newsengine.CCY_NAME or v not in (-1, 0, 1) for c, v in req.fx.items()):
        raise HTTPException(status_code=422, detail="fx: {devise: -1 | 0 | 1}")
    row = db.get(models.NewsLabel, paper_id) or models.NewsLabel(paper_id=paper_id, fx={})
    for k in ("importance", "theme", "risk"):
        if getattr(req, k) is not None:
            setattr(row, k, getattr(req, k))
    row.fx = {**(row.fx or {}), **req.fx}
    row.updated_at = utcnow()
    db.add(row)
    db.commit()
    return {"paper_id": paper_id, "importance": row.importance, "theme": row.theme, "risk": row.risk, "fx": row.fx,
            "labels": db.query(models.NewsLabel).count()}


@app.post("/api/papers/{paper_id}/analyze", response_model=schemas.PaperResponse)
def analyze_one(
    paper_id: str,
    use_llm: bool = Query(False),
    db: Session = Depends(get_db),
):
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    analysis.analyze_paper(paper, use_llm=use_llm)
    db.commit()
    db.refresh(paper)
    return paper


@app.post("/api/analyze")
def analyze_recent_endpoint(
    background_tasks: BackgroundTasks,
    days: int = Query(30, ge=1, le=90),
    use_llm: bool = Query(False),
):
    """Kick off analysis of recent unanalyzed papers in the background."""
    def _job(days: int, use_llm: bool):
        db = SessionLocal()
        try:
            analysis.analyze_recent(db, days=days, use_llm=use_llm)
        finally:
            db.close()

    background_tasks.add_task(_job, days, use_llm)
    return {"status": "started", "scope_days": days, "use_llm": use_llm}


@app.get("/api/ingest/status")
def ingest_status_endpoint():
    """Return whether ingestion or batch analysis is currently running plus last run metadata."""
    return {
        "running": ingest_mod.is_running() or analysis.is_batch_running(),
        "ingest_running": ingest_mod.is_running(),
        "analyze_running": analysis.is_batch_running(),
        "last": ingest_mod.last_status(),
    }


@app.post("/api/ingest")
def trigger_ingest_endpoint(
    background_tasks: BackgroundTasks,
    analyze: bool = Query(True),
):
    """Trigger RSS + scrape ingestion in the background when the user clicks SYNC."""
    if ingest_mod.is_running():
        return {"status": "already_running"}

    def _job():
        ingest_mod.run(do_analyze=analyze, days=30)

    background_tasks.add_task(_job)
    return {"status": "started"}


@app.get("/api/papers/{paper_id}/report")
def paper_report(paper_id: str, lang: str = Query("fr", description="Report language: fr | en | es"), db: Session = Depends(get_db)):
    """Generate a PDF 'compte rendu' for the paper (sentiment + summary)."""
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    if not paper.analyzed_at:
        analysis.analyze_paper(paper)
        db.commit()
        db.refresh(paper)
    pdf_bytes = reports.build_report(paper, lang=lang)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="report-{paper.id[:8]}.pdf"'},
    )


@app.get("/api/papers/{paper_id}/pdfinfo")
def paper_pdfinfo(paper_id: str, db: Session = Depends(get_db)):
    """Whether a full-article PDF is available (resolving + caching the link)."""
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    url = pdfscrape.resolve(paper)
    if url and not paper.pdf_url:          # cache discovered link for next time
        paper.pdf_url = url
        db.commit()
    return {"pdf": bool(url), "url": url}


@app.get("/api/papers/{paper_id}/pdf")
def paper_pdf(paper_id: str, db: Session = Depends(get_db)):
    """Proxy the bank's full-article PDF (resolving the link if needed)."""
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    url = pdfscrape.resolve(paper)
    if not url:
        raise HTTPException(status_code=404, detail="No PDF available")
    if not paper.pdf_url:
        paper.pdf_url = url
        db.commit()
    try:
        upstream = netguard.safe_get(url, stream=True, headers=PDF_HEADERS, timeout=30)
        upstream.raise_for_status()
        return _pdf_response(upstream, url, f"{paper.id[:8]}.pdf")
    except netguard.UnsafeURL as e:
        raise HTTPException(status_code=400, detail=f"URL refused: {e}")
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch PDF: {e}")


@app.get("/api/papers/{paper_id}/download")
def download_paper(paper_id: str, db: Session = Depends(get_db)):
    paper = db.query(models.Paper).filter(models.Paper.id == paper_id).first()
    if not paper or not paper.pdf_url:
        raise HTTPException(status_code=404, detail="Paper PDF not found")
    try:
        upstream = netguard.safe_get(paper.pdf_url, stream=True, headers=PDF_HEADERS, timeout=30)
        upstream.raise_for_status()
        return _pdf_response(upstream, paper.pdf_url, f"{paper.id[:8]}.pdf")
    except netguard.UnsafeURL as e:
        raise HTTPException(status_code=400, detail=f"URL refused: {e}")
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch PDF: {e}")
