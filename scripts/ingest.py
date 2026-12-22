"""Canonical ingestion: pull macro/financial research from institutional
RSS feeds + Elsevier/SSRN, deduplicate, auto-tag, then run EmbeddingProp analysis
on everything published within the last week.

Run:  /opt/anaconda3/bin/python3 scripts/ingest.py [--no-analyze] [--days N]
"""
import sys
import os
import re
import html
import json
import time
import random
import argparse
from typing import Optional
import requests
import feedparser
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from dateutil import parser as date_parser
from datetime import datetime, timedelta
import fcntl

# Dictionnaire global pour suivre la dernière erreur par source
# Clé: nom de la source, Valeur: message d'erreur (str) ou None si succès
SOURCE_LAST_ERROR: dict = {}
# newest publication date seen in each source's feed / listing at its last read
# (ISO). A feed whose items are all deduplicated into another source (FOMC
# statements in both "Fed Press" and "Fed Monetary Policy") is still alive.
SOURCE_FEED_NEWEST: dict = {}


def _note_newest(source_name: str, dates):
    ds = [d for d in dates if d is not None and d <= utcnow() + timedelta(days=1)]
    if ds:
        SOURCE_FEED_NEWEST[source_name] = max(ds).strftime("%Y-%m-%dT%H:%M:%S")


def get_feed_newest() -> dict:
    """Newest date seen upstream per source (this process, else last pass)."""
    out = dict(last_status().get("feed_newest") or {})
    out.update(SOURCE_FEED_NEWEST)
    return out


def get_source_errors() -> dict:
    """Dernière erreur par source : celle du process courant, sinon celle écrite
    par la dernière passe du scheduler (process séparé) dans .ingest_status.json."""
    out = dict(last_status().get("errors") or {})
    out.update(SOURCE_LAST_ERROR)
    return out


def _record_error(source_name: str, error_msg: str):
    """Enregistre une erreur pour une source donnée."""
    SOURCE_LAST_ERROR[source_name] = error_msg


def _record_success(source_name: str):
    """Marque une source comme ayant réussi (supprime son erreur si existante)."""
    SOURCE_LAST_ERROR.pop(source_name, None)
try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.database import BOC_TZ, SessionLocal, engine, run_migrations  # noqa: E402
from backend.models import Paper, Base  # noqa: E402
from backend import analysis  # noqa: E402
from backend import sources as catalog  # noqa: E402  (single provenance source of truth)
from backend import scrapers  # noqa: E402  (commercial-bank / fund article scrapers)
from backend import decisions  # noqa: E402  (missed policy decisions, read from the official lists)
from backend import netguard  # noqa: E402  (curl_cffi fallback for CDN-blocked feeds)
from backend.timeutil import utcnow, to_utc_naive  # noqa: E402

_STOP = {"the", "and", "for", "from", "with", "this", "that", "into", "over",
         "evidence", "analysis", "model", "models", "using", "case", "study",
         "policy", "paper", "approach", "effects", "effect", "role", "data"}


def _sig(title: str) -> frozenset:
    """Significant-word signature for fuzzy cross-source dedup."""
    return frozenset(w for w in re.findall(r"[a-z0-9]+", (title or "").lower())
                     if len(w) > 3 and w not in _STOP)


FUZZY_JACCARD = 0.82

# Institutions reuse their titles: "Federal Reserve issues FOMC statement" eight
# times a year, "Bank of Canada raises the policy rate by 25 basis points to ..."
# at each hike. Same title, another page, more than RECURRING_GAP apart = another
# publication. Papers and press keep the strict rule (a reprint is a duplicate).
RECURRING_CATEGORIES = {"central_bank", "multilateral", "commercial_bank", "fund"}
RECURRING_GAP = timedelta(days=3)


def sig_date(source, published_date, precision):
    """Date an indexed title may be told apart by; None = permanent match
    (academic paper, unknown or doubtful date)."""
    if precision not in ("date", "datetime") or catalog.category_of(source) == "academic":
        return None
    return published_date


def _recurring_at(db, source, source_url, published_date, precision):
    """Publication date when the item may legitimately reuse an older title:
    institutional source, true date, page not stored yet. None otherwise."""
    if (not source_url or published_date is None or precision not in ("date", "datetime")
            or catalog.category_of(source) not in RECURRING_CATEGORIES):
        return None
    if db.query(Paper.id).filter(Paper.source_url == source_url).first():
        return None
    return to_utc_naive(published_date)


class SigIndex:
    """Title signatures with an inverted index (word -> signatures holding it).

    Same answer as scanning every signature, without the scan: Jaccard >= 0.82
    implies |sig & s| >= 0.82 |sig|, so s misses at most 18 % of sig's words
    and holds at least one of any (that many + 1) of them. The candidates are
    the signatures holding one of sig's rarest words, then the exact test of
    the scan. Used like the list it replaces (append, iteration, len).

    Each signature may carry the publication date of its article (None = a
    permanent match), which lets `is_dup` accept a recurring publication."""

    def __init__(self, sigs=(), dates=None):
        self.sigs: list = []
        self.dates: list = []
        self.post: dict = {}
        for s, d in zip(sigs, dates) if dates is not None else ((s, None) for s in sigs):
            self.append(s, d)

    def append(self, sig: frozenset, date=None) -> None:
        i = len(self.sigs)
        self.sigs.append(sig)
        self.dates.append(date)
        for w in sig:
            self.post.setdefault(w, []).append(i)

    def __iter__(self):
        return iter(self.sigs)

    def __len__(self):
        return len(self.sigs)

    def is_dup(self, sig: frozenset, recurring_at=None) -> bool:
        """`recurring_at`: date of a recurring publication; only an article
        dated within RECURRING_GAP of it (or without a date) is then a duplicate."""
        if len(sig) < 4:
            return False
        k = int((1 - FUZZY_JACCARD) * len(sig)) + 2       # > words sig may lack, with a margin
        rare = sorted(sig, key=lambda w: len(self.post.get(w, ())))[:k]
        cand = set()
        for w in rare:
            cand.update(self.post.get(w, ()))
        for i in cand:
            s = self.sigs[i]
            union = len(sig | s)
            if union and len(sig & s) / union >= FUZZY_JACCARD:
                if (recurring_at is not None and self.dates[i] is not None
                        and abs(self.dates[i] - recurring_at) > RECURRING_GAP):
                    continue
                return True
        return False


