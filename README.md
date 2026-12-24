<div align="center">

# Research Platform

**Local-First Macroeconomic & Quantitative Research Terminal**

*Aggregating central bank publications, sell-side desks, asset managers, multilateral institutions, academic papers, and macro news — scored locally with point-in-time governance and exposed over REST + MCP.*

[![Python](https://img.shields.io/badge/Python-3.10%2B-0F172A?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-1D4ED8?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite](https://img.shields.io/badge/Storage-SQLite%20%2B%20WAL-334155?style=flat-square&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Ollama](https://img.shields.io/badge/Local%20ML-Qwen3%20Embeddings-0F766E?style=flat-square)](https://ollama.com/)
[![Sources](https://img.shields.io/badge/Catalog-229%20Sources-1E293B?style=flat-square)](#data-catalog--provenance)
[![MCP](https://img.shields.io/badge/Agent%20Layer-32%20MCP%20Tools-0F172A?style=flat-square)](#api--mcp-surface)

[Interface Tour](#interface-tour) · [Architecture](#architecture) · [Core Capabilities](#core-capabilities) · [Data Catalog](#data-catalog--provenance) · [Quickstart](#quickstart) · [API & MCP](#api--mcp-surface) · [Security](#security--point-in-time-governance)

</div>

---

<p align="center">
  <img src="docs/assets/rp_feed_grid.png" alt="Research Platform — Feed Grid with currency sentiment strip, news drivers heatmap, and multi-facet filter bar" width="100%" />
  <br />
  <em>Main terminal view: 48-hour currency sentiment strip with 95% confidence intervals, news drivers monitor (volume heat in σ vs. 21-day baseline and directional reading), multi-facet command filters, and the research feed grid.</em>
</p>

---

## Overview

Macro traders and quantitative researchers face a severe signal-to-noise problem: central bank speeches, bank research notes, working papers, statistical releases, and financial news arrive continuously across dozens of incompatible formats and portals.

**Research Platform** consolidates this flow into a single local terminal built around four engineering principles:

- **One catalog as source of truth** — `backend/sources.py` defines **229 institutional and macro sources** across central banks, commercial banks, asset managers, multilateral bodies, academia, and macro press. Ingestion, filters, currency zones, and provenance all derive from it.
- **Local-first scoring with zero vendor lock-in** — The news engine (`horacle_news_1`) runs on local `qwen3-embedding:0.6b` vectors via Ollama to score theme, risk tone, importance, and currency direction, with calibrated confidence intervals rather than opaque black-box labels.
- **Strict point-in-time (`available_at`) discipline** — Every record tracks UTC timestamps, precision (`datetime`, `date`, `seen`, `suspect`), and earliest provable availability so downstream research and agent queries never leak future information.
- **Dual human + agent interface** — The browser UI handles fast visual scanning, PDF reading, and active labeling feedback; the FastAPI backend exposes **32 MCP capabilities** so LLM research workflows can search, cite (`[RP-xxxxxxxx]`), verify facts, and inspect briefs programmatically.

> **Current live corpus snapshot (local instance):** `40,534` documents indexed and scored across `183` active sources (`229` total catalog entries, including reference-only portals and retired feeds).

---

## Interface Tour

### 1. Feed Grid — Currency Sentiment & News Drivers

The primary **Feed** tab opens on two live quantitative summary strips above the dense research grid:

- **Currency strip (`Sens des devises dans les news, 48 h`)** — Net directional reading per G10/CNY bloc (`NZD`, `JPY`, `USD`, `CAD`, `CNY`, `CHF`, `GBP`, `EUR`, `AUD`) with signed score, 95% confidence interval, article count, full-text read rate, and explicit contradiction count (`en erreur, hors calcul`).
- **News drivers strip (`Moteurs de l'actualité, 48 h`)** — Tracks dominant macro regimes (Tariffs, Middle East, Energy, Inflation, Activity, Financial Stability, Domestic Politics, FX Intervention, Central Banks, Fiscal/Debt). Each tile reports volume heat (`σ` vs. its trailing 21-day share of flow) and directional polarity (e.g., *plus chaude*, *plus faible*, *restrictive*).
- **Filter bar** — Full Boolean search (`AND` / `OR` / `NOT` / `"exact phrase"`), author, DOI, domain/source, date range, horizon (`7D` to `ALL`), source type, thematic tag, currency region, FX pair, and risk tone, plus `SAVED`, `GRID`/`LISTE`, `SORT`, `CSV`, `SYNC`, `NOTER` (score), and `AUTO 30M`.

<p align="center">
  <img src="docs/assets/rp_feed_central_banks.png" alt="Research Platform — Feed filtered to Central Banks (ECB Press, Bank of Japan, RBA)" width="100%" />
  <br />
  <em>Filtering by <code>CENTRAL BANKS</code> isolates monetary authority output (ECB Press, Bank of Japan minutes &amp; Governor speeches, RBA discussion papers) with full-text availability badges (<code>Texte lu</code>) and mapped currency pairs.</em>
</p>

### 2. Master-Detail Preview — Engine Breakdown & Semantic Neighbours

Switching to **`LISTE`** opens a split master-detail workspace designed for fast triage without modal fatigue:

- **KPI header** — Importance score (`0–100`), trader interest (`0–5`), detected zones/currencies, FX pair mapping, and active scoring model identifier.
- **Direct actions** — Save to watchlist (`Sauvegarder`), open upstream source (`Ouvrir l'article source`), generate an on-the-fly **`fpdf2` PDF summary** (`Compte-rendu PDF`), or re-read full text (`Relire`).
- **Engine reading (`LECTURE DU MOTEUR`)** — Displays detected theme probabilities, currency-level directional scores, risk tone, and inline correction buttons (`▼` / `=` / `▲`) weighted 5× at the next model retraining cycle.
- **Semantic neighbours (`ARTICLES PROCHES`)** — Vector-similarity matches across the corpus (highlighting whether each match appeared *before* or *after* the current paper) to trace narrative propagation and avoid reacting to recycled news.

<p align="center">
  <img src="docs/assets/rp_feed_preview.png" alt="Research Platform — Master-detail preview of an ECB Press interview with Qwen3 engine breakdown and semantic neighbours" width="100%" />
  <br />
  <em>Split preview on an ECB Press interview: importance percentile, EUR/risk readings, inline active-learning correction controls, and chronologically tagged semantic neighbours across central banks and macro wires.</em>
</p>

### 3. Quant / Algo Research Center

The **`Quant / algo`** tab provides a dedicated academic feed powered by live **arXiv `q-fin`** queries (`q-fin.TR`, `q-fin.PM`, `q-fin.MF`, `cs.LG`, etc.). Papers are auto-tagged by asset class, strategy family, and quantitative method (Equities, Futures, Crypto, Volatility, Market-Making, Deep Learning, High-Frequency), with proxied inline PDF rendering limited strictly to `arxiv.org`.

<p align="center">
  <img src="docs/assets/rp_quant_algo.png" alt="Research Platform — Quant / algo tab browsing arXiv q-fin papers" width="100%" />
  <br />
  <em>Dedicated quantitative literature hub for sourcing systematic research and backtesting ideas directly from arXiv, isolated from the macro news strips.</em>
</p>

### 4. Source Comparator (`Comparateur`)

The **`Comparateur`** tab aggregates coverage volume, analyzed share, net risk tone, and positive/neutral/negative counts across institutions for any lookback window and set of monetary zones (e.g., `30 days`, `US,EU`). This makes institutional divergence immediately visible — for example, comparing BLS/BEA/Eurostat releases against ING THINK, ECB Press, or financial wires.

<p align="center">
  <img src="docs/assets/rp_comparateur.png" alt="Research Platform — Source Comparator across US and EU institutions over 30 days" width="100%" />
  <br />
  <em>Cross-institution comparison over 30 days for US &amp; EU zones: each card shows document count, analyzed coverage, net score, and signed polarity distribution.</em>
</p>

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Upstream Sources (229 Catalog Entries)"]
        RSS["170 Live RSS Feeds<br/>CBs · Wires · Releases"]
        SCR["7 Public Scrapers<br/>Static &amp; Playwright"]
        ARX["arXiv q-fin API<br/>Live Quant Search"]
        FF["ForexFactory JSON<br/>Weekly Calendar"]
    end

    subgraph Ingest["Ingestion &amp; Provenance Pipeline"]
        DEDUP["Cross-Source Dedup<br/>Hash · DOI · Jaccard ≥ 0.82"]
        FT["Full-Text Fetcher<br/>PDF → HTML → Abstract<br/>(SSRF-Guarded)"]
        PIT["UTC &amp; PIT Stamp<br/>available_at · precision"]
    end

    subgraph ML["Local ML &amp; Extraction Layer (Ollama)"]
        EMB["horacle_news_1<br/>qwen3-embedding:0.6b<br/>Theme · Tone · FX Dir."]
        DRV["Drivers Classifier<br/>Heat (σ) &amp; Polarity<br/>21d Rolling Baseline"]
        FACTS["Macro Facts &amp; Briefs<br/>Regex + Optional LFM-3<br/>Exact-Quote Verified"]
    end

    subgraph Store["Local Storage"]
        DB[("SQLite (WAL, mode 600)<br/>research.db")]
    end

    subgraph Serve["Serving Layer (127.0.0.1)"]
        API["FastAPI Backend (:8001)<br/>36 REST + 32 MCP Routes"]
        UI["Static Web Terminal (:3001)<br/>HTML / Vanilla JS"]
        PDF["On-Demand PDF Reports<br/>&amp; Watchlist Digest"]
    end

    RSS --> DEDUP
    SCR --> DEDUP
    DEDUP --> FT --> PIT --> DB
    DB --> EMB --> DRV --> DB
    DB --> FACTS --> DB
    DB --> API
    ARX --> API
    FF --> API
    API --> UI
    API --> PDF
```

---

## Core Capabilities

| Capability | Module | Description |
|---|---|---|
| **Unified Source Catalog** | `backend/sources.py` | Single registry of 229 sources (category, monetary zone, feed URL, portal URL, `rss` / `article_scrape` / `portal` / `retired`). |
| **Safe Scraping & Full-Text** | `backend/scrapers.py`, `backend/fulltext.py` | Static (`requests`) and client-rendered public pages (Playwright). Never bypasses login walls or paywalls; falls back cleanly to abstract. |
| **Cross-Source Deduplication** | `scripts/ingest.py` | Exact title hash, DOI match, and fuzzy token Jaccard (`≥ 0.82`) so multi-feed stories land once. |
| **News Engine (`horacle_news_1`)** | `backend/newsengine.py` | Local `qwen3-embedding:0.6b` vector scoring for importance, theme, risk tone, and per-currency direction, with 95% confidence intervals and contradiction detection (`error` label). |
| **Macro Drivers Monitor** | `backend/drivers.py` | Tracks 10 macro themes with volume heat (`σ` vs. 21-day history) and signed regime polarity. |
| **Macro Facts Extraction** | `backend/macrofacts.py` | Extracts prints, forecasts, consensus, previous values, and rate decisions. **Golden rule:** any fact whose exact verbatim quote does not contain `value` as written is rejected. |
| **Article Briefs** | `backend/articlebriefs.py` | Structured per-article sheets (facts, signed opinions, events, directional asset mentions) with local LLM gating (`LFM-3`) and strict exact-excerpt verification. |
| **FX Calls Extraction** | `backend/fxcalls.py` | Extracts published directional FX biases from bank/fund notes. Never fabricates entry, TP, or SL levels. |
| **Semantic Neighbours** | `backend/embedding_engine.py` | Vector similarity search returning chronologically tagged matches (`avant` / `après`) across the corpus. |
| **Boolean Search Engine** | `backend/search.py` | Supports `AND`, `OR`, `NOT`, parentheses, `"exact phrases"`, and `-term` exclusions across metadata and stored full text. |
| **PDF Reports & Digest** | `backend/reports.py`, `scripts/digest.py` | Generates `fpdf2` summary PDFs on demand and prints/emails daily watchlist sentiment digests. |

---

## Data Catalog & Provenance

All entries live in `backend/sources.py` (`CATALOG`). Exact breakdown of the current registry:

| By Category | Count | By Ingestion Mode | Count | Top Monetary Zones | Count |
|---|---:|---|---:|---|---:|
| Macro & Financial News | 86 | `rss` (live automated) | 170 | `GLB` | 76 |
| Central Banks | 57 | `portal` (linked, login/JS-gated) | 45 | `USD` | 45 |
| Commercial Banks | 34 | `article_scrape` (public insights) | 7 | `EUR` | 29 |
| Multilateral Institutions | 26 | `retired` (kept for provenance) | 7 | `CAD` | 15 |
| Funds & Asset Managers | 16 | | | `GBP` / `AUD` | 12 each |
| Academic & Think Tanks | 10 | | | `CHF` / `JPY` / `NZD` / `NOK` / `SEK` / `INR` | 10 / 9 / 7 / 7 / 6 / 1 |
| **Total** | **229** | **Total** | **229** | **Total** | **229** |

- **Central banks & statistical offices**: Fed (FEDS, IFDP, NY Liberty St, speeches, press), ECB, Bundesbank, Banque de France, Banco de España, Bank of England, Bank of Japan, SNB, Bank of Canada, Riksbank, RBA, RBI, BLS (CPI, PPI, JOLTS, Employment Situation, ECI), BEA, Eurostat, INSEE.
- **Multilateral & academic**: BIS (Hub, Working Papers, FSI, Speeches), IMF, NBER, RePEc/NEP, PIIE, Bruegel, SSRN.
- **Sell-side & buy-side**: ING Think, Wells Fargo, Goldman Sachs, J.P. Morgan, HSBC, Danske Bank, Amundi Research, Man Institute, Robeco, plus 45 reference-only institutional portals never scraped behind authentication.
- **To add a source**: append one row to `CATALOG` in `backend/sources.py`. Ingestion, filters, and the comparator pick it up automatically.

---

## Quickstart

### Prerequisites

- **Python 3.10+** (with dependencies in `requirements.txt`)
- **Ollama** (optional for browsing/ingestion, required for `qwen3-embedding:0.6b` scoring and optional `LFM-3` article briefs)
- **Playwright Chromium** (optional, only for client-rendered public scrapers): `playwright install chromium`

### 1. Install & Start Locally

```bash
git clone https://github.com/OptiWealthSolutions/Research-Platform.git
cd Research-Platform

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

./start.sh              # Starts backend (:8001), frontend (:3001), and 30-min ingest scheduler
# SCHED=0 ./start.sh    # Start API + UI only (no background scheduler)
# ./kill.sh             # Cleanly stop all three processes
```

- **Web Terminal**: `http://localhost:3001`
- **Interactive OpenAPI Docs**: `http://localhost:8001/docs`
- **MCP Capability Discovery**: `http://localhost:8001/.well-known/mcp-capabilities`

### 2. Run as macOS Background Services (`launchd`)

```bash
scripts/launchd/install.sh            # api :8001, web :3001, ingest every 30 min (auto-restart)
scripts/launchd/install.sh --remove   # uninstall services
```

Logs are written to `logs/{api,web,ingest}.log`. Do not run `./start.sh` simultaneously with `launchd` (port clash on `:8001` / `:3001`).

### 3. CLI Maintenance Scripts

```bash
python3 scripts/ingest.py                        # Pull all RSS/scrape feeds + dedup
python3 scripts/analyze.py --days 7              # Score recent documents
python3 scripts/macro_facts.py --days 7          # Extract verified macro facts (add --no-llm for regex-only)
python3 scripts/article_briefs.py --days 7       # Generate quote-checked structured briefs
python3 scripts/digest.py                        # Print daily watchlist digest (or email via SMTP env vars)
```

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `PYBIN` | system Python | Interpreter path used by `start.sh` / `launchd` |
| `API_PORT` / `WEB_PORT` | `8001` / `3001` | Localhost-bound ports |
| `INGEST_INTERVAL` | `1800` | Scheduler cadence in seconds (30 min) |
| `RP_DB_PATH` | `./research.db` | Custom absolute SQLite database path |
| `RP_EXTRA_ORIGINS` | *(empty)* | Extra allowed CORS origins |
| `ELSEVIER_API_KEY` | *(optional)* | Elsevier/Scopus API key for SSRN ingestion |
| `AB_LLM_MODEL` | `LFM-3` | Local Ollama model for structured article briefs |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `DIGEST_TO` | *(optional)* | Email delivery for `scripts/digest.py` |

---

## API & MCP Surface

Everything binds strictly to **`127.0.0.1`**.

### Core REST Endpoints

| Method & Path | Description |
|---|---|
| `GET /api/papers` | Paginated search (`search`, `author`, `doi`, `horizon_days`, `category`, `source`, `zone`, `pair`, `thematic_tags`, `sentiment`) |
| `GET /api/papers/{id}` | Single document metadata, full text availability, and scores |
| `GET /api/papers/{id}/neighbours` | Chronologically tagged semantic neighbours |
| `GET /api/papers/{id}/report` | Generated `fpdf2` PDF summary |
| `GET /api/papers/{id}/pdf` / `download` | Safe proxy for upstream article PDF |
| `POST /api/papers/{id}/label` | Active-learning correction for the news engine |
| `GET /api/news/zones` | 48h currency sentiment strip with 95% confidence intervals |
| `GET /api/news/drivers` | Macro driver heat (`σ`) and directional readings |
| `GET /api/compare` | Cross-institution coverage and tone comparison |
| `GET /api/sources` | Full 229-source provenance catalog and live counts |
| `GET /api/macro/facts` / `board` | Quote-verified macro prints, forecasts, and rate decisions |
| `GET /api/briefs` | Structured article sheets with verified verbatim excerpts |
| `GET /api/quant/meta` / `search` / `pdf` | Live arXiv `q-fin` search, tagging, and proxied PDF reader |
| `GET /api/events` | Upcoming ForexFactory weekly calendar (cached) |
| `GET /api/stats` / `health` | Corpus totals, sentiment distribution, and service health |

### MCP Layer (32 Capabilities)

Full schemas and conventions are documented in [`MCP_DOCUMENTATION.md`](MCP_DOCUMENTATION.md). Every capability is served at `<METHOD> /mcp/<name>` and discoverable via `GET /.well-known/mcp-capabilities`:

- **Retrieval & Citations**: `papers_search`, `search_by_keywords`, `papers_by_asset`, `papers_resolve`, `cite`, `paper_fulltext`, `get_paper_by_id`, `semantic_search`, `window_digest`, `link_thesis`
- **Macro Intelligence**: `news_zones`, `news_drivers`, `news_pulse`, `news_engine`, `macro_facts`, `macro_board`, `article_briefs`, `article_brief`, `articles_catalog`, `fx_calls`, `get_board`, `market_sentiment`, `get_events`
- **Institutions & Ops**: `get_sources`, `get_central_banks`, `get_by_institution`, `quant_search`, `quant_taxonomy`, `get_digest`, `get_stats`, `platform_health`, `ingest_trigger`

---

## Security & Point-in-Time Governance

- **Loopback-only binding & Host guard** — API and frontend bind strictly to `127.0.0.1` and enforce local `Host` headers. State-changing browser requests (`POST`/`PATCH`/`DELETE`) reject unknown `Origin` headers with `403`.
- **SSRF protection** (`backend/netguard.py`) — Outbound fetches allow `http://` and `https://` only, block private/loopback/link-local IP ranges, and re-validate every redirect hop.
- **Safe link & PDF handling** — Feed links are restricted to `http(s)` schemes; third-party PDFs are never rendered as HTML; arXiv PDF proxying is pinned exclusively to `arxiv.org`.
- **Database hygiene** — `research.db` is created with restrictive permissions (`0600`) and excluded from version control.
- **No fabricated market levels** — `fx_calls` infers directional bias only from text cues and scoring; entry, stop-loss, and take-profit levels are never invented.
- **Zero login-wall bypass** — Paywalled or authentication-gated research portals stay `portal` links for manual access.

---

## Repository Structure

```text
Research-Platform/
├── backend/
│   ├── main.py              # FastAPI app, REST endpoints, CORS & Host security
│   ├── mcp.py               # 32 MCP agent capabilities (/mcp/*)
│   ├── sources.py           # Unified 229-source provenance catalog
│   ├── newsengine.py        # horacle_news_1 (Qwen3 embeddings, confidence intervals)
│   ├── drivers.py           # Macro driver volume heat & polarity monitor
│   ├── macrofacts.py        # Quote-verified numeric fact extractor
│   ├── articlebriefs.py     # Structured per-article sheets + LLM verification
│   ├── embedding_engine.py  # Vector similarity & semantic neighbours
│   ├── scrapers.py          # Static & Playwright public insight scrapers
│   ├── fulltext.py          # PDF/HTML/abstract cascade extractor
│   ├── netguard.py          # SSRF guard & redirect validation
│   ├── quant.py             # Live arXiv q-fin search & PDF proxy
│   ├── fxcalls.py           # Published FX directional bias extractor
│   ├── reports.py           # On-demand fpdf2 PDF generator
│   └── search.py            # Boolean query parser (AND/OR/NOT/phrases)
├── frontend/
│   ├── index.html           # 3-tab terminal shell (Feed · Quant / algo · Comparateur)
│   ├── app.js               # State, filters, strips, preview & active learning UI
│   ├── style.css            # Terminal layout and component styles
│   └── horacle.{css,js}     # Shared UI chrome and navigation shell
├── scripts/
│   ├── ingest.py            # Feed ingestion + cross-source deduplication
│   ├── analyze.py           # Batch scoring pipeline
│   ├── macro_facts.py       # Macro facts catch-up CLI
│   ├── article_briefs.py    # Article briefs catch-up CLI
│   ├── digest.py            # Watchlist sentiment digest (stdout / SMTP)
│   ├── train_news.py        # Retraining horacle_news_1 with active feedback
│   ├── train_drivers.py     # Retraining macro drivers classifier
│   └── launchd/install.sh   # macOS launchd service manager
├── docs/
│   ├── assets/              # README UI screenshots
│   ├── FOURNISSEURS_DONNEES.md
│   └── RECHERCHE_INTERPRETATION_NEWS.md
├── tests/                   # Security, SSRF, dedup, macro facts, drivers & cache tests
├── MCP_DOCUMENTATION.md     # Complete MCP route schemas and conventions
├── start.sh / kill.sh       # Local process launchers
└── requirements.txt
```

---

## Testing

```bash
pytest -v
```

Test coverage in `tests/` verifies local host/origin security (`test_securite.py`), SSRF/PDF guards (`test_netguard_and_pdf.py`), news engine scoring (`test_newsengine.py`), macro driver logic (`test_drivers.py`), verbatim macro fact rules (`test_macrofacts.py`), article brief verification (`test_articlebriefs.py`), RSS fallbacks, response caching, and source health tracking.

---

## Additional Documentation

- **MCP Reference**: [`MCP_DOCUMENTATION.md`](MCP_DOCUMENTATION.md)
- **Data Providers Study (FR)**: [`docs/FOURNISSEURS_DONNEES.md`](docs/FOURNISSEURS_DONNEES.md)
- **News Interpretation Methodology (FR)**: [`docs/RECHERCHE_INTERPRETATION_NEWS.md`](docs/RECHERCHE_INTERPRETATION_NEWS.md)
- **Interactive API Spec**: `http://localhost:8001/docs` (when running locally)

---

*Built as a local-first research terminal. Data stays on your machine.*
