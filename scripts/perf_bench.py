"""Reproducible speed bench of the Research Platform (API + MCP, search, catalogue, ingestion).

Never touches the served instance: it runs against a COPY of the database and a
server started on a free port (not 8001 / 3001).

    PY=/opt/anaconda3/bin/python3
    # 1. frozen snapshot of the live database (sqlite online backup, safe under WAL)
    $PY scripts/perf_bench.py snapshot --out bench_data/bench.db
    # 2. a server on a copy of it (another port), then the route timings
    RP_DB_PATH=$PWD/bench_data/run.db RP_INDEX_DIR=$PWD/bench_data/index \
        $PY -m uvicorn backend.main:app --port 8091
    $PY scripts/perf_bench.py routes --base http://127.0.0.1:8091 --dump bench_data/out_after --json bench_data/routes_after.json
    # 3. same responses as another build (ids, order, format)?
    $PY scripts/perf_bench.py compare bench_data/out_before bench_data/out_after
    # 4. in-process timings (catalogue, searches, sentiment, ingestion of a fixed batch)
    $PY scripts/perf_bench.py record-feeds            # once: RSS bodies -> bench_data/feeds/
    $PY scripts/perf_bench.py inproc --db bench_data/bench.db --json bench_data/inproc_after.json

`bench_data/` is git-ignored. Timings: `cold` = first call after the server
started, `warm` = median of the next `--repeat` calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH = os.path.join(ROOT, "bench_data")

# (name, path). The orchestrator's calls first (orchestrator/bridges/research.py), then the
# web UI's page load (frontend/app.js refreshAll), then typical searches.
ROUTES = [
    ("orch.get_stats", "/mcp/get_stats?horizon_days=1"),
    ("orch.platform_health", "/mcp/platform_health"),
    ("orch.top_papers", "/mcp/papers_search?horizon_days=1&sort=impact&limit=15"),
    ("orch.latest", "/mcp/papers_search?horizon_days=2&sort=date&limit=10"),
    ("orch.institutional", "/mcp/papers_search?horizon_days=3&sort=date&limit=15"
                           "&categories=central_bank&categories=multilateral&categories=academic"),
    ("orch.get_board", "/mcp/get_board?days=7"),
    ("orch.get_events", "/mcp/get_events?limit=10"),
    ("orch.quant_search(net)", "/mcp/quant_search?sort=date&limit=10"),
    ("orch.articles_catalog", "/mcp/articles_catalog?hours=24&collapse=false&format=json"),
    ("orch.articles_catalog.csv", "/mcp/articles_catalog?hours=24&collapse=false&format=csv"),
    ("mcp.catalog_168h", "/mcp/articles_catalog?hours=168&format=json"),
    ("mcp.search_bool", "/mcp/search_by_keywords?q=" + urllib.parse.quote('inflation AND (ECB OR Fed)')
                        + "&horizon_days=90&limit=50"),
    ("mcp.search_phrase", "/mcp/papers_search?q=" + urllib.parse.quote('"rate cut" -crypto')
                          + "&horizon_days=365&limit=200"),
    ("mcp.search_zone", "/mcp/papers_search?zone=JPY&horizon_days=30&limit=100"),
    ("mcp.search_pair", "/mcp/papers_search?pair=EURUSD&horizon_days=90&limit=100"),
    ("mcp.by_asset", "/mcp/papers_by_asset?asset=FX&horizon_days=14&limit=100"),
    ("mcp.article_briefs", "/mcp/article_briefs?hours=24"),
    ("mcp.macro_board", "/mcp/macro_board?days=14"),
    ("mcp.fx_calls", "/mcp/fx_calls?days=120"),
    ("mcp.market_sentiment", "/mcp/market_sentiment?days=7"),
    ("web.papers", "/api/papers?horizon_days=7&limit=200"),
    ("web.papers_all", "/api/papers?limit=200"),
    ("web.papers_search", "/api/papers?search=inflation&limit=200"),
    ("web.papers_search_bool", "/api/papers?search=" + urllib.parse.quote("ECB AND inflation")
                               + "&horizon_days=30&limit=200"),
    ("web.papers_region", "/api/papers?country_tags=Japan&limit=200"),
    ("web.market_sentiment", "/api/market-sentiment?days=7&lookback_days=90"),
    ("web.board", "/api/board?days=7"),
    ("web.stats", "/api/stats"),
    ("web.sources", "/api/sources"),
    ("web.events", "/api/events"),
    ("web.health", "/api/health"),
]

# keys whose value moves with the clock, not with the data
VOLATILE = {"now_utc", "as_of_utc", "embed_seconds", "generated_at", "checked_at", "age_seconds",
            "age_minutes", "age_hours", "days_until", "seconds_ago", "server_time"}
NETWORK = {"orch.quant_search(net)"}


def _get(url: str, gzip: bool = False):
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"} if gzip else {})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as r:
        body = r.read()
        enc = r.headers.get("Content-Encoding")
        ctype = r.headers.get("Content-Type", "")
    dt = time.perf_counter() - t
    raw_len = len(body)
    if enc == "gzip":
        import gzip as gz
        body = gz.decompress(body)
    return dt, body, ctype, raw_len


def _norm(o):
    if isinstance(o, dict):
        return {k: _norm(v) for k, v in o.items() if k not in VOLATILE}
    if isinstance(o, list):
        return [_norm(v) for v in o]
    return o


def cmd_routes(a):
    out = {}
    if a.dump:
        os.makedirs(a.dump, exist_ok=True)
    for name, path in ROUTES:
        if a.only and a.only not in name:
            continue
        url = a.base.rstrip("/") + path
        try:
            cold, body, ctype, wire = _get(url, gzip=a.gzip)
            warm = [_get(url, gzip=a.gzip)[0] for _ in range(a.repeat)] or [cold]
        except Exception as e:                               # noqa: BLE001
            print(f"{name:28s} ERROR {e}")
            out[name] = {"error": str(e)}
            continue
        out[name] = {"cold_ms": round(cold * 1000, 1), "warm_ms": round(statistics.median(warm) * 1000, 1),
                     "bytes": len(body), "wire_bytes": wire}
        print(f"{name:28s} cold {cold * 1000:8.1f} ms   warm {statistics.median(warm) * 1000:8.1f} ms"
              f"   {len(body) / 1024:7.1f} KiB (wire {wire / 1024:7.1f})")
        if a.dump:
            fn = os.path.join(a.dump, name.replace("/", "_") + (".csv" if "csv" in ctype else ".json"))
            with open(fn, "wb") as f:
                if "json" in ctype:
                    f.write(json.dumps(_norm(json.loads(body)), sort_keys=True, indent=1).encode())
                else:
                    f.write(body)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)


def cmd_ab(a):
    """Before / after on two live servers, calls alternated route by route (the machine's
    load drifts the same way for both). Writes {route: {before: {...}, after: {...}}}."""
    out = {}
    for name, path in ROUTES:
        if a.only and a.only not in name:
            continue
        res = {}
        try:
            for side, base in (("before", a.before), ("after", a.after)):
                res[side] = {"cold": _get(base.rstrip("/") + path)[0]}   # first call of this run
            ts = {"before": [], "after": []}
            heavy = "168h" in name
            for _ in range(max(1, a.repeat // 3) if heavy else a.repeat):
                for side, base in (("before", a.before), ("after", a.after)):
                    ts[side].append(_get(base.rstrip("/") + path)[0])
        except Exception as e:                                       # noqa: BLE001
            print(f"{name:28s} ERROR {e}")
            continue
        out[name] = {s: {"cold_ms": round(res[s]["cold"] * 1000, 1),
                         "warm_ms": round(statistics.median(ts[s]) * 1000, 1)} for s in ts}
        b, f = out[name]["before"]["warm_ms"], out[name]["after"]["warm_ms"]
        print(f"{name:28s} before {b:9.1f} ms   after {f:9.1f} ms   x{b / f:.1f}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(out, fh, indent=1)


def _ids(o):
    """Ordered list of ids / refs in a response (search results must keep them)."""
    seq = []
    def walk(x):
        if isinstance(x, dict):
            for k in ("id", "ref", "paper_id"):
                if k in x and isinstance(x[k], str):
                    seq.append(x[k])
                    break
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(o)
    return seq


def cmd_compare(a):
    bad = 0
    files = sorted(os.listdir(a.a))
    if not files:
        print(f"nothing to compare in {a.a}")
        return 1
    for fn in files:
        pa, pb = os.path.join(a.a, fn), os.path.join(a.b, fn)
        if not os.path.exists(pb):
            print(f"MISSING  {fn}")
            bad += 1
            continue
        ba, bb = open(pa, "rb").read(), open(pb, "rb").read()
        if ba == bb:
            print(f"same     {fn}")
            continue
        if fn.endswith(".json"):
            ja, jb = json.loads(ba), json.loads(bb)
            same_ids = _ids(ja) == _ids(jb)
            print(f"DIFF     {fn}  (ids/order {'same' if same_ids else 'DIFFERENT'})")
            _show_first_diff(ja, jb)
        else:
            print(f"DIFF     {fn}")
        if not any(n in fn for n in NETWORK):
            bad += 1
    print(f"OK: {len(files)} responses identical" if not bad else f"{bad} file(s) differ")
    return 1 if bad else 0


def _show_first_diff(x, y, path="$"):
    if type(x) is not type(y):
        print(f"   {path}: {str(x)[:120]!r} != {str(y)[:120]!r}")
        return True
    if isinstance(x, dict):
        for k in sorted(set(x) | set(y)):
            if x.get(k) != y.get(k):
                return _show_first_diff(x.get(k), y.get(k), f"{path}.{k}")
    elif isinstance(x, list):
        if len(x) != len(y):
            print(f"   {path}: len {len(x)} != {len(y)}")
        for i, (u, v) in enumerate(zip(x, y)):
            if u != v:
                return _show_first_diff(u, v, f"{path}[{i}]")
    elif x != y:
        print(f"   {path}: {str(x)[:120]!r} != {str(y)[:120]!r}")
        return True
    return False


def cmd_snapshot(a):
    src = a.src or os.path.join(ROOT, "research.db")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    s, d = sqlite3.connect(src), sqlite3.connect(a.out)
    s.backup(d)
    s.close()
    d.close()
    print(f"snapshot {src} -> {a.out} ({os.path.getsize(a.out) / 1e6:.1f} MB)")


def cmd_record_feeds(a):
    """Fetch every RSS source once and keep the raw bodies: the fixed ingestion batch."""
    sys.path.insert(0, ROOT)
    import requests
    from concurrent.futures import ThreadPoolExecutor
    from backend import sources as catalog
    from scripts import ingest
    d = os.path.join(BENCH, "feeds")
    os.makedirs(d, exist_ok=True)
    items = list(catalog.rss_sources().items())

    def one(it):
        name, url = it
        try:
            r = requests.get(url, headers=ingest.get_headers(), timeout=22)
            if r.status_code == 200 and r.content:
                fn = hashlib.sha1(name.encode()).hexdigest()[:12] + ".xml"
                with open(os.path.join(d, fn), "wb") as f:
                    f.write(r.content)
                return name, fn
        except Exception:                                    # noqa: BLE001
            pass
        return name, None

    with ThreadPoolExecutor(12) as pool:
        got = dict(pool.map(one, items))
    with open(os.path.join(d, "index.json"), "w") as f:
        json.dump({k: v for k, v in got.items() if v}, f, indent=1)
    print(f"recorded {sum(1 for v in got.values() if v)}/{len(items)} feeds in {d}")


def _timeit(fn, n=3):
    ts = []
    r = None
    for _ in range(n):
        t = time.perf_counter()
        r = fn()
        ts.append(time.perf_counter() - t)
    return ts, r


def cmd_inproc(a):
    """In-process timings on a temporary copy of the snapshot."""
    tmp = tempfile.mkdtemp(prefix="rp_bench_")
    db_path = os.path.join(tmp, "bench.db")
    shutil.copy(a.db, db_path)
    os.environ["RP_DB_PATH"] = db_path
    os.environ.setdefault("RP_INDEX_DIR", os.path.join(tmp, "index"))
    sys.path.insert(0, ROOT)
    from datetime import datetime
    from backend.database import SessionLocal
    from backend import artcatalog, mcp
    res = {}

    def rec(name, ts):
        res[name] = {"first_ms": round(ts[0] * 1000, 1), "median_ms": round(statistics.median(ts) * 1000, 1)}
        print(f"{name:34s} first {ts[0] * 1000:8.1f} ms   median {statistics.median(ts) * 1000:8.1f} ms")

    db = SessionLocal()
    end = datetime.fromisoformat(a.end) if a.end else None
    for h in (24, 168):
        ts, _ = _timeit(lambda _h=h: artcatalog.build(db, hours=_h, end=end), 3)
        rec(f"catalog.build {h}h", ts)
    for q in ('inflation AND (ECB OR Fed)', '"rate cut" -crypto', 'yen OR JPY', 'tariff* NOT china'):
        ts, _ = _timeit(lambda _q=q: mcp.query_papers(db, horizon_days=365, q=_q, limit=200), 3)
        rec(f"search {q[:24]}", ts)
    ts, _ = _timeit(lambda: mcp.build_market_sentiment(db, days=7), 3)
    rec("market_sentiment 7d", ts)
    db.close()

    # Fixed ingestion batch: replay the recorded feeds into the copy, after removing the
    # papers stored in the last 2 days (so the batch has new rows as well as duplicates).
    idx = os.path.join(BENCH, "feeds", "index.json")
    if os.path.exists(idx):
        import feedparser
        from scripts import ingest
        from backend.models import Paper
        from backend.timeutil import utcnow
        from datetime import timedelta
        feeds = json.load(open(idx))
        con = sqlite3.connect(db_path)
        cut = ((end or utcnow()) - timedelta(days=2)).isoformat(sep=" ")
        n_del = con.execute("DELETE FROM papers WHERE created_at >= ?", (cut,)).rowcount
        con.commit()
        con.close()
        db = SessionLocal()
        t = time.perf_counter()
        parsed = {n: feedparser.parse(open(os.path.join(BENCH, "feeds", fn), "rb").read()) for n, fn in feeds.items()}
        t_parse = time.perf_counter() - t
        t = time.perf_counter()
        seen = set()
        sigs = (ingest._sig(t) for (t,) in db.query(Paper.title).all())
        seen_sigs = ingest.SigIndex(sigs) if hasattr(ingest, "SigIndex") else list(sigs)
        t_sigs = time.perf_counter() - t
        t = time.perf_counter()
        added = sum(ingest._insert_parsed_feed(db, n, f, seen, seen_sigs) for n, f in parsed.items())
        t_ins = time.perf_counter() - t
        entries = sum(len(f.entries) for f in parsed.values())
        print(f"ingest batch: {len(parsed)} feeds, {entries} entries, {n_del} rows removed first, {added} added")
        for k, v in (("ingest.parse_feeds", t_parse), ("ingest.load_title_sigs", t_sigs),
                     ("ingest.dedup_insert", t_ins)):
            res[k] = {"ms": round(v * 1000, 1)}
            print(f"{k:34s} {v * 1000:8.1f} ms")
        res["ingest.batch"] = {"feeds": len(parsed), "entries": entries, "removed": n_del, "added": added}
        if a.analyze:
            from backend import analysis
            t = time.perf_counter()
            n = analysis.analyze_recent(db, days=3, limit=a.analyze)
            v = time.perf_counter() - t
            res["ingest.analyze"] = {"ms": round(v * 1000, 1), "papers": n}
            print(f"{'ingest.analyze (' + str(n) + ' papers)':34s} {v * 1000:8.1f} ms")
        pre = getattr(artcatalog, "precompute_vectors", None)
        if pre:                                # catalogue vectors of the new rows (needs Ollama)
            t = time.perf_counter()
            try:
                k = pre(db, hours=48)
                v = time.perf_counter() - t
                res["ingest.catalog_vectors"] = {"ms": round(v * 1000, 1), "vectors": k}
                print(f"{'ingest.catalog_vectors':34s} {v * 1000:8.1f} ms")
            except Exception as e:             # noqa: BLE001
                print(f"ingest.catalog_vectors skipped: {e}")
        db.close()
    shutil.rmtree(tmp, ignore_errors=True)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)


def cmd_table(a):
    """Markdown before / after table from two `routes --json` (or `inproc --json`) files."""
    b, f = json.load(open(a.before)), json.load(open(a.after))
    print("| route | before cold | before warm | after cold | after warm | warm gain |")
    print("|---|---:|---:|---:|---:|---:|")
    for k, vb in b.items():
        va = f.get(k) or {}
        wb = vb.get("warm_ms", vb.get("median_ms", vb.get("ms")))
        wa = va.get("warm_ms", va.get("median_ms", va.get("ms")))
        cb, ca = vb.get("cold_ms", vb.get("first_ms")), va.get("cold_ms", va.get("first_ms"))
        gain = f"x{wb / wa:.1f}" if wb and wa else ""
        fmt = lambda x: "" if x is None else f"{x:.0f} ms" if x >= 10 else f"{x:.1f} ms"
        print(f"| {k} | {fmt(cb)} | {fmt(wb)} | {fmt(ca)} | {fmt(wa)} | {gain} |")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("routes")
    r.add_argument("--base", default="http://127.0.0.1:8091")
    r.add_argument("--repeat", type=int, default=5)
    r.add_argument("--dump")
    r.add_argument("--json")
    r.add_argument("--only")
    r.add_argument("--gzip", action="store_true", help="send Accept-Encoding: gzip (as httpx does)")
    ab = sub.add_parser("ab")
    ab.add_argument("--before", default="http://127.0.0.1:8092")
    ab.add_argument("--after", default="http://127.0.0.1:8091")
    ab.add_argument("--repeat", type=int, default=9)
    ab.add_argument("--only")
    ab.add_argument("--json")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    s = sub.add_parser("snapshot")
    s.add_argument("--src")
    s.add_argument("--out", default=os.path.join(BENCH, "bench.db"))
    sub.add_parser("record-feeds")
    i = sub.add_parser("inproc")
    i.add_argument("--db", default=os.path.join(BENCH, "bench.db"))
    i.add_argument("--end", help="catalogue window end (ISO, UTC); default now")
    i.add_argument("--analyze", type=int, default=0, help="also analyse N papers (needs Ollama)")
    i.add_argument("--json")
    t = sub.add_parser("table")
    t.add_argument("before")
    t.add_argument("after")
    a = p.parse_args()
    rc = {"routes": cmd_routes, "compare": cmd_compare, "snapshot": cmd_snapshot,
          "record-feeds": cmd_record_feeds, "inproc": cmd_inproc, "table": cmd_table, "ab": cmd_ab}[a.cmd](a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