def _is_fuzzy_dup(sig: frozenset, seen_sigs, recurring_at=None) -> bool:
    if isinstance(seen_sigs, SigIndex):
        return seen_sigs.is_dup(sig, recurring_at)
    if len(sig) < 4:
        return False
    for s in seen_sigs:
        if not s:
            continue
        inter = len(sig & s)
        union = len(sig | s)
        if union and inter / union >= FUZZY_JACCARD:   # Jaccard near-identical
            return True
    return False

# SSRN is distributed by Elsevier; this key drives the Elsevier/Scopus query.
# No default: a key committed in the source is a leaked secret (and was invalid).
ELSEVIER_API_KEY = os.environ.get("ELSEVIER_API_KEY", "").strip()

# Rotation de User-Agents pour éviter le blocage par les sites qui refusent
# les scrapers (banques commerciales, portails financiers, etc.)
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
]


def get_headers(accept: str = "application/rss+xml, application/xml, text/xml, */*") -> dict:
    """Retourne des headers avec un User-Agent aléatoire pour éviter le blocage."""
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": accept,
    }


HEADERS = get_headers()

# Délai entre deux requêtes de scraping HTML (secondes). À augmenter si des
# sources bloquent encore. 0 = désactivé.
SCRAPE_REQUEST_DELAY = 1.0

# Nombre maximum de tentatives pour une requête HTTP échouée.
HTTP_MAX_RETRIES = 2
HTTP_RETRY_BACKOFF = 5  # secondes

# The trader's arsenal lives in backend/sources.py (the provenance catalog):
# sell-side desks + central banks (by monetary zone) + multilateral + academic.
# Here we pull just the live RSS feeds from it.
SOURCES = catalog.rss_sources()

SCOPUS_URL = "https://api.elsevier.com/content/search/scopus"

THEMATIC_KEYWORDS = {
    "Monetary Policy": ["monetary policy", "interest rate", "central bank", "inflation target", "quantitative easing", "rate hike", "rate cut"],
    "Liquidity": ["liquidity", "reserve", "money market", "repo", "funding"],
    "Financial Stability": ["financial stability", "systemic risk", "macroprudential", "banking", "basel", "stress test", "insolvency", "default"],
    "Inflation": ["inflation", "price index", "cpi", "pce", "deflation", "disinflation"],
    "Labor Market": ["labor", "labour", "employment", "unemployment", "wages", "productivity"],
    "Fiscal Policy": ["fiscal", "debt", "tax", "government spending", "deficit", "sovereign"],
    "Digital Currency": ["cbdc", "crypto", "digital currency", "bitcoin", "blockchain", "stablecoin", "tokenization"],
    "Macro-Finance": ["term premium", "risk premium", "asset pricing", "credit cycle", "yield curve", "equity"],
}

COUNTRY_KEYWORDS = {
    "US": ["united states", "fed ", "federal reserve", " u.s.", "american", "new york fed", "treasury"],
    "EU": ["euro", "ecb", "european", "eurozone", "germany", "france", "italy", "spain"],
    "UK": ["uk ", "u.k.", "united kingdom", "bank of england", "boe", "gilt", "sterling"],
    "China": ["china", "chinese", "pboc", "renminbi", "shanghai", "yuan"],
    "Japan": ["japan", "boj", "yen", "tokyo"],
    "Switzerland": ["switzerland", "swiss", "snb", "swiss franc"],
    "Canada": ["canada", "canadian", "bank of canada", "loonie", "ottawa"],
    "Australia": ["australia", "australian", "reserve bank of australia", " rba", "aussie"],
    "New Zealand": ["new zealand", "rbnz", "reserve bank of new zealand", "kiwi", "wellington"],
    "Sweden": ["sweden", "swedish", "riksbank", "krona"],
    "Norway": ["norway", "norwegian", "norges bank", "krone"],
    "India": ["india", "indian", "rbi", "rupee", "mumbai"],
    "Global": ["global", "international", "world", "emerging markets", "cross-border"],
}


import hashlib  # noqa: E402

def normalize_title(s: str) -> str:
    """Normalize title for display, not for hashing."""
    return re.sub(r"[^a-z0-9\s]", "", (s or "").lower()).strip()


def title_hash(title: str, source: str = "") -> str:
    """Génère un hash SHA256 unique pour le titre + source."""
    combined = f"{source}|{title or ''}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]


_COVER_CACHE: dict = {}


