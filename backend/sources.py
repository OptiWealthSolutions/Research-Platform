"""Single source of truth for the aggregator's provenance.

Like DataTradingPro's `_source` + `url` model, every paper we store keeps a link
to its origin. This catalog maps each `Paper.source` name to where it really
comes from: the upstream feed/portal, what *kind* of institution it is
(central bank / sell-side desk / multilateral / academic) and which **monetary
zone** it speaks to. The ingester reads the `rss`/`scrape` entries; the API
serves the whole catalog as the provenance map and powers the Central Banks
(by zone) and Desks (sell-side) navigation.

`kind`:
  - "rss"     -> auto-ingested from a live RSS/Atom feed
  - "scrape"  -> auto-ingested by scraping a listing page (best-effort)
  - "portal"  -> not auto-ingested (JS-gated / login-walled); registered so the
                 UI can still surface the desk and link straight to its portal
  - "retired" -> feed that died upstream: no longer ingested, kept so that the
                 rows already stored keep their institution and category
"""

# Monetary-zone metadata used by the Central Banks view.
ZONES = {
    "USD": {"label": "United States",  "ccy": "USD", "flag": "", "authority": "Federal Reserve"},
    "EUR": {"label": "Euro Area",      "ccy": "EUR", "flag": "", "authority": "ECB / Eurosystem"},
    "GBP": {"label": "United Kingdom",  "ccy": "GBP", "flag": "", "authority": "Bank of England"},
    "JPY": {"label": "Japan",           "ccy": "JPY", "flag": "", "authority": "Bank of Japan"},
    "CHF": {"label": "Switzerland",     "ccy": "CHF", "flag": "", "authority": "Swiss National Bank"},
    "CAD": {"label": "Canada",          "ccy": "CAD", "flag": "", "authority": "Bank of Canada"},
    "SEK": {"label": "Sweden",          "ccy": "SEK", "flag": "", "authority": "Sveriges Riksbank"},
    "AUD": {"label": "Australia",       "ccy": "AUD", "flag": "", "authority": "Reserve Bank of Australia"},
    "NZD": {"label": "New Zealand",     "ccy": "NZD", "flag": "", "authority": "Reserve Bank of New Zealand"},
    "INR": {"label": "India",           "ccy": "INR", "flag": "", "authority": "Reserve Bank of India"},
    "GLB": {"label": "Global / Multilateral", "ccy": "GLB", "flag": "", "authority": "BIS / IMF"},
}
ZONE_ORDER = ["USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "SEK", "INR", "GLB"]

CATEGORIES = {
    "central_bank": "Central Banks",
    "commercial_bank": "Commercial Banks",
    "fund": "Funds & Asset Managers",
    "multilateral": "Multilateral",
    "academic": "Academic",
    "macro_news": "Macro & Financial News",
}


def _s(name, institution, domain, *, kind, category, zone, feed=None, portal=None, scrape=None,
       max_age=None, note=None):
    """max_age: days without a new item after which the source counts as
    broken (default 30; quarterly publications get more). note: why a
    source was replaced, retired or turned into a portal."""
    return {
        "name": name, "institution": institution, "domain": domain,
        "kind": kind, "category": category, "zone": zone,
        "feed": feed, "portal": portal, "scrape": scrape,
        "max_age": max_age, "note": note,
    }


# Order matters only for display. `name` MUST match Paper.source written at ingest.
CATALOG = [
    # ============================ CENTRAL BANKS ============================
    # --- USD / Federal Reserve ---
    _s("Fed Press", "Federal Reserve Board", "federalreserve.gov", kind="rss",
       category="central_bank", zone="USD", feed="https://www.federalreserve.gov/feeds/press_all.xml",
       portal="https://www.federalreserve.gov/newsevents/pressreleases.htm"),
    _s("Fed Monetary Policy", "Federal Reserve Board", "federalreserve.gov", kind="rss",
       category="central_bank", zone="USD", feed="https://www.federalreserve.gov/feeds/press_monetary.xml",
       portal="https://www.federalreserve.gov/monetarypolicy.htm", max_age=60),
    _s("Fed Speeches", "Federal Reserve Board", "federalreserve.gov", kind="rss",
       category="central_bank", zone="USD", feed="https://www.federalreserve.gov/feeds/speeches.xml",
       portal="https://www.federalreserve.gov/newsevents/speeches.htm"),
    _s("Fed Board (FEDS)", "Federal Reserve Board", "federalreserve.gov", kind="rss",
       category="central_bank", zone="USD", feed="https://www.federalreserve.gov/feeds/feds.xml",
       portal="https://www.federalreserve.gov/econres/feds/index.htm"),
    _s("Fed Board (IFDP)", "Federal Reserve Board", "federalreserve.gov", kind="rss",
       category="central_bank", zone="USD", feed="https://www.federalreserve.gov/feeds/ifdp.xml",
       portal="https://www.federalreserve.gov/econres/ifdp/index.htm", max_age=60),
    _s("Fed NY Liberty St", "Fed Reserve Bank of New York", "newyorkfed.org", kind="rss",
       category="central_bank", zone="USD", feed="https://libertystreeteconomics.newyorkfed.org/feed/",
       portal="https://libertystreeteconomics.newyorkfed.org/"),
    _s("Fed Atlanta Macroblog", "Fed Reserve Bank of Atlanta", "atlantafed.org", kind="rss",
       category="central_bank", zone="USD", feed="https://www.atlantafed.org/rss/macroblog",
       portal="https://www.atlantafed.org/blogs/macroblog"),
    # --- EUR / ECB + Eurosystem NCBs ---
    _s("ECB Press", "European Central Bank", "ecb.europa.eu", kind="rss",
       category="central_bank", zone="EUR", feed="https://www.ecb.europa.eu/rss/press.html",
       portal="https://www.ecb.europa.eu/press/html/index.en.html"),
    _s("ECB Blog", "European Central Bank", "ecb.europa.eu", kind="rss",
       category="central_bank", zone="EUR", feed="https://www.ecb.europa.eu/rss/blog.html",
       portal="https://www.ecb.europa.eu/press/blog/html/index.en.html"),
    _s("ECB Research", "European Central Bank", "ecb.europa.eu", kind="rss",
       category="central_bank", zone="EUR", feed="https://www.ecb.europa.eu/rss/pub.html",
       portal="https://www.ecb.europa.eu/pub/research/html/index.en.html"),
    _s("ECB Stat Press", "European Central Bank", "ecb.europa.eu", kind="rss",
       category="central_bank", zone="EUR", feed="https://www.ecb.europa.eu/rss/statpress.html",
       portal="https://www.ecb.europa.eu/press/pr/stats/html/index.en.html"),
    _s("ECB Working Papers", "European Central Bank", "ecb.europa.eu", kind="rss",
       category="central_bank", zone="EUR", feed="https://www.ecb.europa.eu/rss/wppub.html",
       portal="https://www.ecb.europa.eu/pub/research/working-papers/html/index.en.html"),
    _s("BoE Statistics", "Bank of England", "bankofengland.co.uk", kind="rss",
       category="central_bank", zone="GBP", feed="https://www.bankofengland.co.uk/rss/statistics",
       portal="https://www.bankofengland.co.uk/statistics"),
    _s("BoE Bank Overground", "Bank of England", "bankofengland.co.uk", kind="retired",
       category="central_bank", zone="GBP", feed="https://www.bankofengland.co.uk/rss/bank-overground",
       portal="https://www.bankofengland.co.uk/bank-overground",
       note="Flux figé depuis le 2025-10-24 ; remplacé par BoE Bank Underground (blog du personnel de la BoE)."),
    _s("BoE Bank Underground", "Bank of England", "bankunderground.co.uk", kind="rss",
       category="central_bank", zone="GBP", feed="https://bankunderground.co.uk/feed/",
       portal="https://bankunderground.co.uk/", max_age=45,
       note="Remplace BoE Bank Overground (flux figé depuis octobre 2025)."),
    _s("Bundesbank", "Deutsche Bundesbank", "bundesbank.de", kind="scrape",
       category="central_bank", zone="EUR",
       portal="https://www.bundesbank.de/en/publications/research/discussion-papers",
       scrape={"url": "https://www.bundesbank.de/en/publications/research/discussion-papers",
               "href_contains": "/discussion-papers/", "base": "https://www.bundesbank.de"}),
    _s("Banque de France", "Banque de France", "banque-france.fr", kind="portal",
       category="central_bank", zone="EUR",
       portal="https://www.banque-france.fr/en/publications-and-research/our-main-publications/working-papers",
       note="Ancienne page (404) remplacée par une liste chargée en JavaScript et protégée par Akamai (navigateur "
            "automatisé refusé), sans flux RSS : lien seulement. Les discours du gouverneur arrivent par BIS Central "
            "Bank Speeches, les documents de travail par les listes NEP."),
    # --- GBP / Bank of England ---
    _s("Bank of England", "Bank of England", "bankofengland.co.uk", kind="rss",
       category="central_bank", zone="GBP", feed="https://www.bankofengland.co.uk/rss/publications",
       portal="https://www.bankofengland.co.uk/research"),
    _s("Bank of England News", "Bank of England", "bankofengland.co.uk", kind="rss",
       category="central_bank", zone="GBP", feed="https://www.bankofengland.co.uk/rss/news",
       portal="https://www.bankofengland.co.uk/news"),
    _s("Bank of England Speeches", "Bank of England", "bankofengland.co.uk", kind="rss",
       category="central_bank", zone="GBP", feed="https://www.bankofengland.co.uk/rss/speeches",
       portal="https://www.bankofengland.co.uk/news/speeches"),
    # --- JPY / Bank of Japan ---
    _s("Bank of Japan", "Bank of Japan", "boj.or.jp", kind="rss",
       category="central_bank", zone="JPY", feed="https://www.boj.or.jp/en/rss/whatsnew.xml",
       portal="https://www.boj.or.jp/en/index.htm"),
    # --- CHF / Swiss National Bank ---
    _s("SNB Press", "Swiss National Bank", "snb.ch", kind="rss",
       category="central_bank", zone="CHF", feed="https://www.snb.ch/public/en/rss/news",
       portal="https://www.snb.ch/en/the-snb/mandates-goals/press-releases"),
    _s("SNB Speeches", "Swiss National Bank", "snb.ch", kind="rss",
       category="central_bank", zone="CHF", feed="https://www.snb.ch/public/en/rss/speeches",
       portal="https://www.snb.ch/en/services-events/speeches"),
    _s("SNB Press Releases", "Swiss National Bank", "snb.ch", kind="rss",
       category="central_bank", zone="CHF", feed="https://www.snb.ch/public/en/rss/pressrel",
       portal="https://www.snb.ch/en/news-publications/news"),
    # --- CAD / Bank of Canada ---
    _s("Bank of Canada", "Bank of Canada", "bankofcanada.ca", kind="rss",
       category="central_bank", zone="CAD", feed="https://www.bankofcanada.ca/feed/",
       portal="https://www.bankofcanada.ca/press/"),
    _s("Bank of Canada Press", "Bank of Canada", "bankofcanada.ca", kind="rss",
       category="central_bank", zone="CAD", feed="https://www.bankofcanada.ca/content_type/press-releases/feed/",
       portal="https://www.bankofcanada.ca/press/press-releases/"),
    _s("Bank of Canada Speeches", "Bank of Canada", "bankofcanada.ca", kind="rss",
       category="central_bank", zone="CAD", feed="https://www.bankofcanada.ca/content_type/speeches/feed/",
       portal="https://www.bankofcanada.ca/press/speeches/"),
    _s("Bank of Canada Publications", "Bank of Canada", "bankofcanada.ca", kind="rss",
       category="central_bank", zone="CAD", feed="https://www.bankofcanada.ca/content_type/publications/feed/",
       portal="https://www.bankofcanada.ca/publications/"),
    # --- AUD / Reserve Bank of Australia (CDN 403s python-requests: curl_cffi fallback) ---
    _s("RBA Media Releases", "Reserve Bank of Australia", "rba.gov.au", kind="rss",
       category="central_bank", zone="AUD", feed="https://www.rba.gov.au/rss/rss-cb-media-releases.xml",
       portal="https://www.rba.gov.au/media-releases/", max_age=45),
    _s("RBA Speeches", "Reserve Bank of Australia", "rba.gov.au", kind="rss",
       category="central_bank", zone="AUD", feed="https://www.rba.gov.au/rss/rss-cb-speeches.xml",
       portal="https://www.rba.gov.au/speeches/"),
    _s("RBA Bulletin", "Reserve Bank of Australia", "rba.gov.au", kind="rss",
       category="central_bank", zone="AUD", feed="https://www.rba.gov.au/rss/rss-cb-bulletin.xml",
       portal="https://www.rba.gov.au/publications/bulletin/"),
    _s("RBA Research Discussion Papers", "Reserve Bank of Australia", "rba.gov.au", kind="rss",
       category="central_bank", zone="AUD", feed="https://www.rba.gov.au/rss/rss-cb-rdp.xml",
       portal="https://www.rba.gov.au/publications/rdp/", max_age=90),
    _s("RBA Statement on Monetary Policy", "Reserve Bank of Australia", "rba.gov.au", kind="rss",
       category="central_bank", zone="AUD", feed="https://www.rba.gov.au/rss/rss-cb-smp.xml",
       portal="https://www.rba.gov.au/publications/smp/", max_age=100),
    # --- NZD / Reserve Bank of New Zealand ---
    _s("RBNZ News", "Reserve Bank of New Zealand", "rbnz.govt.nz", kind="rss",
       category="central_bank", zone="NZD", feed="https://www.rbnz.govt.nz/feeds/news",
       portal="https://www.rbnz.govt.nz/hub/news"),
    # --- SEK / Sveriges Riksbank ---
    _s("Riksbank Press", "Sveriges Riksbank", "riksbank.se", kind="rss",
       category="central_bank", zone="SEK", feed="https://www.riksbank.se/en-gb/rss/press-releases/",
       portal="https://www.riksbank.se/en-gb/press-and-published/notices-and-press-releases/"),
    _s("Riksbank Speeches", "Sveriges Riksbank", "riksbank.se", kind="rss",
       category="central_bank", zone="SEK", feed="https://www.riksbank.se/en-gb/rss/speeches/",
       portal="https://www.riksbank.se/en-gb/press-and-published/speeches-and-presentations/"),
    # --- INR / Reserve Bank of India ---
    _s("RBI Press", "Reserve Bank of India", "rbi.org.in", kind="rss",
       category="central_bank", zone="INR", feed="https://www.rbi.org.in/pressreleases_rss.xml",
       portal="https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx"),

    # ============================ MULTILATERAL ============================
    _s("BIS Hub", "Bank for International Settlements", "bis.org", kind="retired",
       category="multilateral", zone="GLB", feed="https://www.bis.org/doclist/reshub_papers.rss",
       portal="https://www.bis.org/innovation_hub/index.htm",
       note="Flux figé depuis le 2026-08-03 ; la BRI reste couverte par BIS WP, BIS FSI, BIS Press et BIS Central Bank Speeches."),
    _s("BIS WP", "Bank for International Settlements", "bis.org", kind="rss",
       category="multilateral", zone="GLB", feed="https://www.bis.org/doclist/wppubls.rss",
       portal="https://www.bis.org/wpapers/index.htm"),
    _s("BIS FSI", "Bank for International Settlements", "bis.org", kind="rss",
       category="multilateral", zone="GLB", feed="https://www.bis.org/doclist/bis_fsi_publs.rss",
       portal="https://www.bis.org/fsi/index.htm"),
    _s("BIS Press", "Bank for International Settlements", "bis.org", kind="rss",
       category="multilateral", zone="GLB", feed="https://www.bis.org/doclist/all_pressrels.rss",
       portal="https://www.bis.org/press/index.htm"),
    _s("ONS Release Calendar", "Office for National Statistics", "ons.gov.uk", kind="rss",
       category="multilateral", zone="GBP", feed="https://www.ons.gov.uk/releasecalendar?rss",
       portal="https://www.ons.gov.uk/releasecalendar"),
    _s("BLS Latest", "U.S. Bureau of Labor Statistics", "bls.gov", kind="rss",
       category="multilateral", zone="USD", feed="https://www.bls.gov/feed/bls_latest.rss",
       portal="https://www.bls.gov/schedule/news_release/"),
    _s("BIS Central Bank Speeches", "Bank for International Settlements", "bis.org", kind="rss",
       category="multilateral", zone="GLB", feed="https://www.bis.org/doclist/cbspeeches.rss",
       portal="https://www.bis.org/cbspeeches/index.htm"),
    _s("BEA Macro Releases", "U.S. Bureau of Economic Analysis", "bea.gov", kind="rss",
       category="multilateral", zone="USD", feed="https://apps.bea.gov/rss/rss.xml",
       portal="https://www.bea.gov/news/current-releases"),
    _s("Eurostat Euro Indicators", "Eurostat", "ec.europa.eu", kind="rss",
       category="multilateral", zone="EUR",
       feed="https://ec.europa.eu/eurostat/api/dissemination/catalogue/rss/en/statistics-update.rss",
       portal="https://ec.europa.eu/eurostat/web/main/news/euro-indicators"),
    _s("IMF Working Papers", "International Monetary Fund", "imf.org", kind="portal",
       category="multilateral", zone="GLB",
       feed="https://www.imf.org/en/Publications/RSS?language=eng&series=IMF%20Working%20Papers",
       portal="https://www.imf.org/en/Publications/WP"),

    # ============================ COMMERCIAL BANKS ============================
    # Live RSS -> auto-ingested.
    _s("ING THINK", "ING", "think.ing.com", kind="rss", category="commercial_bank", zone="EUR",
       feed="https://think.ing.com/rss/", portal="https://think.ing.com/"),
    _s("Wells Fargo Stories", "Wells Fargo", "wf.com", kind="rss", category="commercial_bank", zone="USD",
       feed="https://stories.wf.com/feed/", portal="https://stories.wf.com/"),
    # Server-rendered insight listings -> article-scraped (title + date + link).
    _s("Goldman Sachs", "Goldman Sachs", "goldmansachs.com", kind="article_scrape", category="commercial_bank", zone="USD",
       portal="https://www.goldmansachs.com/insights/",
       scrape={"url": "https://www.goldmansachs.com/insights", "base": "https://www.goldmansachs.com",
               "link_re": r"/insights/(articles|goldman-sachs-exchanges|talks-at-gs)/[a-z0-9]",
               "date_mode": "parent", "require_date": True, "min_title": 22}),
    _s("J.P. Morgan", "J.P. Morgan", "jpmorgan.com", kind="article_scrape", category="commercial_bank", zone="USD",
       portal="https://www.jpmorgan.com/insights",
       scrape={"url": "https://www.jpmorgan.com/insights", "base": "https://www.jpmorgan.com",
               "sitemap": "https://www.jpmorgan.com/US/en/sitemap.xml",
               "link_re": r"/insights/(global-research|markets-and-economy|outlook)/[a-z0-9-]+/[a-z0-9-]+$",
               "max_new": 12, "min_title": 12},
       note="La page /insights ne montre presque plus d'articles datés : lecture par le sitemap officiel "
            "(date = lastmod, jamais antérieure à la publication)."),
    _s("HSBC", "HSBC", "hsbc.com", kind="article_scrape", category="commercial_bank", zone="GLB",
       portal="https://www.gbm.hsbc.com/en-gb/insights",
       scrape={"url": "https://www.gbm.hsbc.com/en-gb/insights", "base": "https://www.gbm.hsbc.com",
               "link_re": r"/en-gb/insights/[a-z][a-z0-9-]{6,}$",
               "date_mode": "parent", "require_date": True, "min_title": 18}),
    # JS-gated / login-walled desks: linked for navigation, not auto-pulled.
    _s("SEB Research", "SEB", "research.sebgroup.com", kind="portal", category="commercial_bank", zone="SEK",
       portal="https://research.sebgroup.com/"),
    # Public insights are JS-rendered -> headless (Playwright). The login-walled
    # research.danskebank.com trade-call product is NOT scraped.
    _s("Danske Bank", "Danske Bank", "danskebank.com", kind="article_scrape", category="commercial_bank", zone="EUR",
       portal="https://danskebank.com/news-and-insights",
       scrape={"url": "https://danskebank.com/news-and-insights", "base": "https://danskebank.com",
               "link_re": r"/news-and-insights/[a-z][a-z0-9-]{8,}", "date_mode": "parent",
               "render": True, "wait": 4, "require_date": True, "min_title": 18,
               "exclude_re": r"buy-?back|managers'? transaction|transactions in connection|share repurchase"}),
    _s("MUFG Research", "MUFG", "mufgresearch.com", kind="portal", category="commercial_bank", zone="JPY",
       portal="https://www.mufgresearch.com/"),
    _s("Westpac IQ", "Westpac", "westpaciq.com.au", kind="portal", category="commercial_bank", zone="AUD",
       portal="https://www.westpaciq.com.au/"),
    _s("Nordea Research", "Nordea", "corporate.nordea.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://corporate.nordea.com/article/insights"),
    _s("Natixis CIB", "Natixis", "research.natixis.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://research.natixis.com/"),
    _s("Scotiabank GBM", "Scotiabank", "scotiabank.com", kind="portal", category="commercial_bank", zone="CAD",
       portal="https://www.gbm.scotiabank.com/en/insights.html"),
    _s("KBC Research", "KBC", "kbc.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.kbc.com/en/economics.html"),
    _s("UniCredit Research", "UniCredit", "unicreditgroup.eu", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.unicreditresearch.eu/"),
    _s("CIBC Economics", "CIBC", "economics.cibccm.com", kind="portal", category="commercial_bank", zone="CAD",
       portal="https://economics.cibccm.com/"),
    _s("Societe Generale", "Societe Generale", "societegenerale.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://wholesale.banking.societegenerale.com/en/insights/"),
    _s("Standard Chartered", "Standard Chartered", "sc.com", kind="portal", category="commercial_bank", zone="GLB",
       portal="https://www.sc.com/en/banking/banking-for-companies/financial-markets/insights/"),
    _s("Deutsche Bank Research", "Deutsche Bank", "db.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.dbresearch.com/"),
    _s("Barclays IB", "Barclays", "barclays", kind="portal", category="commercial_bank", zone="GLB",
       portal="https://www.cib.barclays/our-insights.html"),
    _s("BNP Paribas Research", "BNP Paribas", "bnpparibas.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://economic-research.bnpparibas.com/"),
    _s("Morgan Stanley Ideas", "Morgan Stanley", "morganstanley.com", kind="portal", category="commercial_bank", zone="USD",
       portal="https://www.morganstanley.com/ideas"),
    _s("Citi", "Citi", "citigroup.com", kind="portal", category="commercial_bank", zone="USD",
       portal="https://www.citigroup.com/global/insights"),
    _s("RBC Economics", "RBC", "rbc.com", kind="portal", category="commercial_bank", zone="CAD",
       portal="https://www.rbc.com/en/thought-leadership/economics/"),
    _s("TD Economics", "TD Bank", "td.com", kind="portal", category="commercial_bank", zone="CAD",
       portal="https://economics.td.com/"),
    _s("Credit Agricole Research", "Credit Agricole", "credit-agricole.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.credit-agricole.com/en/finance/economic-research"),
    _s("Nomura Research", "Nomura", "nomuraconnects.com", kind="portal", category="commercial_bank", zone="JPY",
       portal="https://www.nomuraconnects.com/focused-thinking/"),
    _s("Commerzbank Research", "Commerzbank", "commerzbank.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.commerzbank.com/en/hauptnavigation/presse/research/research.html"),
    _s("BBVA Research", "BBVA", "bbvaresearch.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://www.bbvaresearch.com/en/"),
    _s("Intesa Sanpaolo", "Intesa Sanpaolo", "group.intesasanpaolo.com", kind="portal", category="commercial_bank", zone="EUR",
       portal="https://group.intesasanpaolo.com/en/research"),
    _s("Lloyds Commercial Banking", "Lloyds Bank", "lloydsbank.com", kind="portal", category="commercial_bank", zone="GBP",
       portal="https://www.lloydsbankcommercial.com/insight/"),
    _s("NatWest Markets", "NatWest", "natwest.com", kind="portal", category="commercial_bank", zone="GBP",
       portal="https://www.natwest.com/corporates/insights.html"),
    _s("ANZ Research", "ANZ", "anz.com", kind="portal", category="commercial_bank", zone="AUD",
       portal="https://www.anz.com.au/institutional/insights/"),
    _s("NAB Markets", "National Australia Bank", "nab.com.au", kind="portal", category="commercial_bank", zone="AUD",
       portal="https://business.nab.com.au/markets/"),
    _s("Macquarie", "Macquarie", "macquarie.com", kind="portal", category="commercial_bank", zone="AUD",
       portal="https://www.macquarie.com/au/en/insights.html"),

    # ============================ FUNDS & ASSET MANAGERS ============================
    # Server-rendered insight listings -> article-scraped.
    _s("Man Institute", "Man Group", "man.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.man.com/insights",
       note="Liste chargée en JavaScript ; ni flux RSS ni date fiable dans les pages ou le sitemap : lien seulement."),
    _s("Robeco", "Robeco", "robeco.com", kind="article_scrape", category="fund", zone="GLB",
       portal="https://www.robeco.com/en-int/insights",
       scrape={"url": "https://www.robeco.com/en-int/insights", "base": "https://www.robeco.com",
               "link_re": r"/insights/20\d\d/\d{2}/[a-z]", "date_mode": "url",
               "require_date": True, "min_title": 20}),
    _s("Amundi Research", "Amundi", "amundi.com", kind="article_scrape", category="fund", zone="EUR",
       portal="https://research-center.amundi.com/",
       scrape={"url": "https://research-center.amundi.com/", "base": "https://research-center.amundi.com",
               "link_re": r"/article/[a-z]", "date_mode": "text", "dayfirst": True,
               "require_date": True, "min_title": 18}),
    # JS-gated / login-walled managers: linked for navigation, not auto-pulled.
    _s("BlackRock Investment Institute", "BlackRock", "blackrock.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.blackrock.com/corporate/insights/blackrock-investment-institute"),
    _s("PIMCO", "PIMCO", "pimco.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.pimco.com/en-us/insights"),
    _s("Schroders", "Schroders", "schroders.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.schroders.com/en/global/individual/insights/",
       note="Site protégé par un pare-feu anti-robot (pages rejetées, sitemap avec des lastmod réécrits en masse) : "
            "lien seulement."),
    _s("Invesco", "Invesco", "invesco.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.invesco.com/corporate/en/insights.html"),
    _s("Vanguard", "Vanguard", "vanguard.com", kind="portal", category="fund", zone="USD",
       portal="https://corporate.vanguard.com/content/corporatesite/us/en/corp/articles.html"),
    _s("Fidelity International", "Fidelity", "fidelityinternational.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.fidelityinternational.com/insights/"),
    _s("T. Rowe Price", "T. Rowe Price", "troweprice.com", kind="portal", category="fund", zone="USD",
       portal="https://www.troweprice.com/financial-intermediary/us/en/insights.html"),
    _s("Janus Henderson", "Janus Henderson", "janushenderson.com", kind="portal", category="fund", zone="GLB",
       portal="https://www.janushenderson.com/en-us/investor/insights/"),
    _s("Franklin Templeton", "Franklin Templeton", "franklintempleton.com", kind="portal", category="fund", zone="USD",
       portal="https://www.franklintempleton.com/articles"),
    _s("AllianceBernstein", "AllianceBernstein", "alliancebernstein.com", kind="portal", category="fund", zone="USD",
       portal="https://www.alliancebernstein.com/corporate/en/insights.html"),
    _s("State Street GA", "State Street Global Advisors", "ssga.com", kind="portal", category="fund", zone="USD",
       portal="https://www.ssga.com/us/en/intermediary/insights"),
    _s("Capital Group", "Capital Group", "capitalgroup.com", kind="portal", category="fund", zone="USD",
       portal="https://www.capitalgroup.com/advisor/insights.html"),
    _s("AQR", "AQR Capital", "aqr.com", kind="portal", category="fund", zone="USD",
       portal="https://www.aqr.com/Insights"),

    # ============================ ACADEMIC ============================
    _s("NBER", "National Bureau of Economic Research", "nber.org", kind="rss", category="academic", zone="USD",
       feed="https://www.nber.org/rss/new.xml", portal="https://www.nber.org/papers"),
    _s("Macro (NEP)", "RePEc / NEP", "repec.org", kind="rss", category="academic", zone="GLB",
       feed="https://nep.repec.org/rss/nep-mac.rss.xml", portal="https://nep.repec.org/"),
    _s("Finance (NEP)", "RePEc / NEP", "repec.org", kind="rss", category="academic", zone="GLB",
       feed="https://nep.repec.org/rss/nep-fmk.rss.xml", portal="https://nep.repec.org/"),
    _s("Monetary (NEP)", "RePEc / NEP", "repec.org", kind="rss", category="academic", zone="GLB",
       feed="https://nep.repec.org/rss/nep-mon.rss.xml", portal="https://nep.repec.org/"),
    _s("Central Banking (NEP)", "RePEc / NEP", "repec.org", kind="rss", category="academic", zone="GLB",
       feed="https://nep.repec.org/rss/nep-cba.rss.xml", portal="https://nep.repec.org/"),
    _s("Banking (NEP)", "RePEc / NEP", "repec.org", kind="retired", category="academic", zone="GLB",
       feed="https://nep.repec.org/rss/nep-ban.rss.xml", portal="https://nep.repec.org/",
       note="Liste NEP-BAN figée depuis le 2025-11-30 ; couvert par Central Banking (NEP) et Monetary (NEP)."),
    _s("PIIE", "Peterson Institute for International Economics", "piie.com", kind="rss", category="academic", zone="USD",
       feed="https://www.piie.com/rss/update.xml", portal="https://www.piie.com/research"),
    _s("Bruegel", "Bruegel", "bruegel.org", kind="article_scrape", category="academic", zone="EUR",
       portal="https://www.bruegel.org/publications",
       scrape={"url": "https://www.bruegel.org/publications", "base": "https://www.bruegel.org",
               "link_re": r"^/(analysis|policy-brief|working-paper|first-glance|comment|book|report|opinion)/[a-z0-9-]{8,}",
               "date_mode": "parent", "require_date": True, "min_title": 18},
       note="Le flux rss.xml est figé depuis le 2026-08-19 : la liste des publications est lue à la place."),
    _s("CEPR VoxEU", "Centre for Economic Policy Research", "cepr.org", kind="rss", category="academic", zone="GLB",
       feed="https://cepr.org/rss/vox-content", portal="https://cepr.org/voxeu"),
    _s("Elsevier/SSRN", "Elsevier / SSRN", "ssrn.com", kind="portal", category="academic", zone="GLB",
       portal="https://www.ssrn.com/"),

    # ============================ MACRO / FINANCIAL NEWS ============================
    # Live RSS news desks calibrated for macro research (rates, FX, inflation,
    # employment, central-bank policy). Each entry maps to a thematic tag so the
    # feed can be filtered by macro theme and linked to hub theses.
    _s("CNBC Markets", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="USD",
       feed="https://www.cnbc.com/id/100003114/device/rss/rss.html",
       portal="https://www.cnbc.com/markets/"),
    _s("CNBC Economy", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="USD",
       feed="https://www.cnbc.com/id/20910258/device/rss/rss.html",
       portal="https://www.cnbc.com/economy/"),
    _s("CNBC World", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.cnbc.com/id/100727362/device/rss/rss.html",
       portal="https://www.cnbc.com/world/"),
    _s("CNBC Europe", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="EUR",
       feed="https://www.cnbc.com/id/19794221/device/rss/rss.html",
       portal="https://www.cnbc.com/europe-news/"),
    _s("CNBC Asia", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="JPY",
       feed="https://www.cnbc.com/id/19832390/device/rss/rss.html",
       portal="https://www.cnbc.com/asia-news/"),
    _s("WSJ Markets", "Wall Street Journal", "wsj.com", kind="rss", category="macro_news", zone="USD",
       feed="https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",
       note="Ancien flux feeds.a.dj.com figé depuis janvier 2025 ; nouvelle adresse officielle Dow Jones.",
       portal="https://www.wsj.com/news/markets"),
    _s("WSJ World", "Wall Street Journal", "wsj.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://feeds.content.dowjones.io/public/rss/RSSWorldNews",
       note="Ancien flux feeds.a.dj.com figé depuis janvier 2025 ; nouvelle adresse officielle Dow Jones.",
       portal="https://www.wsj.com/news/world"),
    _s("Financial Times", "Financial Times", "ft.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.ft.com/?format=rss",
       portal="https://www.ft.com/markets"),
    _s("FT Global Economy", "Financial Times", "ft.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.ft.com/global-economy?format=rss",
       portal="https://www.ft.com/global-economy"),
    _s("MarketWatch", "MarketWatch", "marketwatch.com", kind="rss", category="macro_news", zone="USD",
       feed="https://feeds.content.dowjones.io/public/rss/mw_topstories",
       portal="https://www.marketwatch.com/"),
    _s("Seeking Alpha", "Seeking Alpha", "seekingalpha.com", kind="rss", category="macro_news", zone="USD",
       feed="https://seekingalpha.com/feed.xml",
       portal="https://seekingalpha.com/"),
    _s("Seeking Alpha Macro", "Seeking Alpha", "seekingalpha.com", kind="rss", category="macro_news", zone="USD",
       feed="https://seekingalpha.com/tag/wall-st-breakfast.xml",
       portal="https://seekingalpha.com/market-outlook"),
    _s("Seeking Alpha FX", "Seeking Alpha", "seekingalpha.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://seekingalpha.com/feed/market-outlook/forex",
       portal="https://seekingalpha.com/market-outlook/forex"),
    _s("Seeking Alpha Rates", "Seeking Alpha", "seekingalpha.com", kind="rss", category="macro_news", zone="USD",
       feed="https://seekingalpha.com/feed/investing-strategy/fixed-income",
       portal="https://seekingalpha.com/investing-strategy/fixed-income"),
    _s("Investing.com", "Investing.com", "investing.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/news.rss",
       portal="https://www.investing.com/"),
    _s("Investing Macro & Economy", "Investing.com", "investing.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/news_14.rss",
       portal="https://www.investing.com/news/economy"),
    _s("Investing Economic Indicators", "Investing.com", "investing.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/news_95.rss",
       portal="https://www.investing.com/news/economic-indicators"),
    _s("Investing Central Banks", "Investing.com", "investing.com", kind="retired", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/central_banks.rss",
       note="Flux Investing figé (dernier article 2016-10-24) ; couvert par Investing Forex, Investing Macro & Economy, Investing Economic Indicators et les flux officiels des banques centrales.",
       portal="https://www.investing.com/central-banks/"),
    _s("Investing Forex", "Investing.com", "investing.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/news_1.rss",
       portal="https://www.investing.com/news/forex-news"),
    _s("Investing FX Fundamental", "Investing.com", "investing.com", kind="retired", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/forex_Fundamental.rss",
       note="Flux Investing figé depuis le 2026-08-03 ; couvert par Investing Forex, Investing Macro & Economy, Investing Economic Indicators et les flux officiels des banques centrales.",
       portal="https://www.investing.com/analysis/forex"),
    _s("Investing Govt Bonds", "Investing.com", "investing.com", kind="retired", category="macro_news", zone="GLB",
       feed="https://www.investing.com/rss/bonds_Government.rss",
       note="Flux Investing figé depuis le 2026-08-03 ; couvert par Investing Forex, Investing Macro & Economy, Investing Economic Indicators et les flux officiels des banques centrales.",
       portal="https://www.investing.com/rates-bonds/"),
    _s("FXStreet Macro", "FXStreet", "fxstreet.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.fxstreet.com/rss/news",
       portal="https://www.fxstreet.com/news"),
    _s("ForexLive", "ForexLive", "forexlive.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.forexlive.com/feed/news",
       portal="https://www.forexlive.com/"),
    _s("Bloomberg Markets", "Bloomberg", "bloomberg.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://feeds.bloomberg.com/markets/news.rss", portal="https://www.bloomberg.com/markets"),
    _s("Bloomberg Economics", "Bloomberg", "bloomberg.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://feeds.bloomberg.com/economics/news.rss", portal="https://www.bloomberg.com/economics"),
    _s("The Economist Finance", "The Economist", "economist.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.economist.com/finance-and-economics/rss.xml",
       portal="https://www.economist.com/finance-and-economics"),
    _s("The Economist World", "The Economist", "economist.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.economist.com/the-world-this-week/rss.xml",
       portal="https://www.economist.com/the-world-this-week"),
    _s("FT Markets", "Financial Times", "ft.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.ft.com/markets?format=rss", portal="https://www.ft.com/markets"),
    _s("FT Currencies", "Financial Times", "ft.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.ft.com/currencies?format=rss", portal="https://www.ft.com/currencies"),
    _s("FT Central Banks", "Financial Times", "ft.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.ft.com/central-banks?format=rss", portal="https://www.ft.com/central-banks"),
    _s("FXStreet Analysis", "FXStreet", "fxstreet.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.fxstreet.com/rss/analysis", portal="https://www.fxstreet.com/analysis"),
    _s("Nasdaq Currencies", "Nasdaq", "nasdaq.com", kind="rss", category="macro_news", zone="GLB",
       feed="https://www.nasdaq.com/feed/rssoutbound?category=Currencies",
       portal="https://www.nasdaq.com/market-activity/currencies"),
    _s("CNBC Top News", "CNBC", "cnbc.com", kind="rss", category="macro_news", zone="USD",
       feed="https://www.cnbc.com/id/10000664/device/rss/rss.html", portal="https://www.cnbc.com/"),
    _s("Calculated Risk", "Calculated Risk", "calculatedriskblog.com", kind="rss", category="macro_news", zone="USD",
       feed="https://calculatedrisk.substack.com/feed",
       note="Le blog Blogger s'est arrêté le 2026-01-12 (« This is the End and a New Beginning ») ; suite sur Substack.",
       portal="https://www.calculatedriskblog.com/"),
]

# --- derived lookups -------------------------------------------------------
META = {s["name"]: s for s in CATALOG}


def rss_sources():
    """name -> feed url, for the ingester."""
    return {s["name"]: s["feed"] for s in CATALOG if s["kind"] == "rss" and s["feed"]}


def scrape_sources():
    """list of listing-scrape configs (legacy anchor scraper) for the ingester."""
    return [{"source_name": s["name"], **s["scrape"]} for s in CATALOG
            if s["kind"] == "scrape" and s["scrape"]]


def article_scrape_sources():
    """list of rich article-scrape configs (commercial banks / funds)."""
    return [{"name": s["name"], "zone": s["zone"], **s["scrape"]} for s in CATALOG
            if s["kind"] == "article_scrape" and s["scrape"]]


def category_of(source_name):
    s = META.get(source_name)
    return s["category"] if s else "academic"


def zone_of(source_name):
    s = META.get(source_name)
    return s["zone"] if s else "GLB"


def sources_in_category(category):
    return [s["name"] for s in CATALOG if s["category"] == category]
