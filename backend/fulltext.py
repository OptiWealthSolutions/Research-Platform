"""Full text of a paper, persisted on the row (`full_text`, `text_source`,
`text_access`).

Deepest source first: direct PDF -> PDF linked from the landing page (research
sources only, never a site-wide PDF such as a risk warning) -> article body of
the landing page (HTML) -> title + abstract. Every outbound request goes
through `netguard` (SSRF). Feeds give 375 characters of abstract on average; a
note quoted in a thesis needs the body.

`text_access` says what was actually read:
  * "full"     -> the body of the document (PDF or article HTML);
  * "paywall"  -> the page is behind a subscription (or the publisher blocks
                  us and is a known paywall): only title + feed abstract read;
  * "abstract" -> the page could not be read for another reason: title + feed
                  abstract only.
Nothing (number, opinion) may be attributed to a text that was not read.
"""
from __future__ import annotations

import io
import re
from urllib.parse import urljoin

from . import netguard
from .timeutil import utcnow

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/pdf,*/*",
}
MAX_CHARS = 200_000
_PLACEHOLDER = {"click link for abstract.", "no abstract available.", "", "untitled"}

# Site-wide PDFs linked from every page (legal, marketing): never the article.
_BAD_PDF = re.compile(r"risk[_-]?warning|disclaimer|terms|privacy|cookie|legal|about[-_]?us|media[-_]?kit|"
                      r"brochure|advertis|rate[-_]?card|accessibility|sitemap", re.I)
# Publishers whose articles sit behind a subscription.
PAYWALL_DOMAINS = ("ft.com", "bloomberg.com", "wsj.com", "economist.com", "barrons.com", "nikkei.com",
                   "seekingalpha.com", "thetimes.co.uk", "telegraph.co.uk", "handelsblatt.com",
                   "lesechos.fr", "nytimes.com", "washingtonpost.com", "businessinsider.com",
                   "marketwatch.com", "theinformation.com", "risk.net", "spglobal.com")
_PAYWALL_MARKERS = re.compile(
    r"subscribe (?:to|now|today)|subscription|subscriber|sign in to (?:read|continue)|log ?in to (?:read|continue)|"
    r"to continue reading|keep reading|create a free account|register (?:to|for free)|unlock (?:this|the) (?:article|story)|"
    r"premium (?:content|article|members?)|join ft|ft edit|free trial|digital access|paywall|"
    r"cancel (?:or change your plan )?anytime|per month|already have an account", re.I)


def _pdf_text(content: bytes, max_pages: int = 40) -> str:
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(content))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])
    except Exception:
        return ""


def _get(url: str, timeout: int = 25):
    try:
        r = netguard.safe_get(url, headers=HEADERS, timeout=timeout)
    except Exception:
        return None
    if r.status_code in (403, 429):
        try:
            netguard.check_url(url)
            r2 = netguard.impersonated_get(url, headers=HEADERS, timeout=timeout)
            if r2 is not None and r2.status_code == 200:
                return r2
        except Exception:
            return None
    return r if r.status_code == 200 else None


def _is_pdf(r) -> bool:
    return "pdf" in (r.headers.get("Content-Type", "") or "").lower() or r.content[:4] == b"%PDF"


def html_article_text(html: bytes | str) -> str:
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return ""
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg"]):
        t.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    paras = []
    for el in root.find_all(["p", "li", "h2", "h3", "blockquote"]):
        txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if len(txt) >= 40 or (el.name in ("h2", "h3") and len(txt) >= 8):
            paras.append(txt)
    seen, out = set(), []
    for p in paras:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return "\n".join(out)


def _domain(url: str | None) -> str:
    from urllib.parse import urlparse
    try:
        return (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""


def is_paywall_domain(url: str | None) -> bool:
    d = _domain(url)
    return any(d == p or d.endswith("." + p) for p in PAYWALL_DOMAINS)


def looks_paywalled(text: str, url: str | None = None) -> bool:
    """Subscription page or teaser rather than an article body."""
    hits = len(_PAYWALL_MARKERS.findall(text[:6000]))
    if hits >= 3 or (hits >= 2 and len(text) < 4000):
        return True
    return is_paywall_domain(url) and len(text) < 2500


def _follows_linked_pdfs(paper) -> bool:
    """A news page links site-wide PDFs (risk warnings, rate cards): only
    research sources (central banks, desks, multilaterals, academia) link the
    document itself."""
    try:
        from . import sources as catalog
        return catalog.category_of(paper.source) != "macro_news"
    except Exception:
        return False


def _fallback(paper) -> str:
    abstract = (paper.abstract or "").strip()
    if abstract.lower() in _PLACEHOLDER:
        abstract = ""
    return f"{paper.title}. {abstract}".strip()


def fetch(paper, timeout: int = 25) -> tuple[str, str]:
    """Return (text, source) without touching the DB."""
    text, src, _access = fetch_with_access(paper, timeout=timeout)
    return text, src


def fetch_with_access(paper, timeout: int = 25) -> tuple[str, str, str]:
    """Return (text, source pdf|html|abstract, access full|paywall|abstract)."""
    if paper.pdf_url:
        r = _get(paper.pdf_url, timeout=timeout)
        if r is not None and _is_pdf(r):
            t = _pdf_text(r.content)
            if len(t) > 400:
                return t[:MAX_CHARS], "pdf", "full"
    paywalled = False
    if paper.source_url:
        r = _get(paper.source_url, timeout=timeout)
        if r is None:
            paywalled = is_paywall_domain(paper.source_url)
        elif _is_pdf(r):
            t = _pdf_text(r.content)
            if len(t) > 400:
                return t[:MAX_CHARS], "pdf", "full"
        else:
            html = r.text
            if _follows_linked_pdfs(paper):
                hrefs = re.findall(r'href=["\']([^"\']+?\.pdf(?:\?[^"\']*)?)["\']', html, re.I)
                for href in [h for h in hrefs if not _BAD_PDF.search(h)][:3]:
                    rp = _get(urljoin(paper.source_url, href), timeout=timeout)
                    if rp is not None and _is_pdf(rp):
                        t = _pdf_text(rp.content)
                        if len(t) > 400:
                            return t[:MAX_CHARS], "pdf", "full"
            t = html_article_text(html)
            if looks_paywalled(t, paper.source_url):
                paywalled = True
            elif len(t) > 400:
                return t[:MAX_CHARS], "html", "full"
    return _fallback(paper), "abstract", ("paywall" if paywalled else "abstract")


def access_of(paper) -> str | None:
    """full | paywall | abstract for a row already fetched (rows fetched
    before `text_access` existed are derived from `text_source`)."""
    acc = getattr(paper, "text_access", None)
    if acc:
        return acc
    if paper.text_source in ("pdf", "html"):
        return "full"
    return "abstract" if paper.text_source == "abstract" else None


def ensure(paper, *, refresh: bool = False, timeout: int = 25, retry_after_hours: float | None = None
           ) -> tuple[str, str]:
    """Fetch once and persist on the row; caller commits.

    A row already read in full is never refetched (unless `refresh`). A row
    that only gave its abstract is refetched on each call, or, with
    `retry_after_hours`, only once that many hours have passed."""
    if paper.full_text and paper.text_source in ("pdf", "html") and not refresh:
        return paper.full_text, paper.text_source
    if (not refresh and retry_after_hours is not None and paper.full_text and paper.text_fetched_at
            and (utcnow() - paper.text_fetched_at).total_seconds() < retry_after_hours * 3600):
        return paper.full_text, paper.text_source
    text, src, access = fetch_with_access(paper, timeout=timeout)
    paper.full_text = text
    paper.text_source = src
    if hasattr(type(paper), "text_access") or hasattr(paper, "text_access"):
        paper.text_access = access
    paper.text_fetched_at = utcnow()
    return text, src