def fetch_cover_image(url: str, timeout: int = 10) -> Optional[str]:
    """Tente d'extraire l'image de couverture (og:image) d'une page source.
    Retourne l'URL absolue ou None en cas d'échec.

    Utilise un cache mémoire pour ne pas re-fetcher la même URL plusieurs fois.
    Ordre de préférence : og:image > twitter:image > twitter:image:src > première balise <img>.
    """
    if not url or BeautifulSoup is None:
        return None
    if url in _COVER_CACHE:
        return _COVER_CACHE[url]

    result = None
    try:
        resp = requests.get(url, headers=get_headers(), timeout=timeout)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.content, "lxml")
            # 1) og:image
            tag = (
                soup.find("meta", attrs={"property": "og:image"})
                or soup.find("meta", attrs={"name": "og:image"})
                or soup.find("meta", attrs={"property": "twitter:image"})
                or soup.find("meta", attrs={"name": "twitter:image"})
                or soup.find("meta", attrs={"property": "twitter:image:src"})
                or soup.find("meta", attrs={"name": "twitter:image:src"})
            )
            if tag and tag.get("content"):
                result = urljoin(url, tag["content"])
            # 2) fallback : première balise <img> avec src
            if not result:
                img = soup.find("img", attrs={"src": True})
                if img:
                    result = urljoin(url, img["src"])
            # 3) fallback : link rel=image_src
            if not result:
                link = soup.find("link", attrs={"rel": "image_src"})
                if link and link.get("href"):
                    result = urljoin(url, link["href"])
    except Exception:
        result = None

    # Valider que l'result ressemble à une URL http(s)
    if result and not result.startswith(("http://", "https://")):
        result = None

    _COVER_CACHE[url] = result
    return result


def extract_cover_from_entry(entry: dict) -> Optional[str]:
    """Extrait une URL d'image depuis une entrée de flux RSS (feedparser).
    Cherche dans : media:content, media:thumbnail, enclosure, links (image),
    et les balises  dans le summary/description.
    Aucune requête HTTP supplémentaire n'est nécessaire."""
    # 1) media:content (RSS media namespace)
    media = entry.get("media_content")
    if media and isinstance(media, list):
        for m in media:
            if isinstance(m, dict) and m.get("url"):
                return m["url"]

    # 2) media:thumbnail
    media_thumb = entry.get("media_thumbnail")
    if media_thumb and isinstance(media_thumb, list):
        for m in media_thumb:
            if isinstance(m, dict) and m.get("url"):
                return m["url"]

    # 3) enclosure avec type image
    enclosures = entry.get("enclosures")
    if enclosures and isinstance(enclosures, list):
        for enc in enclosures:
            if isinstance(enc, dict):
                typ = enc.get("type", "") or ""
                href = enc.get("href") or enc.get("url")
                if href and typ.startswith("image/"):
                    return href

    # 4) links avec type image
    links = entry.get("links", [])
    if links and isinstance(links, list):
        for link in links:
            if isinstance(link, dict):
                typ = link.get("type", "") or ""
                href = link.get("href", "")
                if href and typ.startswith("image/"):
                    return href

    # 5) image dans le summary/description (première balise )
    summary = entry.get("summary", entry.get("description", ""))
    if summary:
        import re as _re
        m = _re.search(r'<img[^>]+src=["\']([^"\']+)', summary)
        if m:
            return m.group(1)

    return None


def guess_tags(text: str, tag_dict: dict) -> list:
    text = (text or "").lower()
    return [tag for tag, kws in tag_dict.items() if any(kw in text for kw in kws)]


_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")


_URL_DATE_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})[a-z]?\.(?:html?|pdf)$")


def url_date(url):
    """Date in the page name (federalreserve.gov/.../barr20260318a.htm)."""
    m = _URL_DATE_RE.search(url or "")
    try:
        d = datetime(*map(int, m.groups())) if m else None
    except ValueError:
        d = None
    return (d, "date") if d and d <= utcnow() else (None, "seen")


def mislabelled_tz(url):
    """Zone of a feed that writes its local clock with a UTC label: the rate decision of
    9:45 a.m. in Ottawa reads 09:45+00:00, five hours before it was public."""
    return BOC_TZ if urlparse(url or "").netloc.endswith("bankofcanada.ca") else None


def is_announced(source_name, entry) -> bool:
    """Central bank feed entry dated in the future: a calendar line, not a publication."""
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    return (bool(st) and catalog.category_of(source_name) == "central_bank"
            and datetime(*st[:6]) > utcnow() + timedelta(days=2))


def _parse_date(entry):
    """Publication instant of a feed entry as (naive UTC, precision).

    * raw string with a non-midnight time -> "datetime", converted to UTC;
    * date only (or 00:00 local) -> "date", the publisher's calendar date;
    * nothing parsable / future (> now + 1 h) / before 1950 (empty date field
      rendered as 1899-12-30) -> date carried by the URL, else (None, "seen").
    feedparser's *_parsed structs are UTC and are used when the raw string
    cannot be parsed. Until 2026-11-13 the time of day was overwritten with
    the Paris ingest clock."""
    now = utcnow()
    raw = ""
    for key in ("published", "updated", "dc_date", "date"):
        if entry.get(key):
            raw = str(entry.get(key))
            break
    m = _TIME_RE.search(raw)
    has_time = bool(m) and any(int(g or 0) for g in m.groups())
    d = None
    if raw:
        try:
            d = date_parser.parse(raw)
        except Exception:
            d = None
    if d is None:
        for key in ("published_parsed", "updated_parsed"):
            st = entry.get(key)
            if st:
                try:
                    d = datetime(*st[:6])
                    break
                except Exception:
                    pass
    if d is None or d.year < 1950:
        return url_date(entry.get("link"))
    if has_time:
        tz = mislabelled_tz(entry.get("link"))
        pub, precision = to_utc_naive(d.replace(tzinfo=tz) if tz else d), "datetime"
    else:
        pub, precision = datetime(d.year, d.month, d.day), "date"
    if pub > now + timedelta(hours=1):
        return None, "seen"
    return min(pub, now), precision


def add_paper(db, seen, seen_sigs, *, title, source, abstract="", authors=None,
              published_date=None, precision=None, source_url=None, pdf_url=None, doi=None,
              image_url=None):
    """Dedup (exact hash + DOI + fuzzy title) then insert with tags + FX pairs.
    Returns True if a new row was added."""
    # Atom titles may carry markup (Statistics Canada: <span class="refper">)
    title = html.unescape(re.sub(r"<[^>]+>", "", title or "")).strip() or "Untitled"
    clean_hash = title_hash(title, source)
    at = None
    if clean_hash in seen or db.query(Paper.id).filter(Paper.clean_title_hash == clean_hash).first():
        at = _recurring_at(db, source, source_url, published_date, precision)
        if at is None:
            return False
        twins = db.query(Paper.published_date, Paper.published_precision).filter(
            Paper.title == title, Paper.source == source).all()
        if any(sig_date(source, d, p) is None or abs(d - at) <= RECURRING_GAP for d, p in twins):
            return False
        clean_hash = title_hash(f"{title}|{source_url}", source)   # the column is unique
    if doi and db.query(Paper).filter(Paper.doi == doi).first():
        return False
    sig = _sig(title)
    if _is_fuzzy_dup(sig, seen_sigs):
        at = at or _recurring_at(db, source, source_url, published_date, precision)
        if at is None or _is_fuzzy_dup(sig, seen_sigs, at):
            return False

    now = utcnow()
    if published_date is not None:
        pub_dt = to_utc_naive(published_date)
        if precision is None:
            precision = "date" if (pub_dt.hour == pub_dt.minute == pub_dt.second == 0) else "datetime"
        if pub_dt > now + timedelta(days=1):
            precision = "suspect"          # kept for search, never point-in-time evidence
    else:
        # undated listing item: only the first-seen instant is true
        pub_dt, precision = now, "seen"

    abstract = re.sub(r"<[^>]+>", "", abstract or "").strip()
    blob = f"{title} {abstract}"
    paper = Paper(
        title=title, authors=authors or source,
        abstract=abstract, published_date=pub_dt, published_precision=precision,
        source=source,
        country_tags=guess_tags(blob, COUNTRY_KEYWORDS) or ["Global"],
        thematic_tags=guess_tags(blob, THEMATIC_KEYWORDS),
        pdf_url=pdf_url, source_url=source_url, image_url=image_url,
        doi=doi, clean_title_hash=clean_hash, created_at=now,
    )
    paper.currency_pairs = analysis.derive_currency_pairs(paper)
    paper.area = analysis.derive_area(paper)
    db.add(paper)
    seen.add(clean_hash)
    if isinstance(seen_sigs, SigIndex):
        seen_sigs.append(sig, sig_date(source, pub_dt, precision))
    else:
        seen_sigs.append(sig)
    return True


_HTTP_CACHE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".rss_http_cache.json")


def _load_http_cache() -> dict:
    try:
        with open(_HTTP_CACHE_PATH, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_http_cache(cache: dict):
    try:
        with open(_HTTP_CACHE_PATH, "w") as f:
            json.dump(cache, f)
    except Exception:
        pass


CONDITIONAL_GET_FRESH_DAYS = 3


def _fresh_sources(db, days: float = CONDITIONAL_GET_FRESH_DAYS) -> set:
    """Sources with an item stored in the last `days` days. Only those send
    If-None-Match / If-Modified-Since: a 304 then means "nothing new and we
    already have the rest". A source with nothing recent in the database
    always gets the full feed, so a stale HTTP cache (database restored,
    rows deleted, insert failure) can no longer hide a live feed forever, as
    happened to the Fed, RBA, BLS and BEA feeds in November 2026."""
    cut = utcnow() - timedelta(days=days)
    return {s for (s,) in db.query(Paper.source).filter(Paper.created_at >= cut).group_by(Paper.source).all()}


def _impersonated(url, hdrs):
    """curl_cffi (Chrome fingerprint) GET, or None when it fails too."""
    try:
        return netguard.impersonated_get(url, headers=hdrs, timeout=22)
    except Exception:
        return None


_RSS_HEADERS = {
    "User-Agent": "HoracleResearch/1.0 (+https://horacle.local)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


def _rss_fallback_get(url: str, meta: dict, conditional: bool):
    """Repli avec User-Agent lecteur RSS standard pour les flux qui bloquent les UA navigateur."""
    hdrs = dict(_RSS_HEADERS)
    if conditional and meta.get("etag"):
        hdrs["If-None-Match"] = meta["etag"]
    if conditional and meta.get("last_modified"):
        hdrs["If-Modified-Since"] = meta["last_modified"]
    try:
        return requests.get(url, headers=hdrs, timeout=22)
    except Exception:
        return None


def _fetch_rss_worker(item, cache, fresh=None):
    source_name, url = item
    hdrs = dict(get_headers())
    meta = cache.get(url, {})
    # Validators only when the source has recent rows AND we know the feed's
    # newest date (kept in the cache meta): a 304 then still tells the health
    # check how fresh the feed is.
    conditional = fresh is None or (source_name in fresh and bool(meta.get("newest")))
    if conditional and meta.get("etag"):
        hdrs["If-None-Match"] = meta["etag"]
    if conditional and meta.get("last_modified"):
        hdrs["If-Modified-Since"] = meta["last_modified"]
    last_err = None
    for attempt in range(HTTP_MAX_RETRIES + 1):
        try:
            try:
                resp = requests.get(url, headers=hdrs, timeout=22)
            except (requests.exceptions.SSLError, requests.exceptions.ConnectionError) as e:
                # TLS handshakes some servers drop for python-requests (ING THINK,
                # Bundesbank: SSLError / connection reset): retry once as Chrome
                resp = _impersonated(url, hdrs)
                if resp is None:
                    raise e
            if resp.status_code in (403, 429) or resp.status_code >= 500:
                # CDN fingerprinting of python-requests (RBA, BLS, DNB…) or a
                # front end answering 503 to it (SNB): retry as Chrome, puis UA RSS
                alt = _impersonated(url, hdrs)
                if alt is not None and alt.status_code in (200, 304):
                    resp = alt
                elif resp.status_code in (403, 429):
                    rss_alt = _rss_fallback_get(url, meta, conditional)
                    if rss_alt is not None and rss_alt.status_code in (200, 304):
                        resp = rss_alt
            if resp.status_code == 304:
                _record_success(source_name)
                if meta.get("newest"):
                    SOURCE_FEED_NEWEST.setdefault(source_name, meta["newest"])
                return source_name, url, "304", None, meta
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
            if not parsed.entries:
                # Certains CDN renvoient 200 HTML (challenge Akamai sur Japan Today, ou RNZ) aux UA navigateur
                rss_alt = _rss_fallback_get(url, meta, conditional=False)
                if rss_alt is not None and rss_alt.status_code == 200:
                    alt_parsed = feedparser.parse(rss_alt.content)
                    if alt_parsed.entries:
                        resp = rss_alt
                        parsed = alt_parsed
            new_meta = {
                "etag": resp.headers.get("ETag") or meta.get("etag"),
                "last_modified": resp.headers.get("Last-Modified") or meta.get("last_modified"),
            }
            _record_success(source_name)
            return source_name, url, "200", parsed, new_meta
        except requests.exceptions.Timeout:
            last_err = f"timeout après {22 * (attempt + 1)}s"
        except requests.exceptions.HTTPError as e:
            # Response.__bool__ is False for 4xx/5xx: test against None
            last_err = f"HTTP {e.response.status_code if e.response is not None else '?'}"
        except Exception as e:
            last_err = f"{type(e).__name__}: {str(e)[:80]}"
        if attempt < HTTP_MAX_RETRIES:
            time.sleep(HTTP_RETRY_BACKOFF * (attempt + 1))
    _record_error(source_name, last_err or "erreur inconnue")
    return source_name, url, f"err: {last_err}", None, meta


NEWS_MAX_AGE_DAYS = 30
# pages de cotation que Google News sert comme des articles (« X Ltd (XX.TO) | Stock Price & Latest News »)
QUOTE_PAGE = re.compile(r"\|\s*(?:Stock Price|Share Price|Price, Quote)\b|\bStock Price (?:&|and) Latest News\b|"
                        r"\bStock (?:Price|Quote)[^|]{0,30}(?:Quote|History|Chart)s?\s*(?:&|and|\||-|$)", re.I)


def is_quote_page(title: str) -> bool:
    return bool(QUOTE_PAGE.search(title or ""))


def too_old_for_news(source_name, pub) -> bool:
    """A news feed item older than NEWS_MAX_AGE_DAYS is not news: Google News searches ignore their
    `when:` window now and then, and some papers republish evergreen pieces. Research feeds keep
    their back catalogue."""
    return (pub is not None and catalog.category_of(source_name) == "macro_news"
            and pub < utcnow() - timedelta(days=NEWS_MAX_AGE_DAYS))


def _is_gnews(url) -> bool:
    return bool(url) and urlparse(url).netloc.endswith("news.google.com")


def gnews_entry(entry, source_name):
    """Google News search item: drop the « - Publisher » suffix (dedup against the publisher's own
    feed, clean title for the engine) and the description, which only repeats the title as a link."""
    pub = ((entry.get("source") or {}).get("title") or "").strip()
    title = (entry.get("title") or "Untitled").strip()
    for tail in {pub, pub.removesuffix(".com")} - {""}:
        if title.endswith(f" - {tail}"):
            title = title[: -len(tail) - 3].rstrip()
            break
    return title, "", pub or source_name


def _insert_parsed_feed(db, source_name, feed, seen, seen_sigs):
    added = 0
    newest = []
    for entry in feed.entries:
        if is_announced(source_name, entry):
            continue
        source_url = entry.get("link")
        pdf_url = None
        for link in entry.get("links", []):
            href = link.get("href", "")
            if link.get("type") == "application/pdf" or href.endswith(".pdf"):
                pdf_url = href
                break
        if not pdf_url and source_url and source_url.endswith(".pdf"):
            pdf_url = source_url

        tag_terms = []
        for t in entry.get("tags", []):
            term = t.get("term") if isinstance(t, dict) else getattr(t, "term", None)
            if term:
                tag_terms.append(str(term))
        summary_txt = entry.get("summary", entry.get("description", ""))
        if tag_terms and not summary_txt:
            summary_txt = "Topics: " + ", ".join(tag_terms[:8])

        title, authors = entry.get("title", "Untitled"), entry.get("author", source_name)
        if _is_gnews(source_url):
            title, summary_txt, authors = gnews_entry(entry, source_name)

        pub, precision = _parse_date(entry)
        if too_old_for_news(source_name, pub) or is_quote_page(title):
            continue
        if precision != "suspect":
            newest.append(pub)
        if add_paper(db, seen, seen_sigs,
                     title=title,
                     authors=authors,
                     abstract=summary_txt,
                     published_date=pub, precision=precision, source=source_name,
                     source_url=source_url, pdf_url=pdf_url,
                     doi=entry.get("prism_doi"),
                     image_url=extract_cover_from_entry(entry)):
            added += 1
    db.commit()
    _note_newest(source_name, newest)
    if feed.entries:
        _record_success(source_name)   # 0 new = everything already stored, not an error
    else:
        _record_error(source_name, "flux accessible mais vide (0 entrée)")
    return added


def ingest_rss_parallel(db, sources_dict, seen, seen_sigs, max_workers=12):
    cache = _load_http_cache()
    items = list(sources_dict.items())
    fresh = _fresh_sources(db)
    print(f"[*] Fetching {len(items)} RSS feeds in parallel (workers={max_workers}; "
          f"{sum(1 for n, _ in items if n not in fresh)} without conditional GET)...")
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(lambda it: _fetch_rss_worker(it, cache, fresh), items))

    total_added = 0
    for source_name, url, status, feed, new_meta in results:
        if new_meta:
            cache[url] = new_meta
        if status == "304":
            print(f"    [-] {source_name}: 304 Not Modified")
            continue
        if feed is None:
            print(f"    [!] {source_name}: {status}")
            continue
        added = _insert_parsed_feed(db, source_name, feed, seen, seen_sigs)
        if new_meta is not None and SOURCE_FEED_NEWEST.get(source_name):
            cache[url] = {**new_meta, "newest": SOURCE_FEED_NEWEST[source_name]}
        print(f"    + {source_name}: {added} new (of {len(feed.entries)})")
        total_added += added

    _save_http_cache(cache)
    return total_added


def ingest_rss(db, url, source_name, seen, seen_sigs):
    print(f"[*] {source_name}...")
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
    except Exception as e:
        print(f"    [!] feed error: {e}")
        return 0
    added = _insert_parsed_feed(db, source_name, feed, seen, seen_sigs)
    print(f"    + {added} new")
    return added


def scrape_html(db, url, source_name, seen, seen_sigs, *, href_contains, base, min_title=30):
    """Lightweight scraper for institutions with no usable RSS (Bundesbank,
    Banque de France, Deutsche Bank). Grabs publication anchors by href pattern."""
    print(f"[*] {source_name} (scrape)...")

    soup = None

    # --- Tentative 1: requests classique ---
    try:
        from bs4 import BeautifulSoup
        resp = requests.get(url, headers=get_headers(), timeout=25)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "lxml")
    except requests.exceptions.Timeout:
        last_err = "timeout après 25s (requests)"
    except requests.exceptions.HTTPError as e:
        last_err = f"HTTP {e.response.status_code if e.response is not None else '?'}"
    except Exception as e:
        last_err = f"{type(e).__name__}: {str(e)[:80]}"

    # --- Tentative 2: Playwright fallback si requests a échoué ---
    if soup is None:
        print(f"    [!] requests a échoué ({last_err}), tentative curl_cffi puis Playwright...")
        try:
            html = None
            try:                                   # 1) Chrome TLS fingerprint (403 anti-bot)
                from backend.netguard import impersonated_get
                r2 = impersonated_get(url, timeout=25)
                if r2.status_code == 200 and r2.content:
                    html = r2.content
            except Exception:
                html = None
            if html is None:                       # 2) headless Chromium (JS-rendered pages)
                from backend.scrapers import _render_html
                html = _render_html(url, wait=2, timeout=30)
            if html:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html, "lxml")
                print("    [OK] Playwright a récupéré la page")
            else:
                _record_error(source_name, f"requests: {last_err}; playwright: échec")
                print("    [!] Playwright a aussi échoué")
                return 0
        except Exception as e:
            _record_error(source_name, f"requests: {last_err}; playwright: {type(e).__name__}")
            print(f"    [!] Playwright non disponible ou erreur: {e}")
            return 0

    # Délai pour ne pas saturer le serveur cible
    if SCRAPE_REQUEST_DELAY > 0:
        time.sleep(SCRAPE_REQUEST_DELAY)

    added = 0
    matched = 0
    seen_local = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if href_contains not in href.lower() or len(text) < min_title:
            continue
        if href in seen_local:
            continue
        seen_local.add(href)
        matched += 1
        if add_paper(db, seen, seen_sigs, title=text, source=source_name,
                     source_url=urljoin(base, href)):
            added += 1
    db.commit()
    if matched > 0:                    # 0 new = everything already stored, not an error
        _record_success(source_name)
    else:
        _record_error(source_name, "page accessible mais aucun lien correspondant")
    print(f"    + {added} new")
    return added


_SITEMAP_SKIP_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".sitemap_skip.json")


def _load_sitemap_skip() -> dict:
    try:
        with open(_SITEMAP_SKIP_PATH) as f:
            return json.load(f)
    except Exception:
        return {}


def _save_sitemap_skip(d: dict):
    try:
        with open(_SITEMAP_SKIP_PATH, "w") as f:
            json.dump(d, f)
    except Exception:
        pass


def scrape_articles(db, cfg, seen, seen_sigs):
    """Scrape a commercial-bank / fund insight listing into papers (title +
    publication date + origin link). Configs come from the catalog."""
    name = cfg["name"]
    print(f"[*] {name} (articles)...")
    skip = _load_sitemap_skip()
    known = {u for (u,) in db.query(Paper.source_url).filter(Paper.source == name).all() if u}
    known |= set(skip.get(name, []))
    rejected: list = []
    try:
        rows = scrapers.scrape_site(cfg, known=frozenset(known), rejected=rejected)
    except requests.exceptions.Timeout:
        _record_error(name, "timeout lors du scraping")
        print("    [!] scrape error: timeout")
        return 0
    except requests.exceptions.HTTPError as e:
        _record_error(name, f"HTTP {e.response.status_code if e.response is not None else '?'}")
        print(f"    [!] scrape error: HTTP {e.response.status_code if e.response else '?'}")
        return 0
    except Exception as e:
        _record_error(name, f"{type(e).__name__}: {str(e)[:80]}")
        print(f"    [!] scrape error: {e}")
        return 0
    if rejected:                       # sitemap pages too old / undated: not fetched again
        skip[name] = (skip.get(name, []) + rejected)[-5000:]
        _save_sitemap_skip(skip)
    _note_newest(name, [r.get("date") for r in rows])
    added = 0
    for r in rows:
        if add_paper(db, seen, seen_sigs, title=r["title"], source=name,
                     published_date=r["date"], source_url=r["url"]):
            added += 1
    db.commit()
    if rows or (cfg.get("sitemap") and known):   # 0 new = everything already stored, not an error
        _record_success(name)
    else:
        _record_error(name, "page accessible mais aucun article extrait")
    print(f"    + {added} new")

    # Délai pour ne pas saturer le serveur cible
    if SCRAPE_REQUEST_DELAY > 0:
        time.sleep(SCRAPE_REQUEST_DELAY)

    return added


def ingest_scopus(db, seen, seen_sigs):
    print("[*] Elsevier / SSRN (Scopus)...")
    if not ELSEVIER_API_KEY:
        _record_error("Elsevier/SSRN", "ELSEVIER_API_KEY absent : source désactivée")
        print("    [-] ELSEVIER_API_KEY absent, skipped")
        return 0
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "application/json"}
    headers.update(get_headers())
    params = {
        "query": "TITLE-ABS-KEY(macroeconomics OR monetary OR finance) AND PUBYEAR > 2024",
        "count": 25, "sort": "-coverDate",
    }
    try:
        resp = requests.get(SCOPUS_URL, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        try:
            data = resp.json()
        except json.JSONDecodeError:
            # Key invalide ou réponse HTML (page de connexion, quota dépassé, etc.)
            _record_error("Elsevier/SSRN", "Réponse non-JSON depuis Scopus (clé API invalide ?)")
            print("    [!] Scopus error: réponse HTML non-JSON, clé API peut-être invalide")
            return 0
        entries = data.get("search-results", {}).get("entry", [])
    except requests.exceptions.Timeout:
        _record_error("Elsevier/SSRN", "timeout Scopus API")
        print("    [!] Scopus error: timeout")
        return 0
    except requests.exceptions.HTTPError as e:
        _record_error("Elsevier/SSRN", f"HTTP {e.response.status_code if e.response is not None else '?'}")
        print(f"    [!] Scopus error: HTTP {e.response.status_code if e.response else '?'}")
        return 0
    except Exception as e:
        _record_error("Elsevier/SSRN", f"{type(e).__name__}: {str(e)[:80]}")
        print(f"    [!] Scopus error: {e}")
        return 0

    added = 0
    for entry in entries:
        authors = entry.get("author", [])
        if isinstance(authors, list):
            names = ", ".join(a.get("authname", "") for a in authors[:3]) or "SSRN Author"
        else:
            names = entry.get("dc:creator", "SSRN Author")
        try:
            pub = date_parser.parse(entry.get("prism:coverDate"))   # journal cover date (date only)
        except Exception:
            pub = None
        doi = entry.get("prism:doi")
        if add_paper(db, seen, seen_sigs,
                     title=entry.get("dc:title", "Untitled"), authors=names,
                     abstract=entry.get("dc:description", "Click link for abstract."),
                     published_date=pub, source="Elsevier/SSRN",
                     source_url=f"https://doi.org/{doi}" if doi else None, doi=doi):
            added += 1
    db.commit()
    if added > 0:
        _record_success("Elsevier/SSRN")
    else:
        _record_error("Elsevier/SSRN", "API accessible mais aucun article")
    print(f"    + {added} new")
    return added


# Institutions with no usable RSS -> scraped from their listing pages (catalog).
SCRAPE_SOURCES = catalog.scrape_sources()


def catch_up_decisions(db, seen, seen_sigs) -> int:
    """Décisions de politique monétaire absentes de la base, une fois par jour (backend/decisions.py)."""
    cache = _load_http_cache()
    if time.time() - float((cache.get("__decisions__") or {}).get("at") or 0) < 86400:
        return 0
    found, errors = decisions.collect(db, lambda u: netguard.impersonated_get(u, headers=dict(get_headers()), timeout=22))
    added = sum(bool(add_paper(db, seen, seen_sigs, title=i["title"], source=i["source"], published_date=i["at"],
                               precision=i["precision"], source_url=i["url"], pdf_url=i["pdf"])) for i in found)
    db.commit()
    for e in errors:
        print(f"    [!] décisions : {e}")
    if not errors:
        cache = _load_http_cache()
        cache["__decisions__"] = {"at": time.time()}
        _save_http_cache(cache)
    print(f"[=] décisions rattrapées : {added} sur {len(found)} manquante(s)")
    return added


_LOCK_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".ingest.lock")


def run(do_analyze=True, days=30, only=None):
    """One ingestion pass. A file lock makes concurrent passes (scheduler,
    SYNC button, MCP trigger) a no-op instead of two writers racing on SQLite."""
    lock = open(_LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[-] another ingestion pass is running: skipped")
        lock.close()
        return {"status": "skipped_locked"}
    try:
        return _run(do_analyze=do_analyze, days=days, only=only)
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def is_running() -> bool:
    try:
        with open(_LOCK_PATH, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True


def _run(do_analyze=True, days=30, only=None):
    print(f"[{utcnow().isoformat(sep=' ', timespec='seconds')}Z] SYNC START")
    Base.metadata.create_all(bind=engine)
    run_migrations()
    db = SessionLocal()
    seen = set()
    # preload existing title signatures so fuzzy dedup spans the whole DB
    known = db.query(Paper.title, Paper.source, Paper.published_date, Paper.published_precision).all()
    seen_sigs = SigIndex((_sig(t) for t, *_ in known), [sig_date(*r) for _, *r in known])
    total = 0
    try:
        keep = (lambda n: n in only) if only else (lambda n: True)
        if not only:
            total += ingest_scopus(db, seen, seen_sigs)
        rss = {n: u for n, u in catalog.rss_sources().items() if keep(n)}
        if rss:
            total += ingest_rss_parallel(db, rss, seen, seen_sigs)
        for cfg in SCRAPE_SOURCES:
            if keep(cfg["source_name"]):
                total += scrape_html(db, cfg["url"], cfg["source_name"], seen, seen_sigs,
                                     href_contains=cfg["href_contains"], base=cfg["base"])
        for cfg in catalog.article_scrape_sources():
            if keep(cfg["name"]):
                total += scrape_articles(db, cfg, seen, seen_sigs)
        if not only:
            total += catch_up_decisions(db, seen, seen_sigs)
        print(f"\n[=] ingestion complete: {total} new papers\n")
        try:
            # read first (no LLM), score after: an article is scored on its text, not its title
            from backend import reader
            rd = reader.read_pending(db, days=min(max(days, 3), 7), budget_seconds=600)
            print(f"[=] reading: {rd['stats']} in {rd['seconds']} s")
        except Exception as e:                       # a reading problem never loses the pass
            db.rollback()
            print(f"[!] reading failed: {type(e).__name__}: {e}")
        n = 0
        if do_analyze:
            print(f"[*] running EmbeddingProp analysis on papers <= {days} days old...")
            try:
                n = analysis.analyze_recent(db, days=days)
                print(f"[=] analyzed {n} papers")
            except Exception as e:
                # The embedder (Ollama, 127.0.0.1:11434) is a separate service: when
                # it is down the papers are stored all the same and analysed by the
                # next pass; it must not abort the pass (status file, macro facts).
                db.rollback()
                print(f"[!] analysis skipped: embedder unreachable ({type(e).__name__}: {str(e)[:80]}); "
                      f"is Ollama running? curl -s http://127.0.0.1:11434/api/tags")
        ns = {}
        if do_analyze:
            try:
                from backend import newsengine
                ns = newsengine.score_pending(db, days=max(days, 3), budget_seconds=600)
                print(f"[=] news engine: {ns}")
            except Exception as e:                   # embedder down: scored by the next pass
                db.rollback()
                print(f"[!] news engine skipped: {type(e).__name__}: {str(e)[:120]}")
        try:
            # catalogue vectors of the new articles now, not at the first /mcp/articles_catalog call
            from backend import artcatalog
            artcatalog.precompute_vectors(db, hours=48, budget_seconds=120)
        except Exception as e:                       # embedder down: the catalogue embeds on demand
            db.rollback()
            print(f"[!] catalogue vectors skipped: {type(e).__name__}: {str(e)[:80]}")
        mf = {}
        try:
            from backend import macrofacts
            mf = macrofacts.extract_recent(db, days=max(days, 7))
            print(f"[=] macro facts: {mf}")
        except Exception as e:                       # never fail the ingest pass
            db.rollback()
            print(f"[!] macro facts failed: {type(e).__name__}: {e}")
        _write_status(total, n, only=only)
        return {"status": "done", "new": total, "analyzed": n, "macro_facts": mf.get("facts", 0)}
    finally:
        db.close()


_STATUS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".ingest_status.json")


def _write_status(new, analyzed, only=None):
    """A partial pass (--only) keeps the other sources' errors and the last
    full pass's counters."""
    errors = dict(SOURCE_LAST_ERROR)
    doc = {"finished_at": utcnow().isoformat() + "Z", "new": new, "analyzed": analyzed}
    if only:
        prev = last_status()
        errors = {k: v for k, v in (prev.get("errors") or {}).items() if k not in only}
        errors.update({k: v for k, v in SOURCE_LAST_ERROR.items() if k in only})
        doc = {k: prev.get(k) for k in ("finished_at", "new", "analyzed")}
        doc["partial_pass"] = {"at": utcnow().isoformat() + "Z", "sources": sorted(only), "new": new}
    doc["errors"] = errors
    newest = dict(last_status().get("feed_newest") or {})     # a 304 keeps the previous reading
    newest.update(SOURCE_FEED_NEWEST)
    doc["feed_newest"] = newest
    try:
        with open(_STATUS_PATH, "w") as f:
            json.dump(doc, f)
    except Exception:
        pass


def last_status() -> dict:
    try:
        with open(_STATUS_PATH) as f:
            return json.load(f)
    except Exception:
        return {}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-analyze", action="store_true", help="skip EmbeddingProp analysis")
    ap.add_argument("--days", type=int, default=30, help="analysis lookback window")
    ap.add_argument("--only", default=None,
                    help='comma-separated source names (catalog), e.g. "Fed Press,BLS Latest": test those only')
    args = ap.parse_args()
    only = {n.strip() for n in args.only.split(",") if n.strip()} if args.only else None
    if only:
        unknown = only - set(catalog.META)
        if unknown:
            ap.error(f"unknown sources: {sorted(unknown)}")
    print(f"[{utcnow()}Z] SYNC START" + (f" (only {sorted(only)})" if only else ""))
    run(do_analyze=not args.no_analyze, days=args.days, only=only)
    print(f"[{utcnow()}Z] SYNC DONE")
