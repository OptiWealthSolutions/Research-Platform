# MCP documentation — Research Platform

HTTP tool layer for LLM agents, served by the FastAPI backend (`backend/mcp.py`, an `APIRouter`).
This file is generated from the live catalogue `GET /.well-known/mcp-capabilities`
(28 capabilities; `market_sentiment`, `semantic_search` and `quant_taxonomy` are not detailed
below yet) — the paths below are the real routes.

## Access

* API: `http://127.0.0.1:8001` (loopback only). Every capability: `<METHOD> /mcp/<name>`.
* Run as macOS services: `scripts/launchd/install.sh` (api :8001, web :3001, ingest every
  30 min; `--remove` to uninstall; logs in `logs/`).
* Stdio MCP server for Claude Code: `Models-Macro/src/research_mcp/server.py` (server
  `research-platform`, tools `rp_*`), a thin client over these routes.
* Browser requests: CORS is limited to the local UI origins (`WEB_PORT`, default 3001, plus
  `RP_EXTRA_ORIGINS`); state-changing requests (POST/PATCH/DELETE) from any other `Origin` get
  403. Non-browser clients (no `Origin`) are unaffected.

## Conventions

* **Time**: every timestamp is UTC (`...Z`). Stored naive UTC (`backend/timeutil.py`).
* **`published_precision`**: `datetime` (real time of day), `date` (only the day is reliable),
  `seen` (undated item, first-seen time), `suspect` (feed date in the future: kept for search,
  never point-in-time evidence).
* **`available_at`**: earliest instant the paper is proven to exist — `datetime`: publication;
  `date`: end of that UTC day, or ingestion time if earlier; `seen`: ingestion; `suspect`: null.
  Point-in-time cuts (`start` / `end`) and citation checks use it.
* **Reference**: `ref = RP-` + first 8 hex chars of the paper UUID. `papers_resolve` / `cite`
  accept a ref, an 8-hex prefix or the UUID; an ambiguous prefix is an error.
* **Boolean query `q`**: `AND`, `OR`, `NOT`, parentheses, `"exact phrase"`, `-term`;
  juxtaposition = AND; terms match at word start, case-insensitive (title, abstract, summary,
  tags; full text where stored).
* **Zones**: USD EUR GBP JPY CHF CAD AUD NZD (+ CNY, GLB). A zone filter matches the source's
  zone or a zone the paper is about (`area`). Pairs: `EURUSD` or `EUR/USD`.
* **Full text**: `paper_fulltext` tries direct PDF, PDF linked from the landing page, HTML article
  body, then title + abstract (`text_source = pdf | html | abstract`), stores it (200k chars max).
  Outbound fetches are SSRF-guarded (http/https only, no private/loopback/link-local hosts, every
  redirect hop re-checked).
* **FX calls**: `bias` is INFERRED from cue words in title + abstract with FinBERT as fallback
  (`bias_inferred: true`); a single currency is mapped to its market pair (USD/JPY, EUR/USD) with
  the sign adjusted. It is not the desk's recommendation; no entry/stop levels (proprietary).
* `sentiment_*`: risk tone from the news engine (§26), not a currency direction. `null` with label `error` when score and tone contradict each other.
* **Ingestion**: one pass at a time (file lock `.ingest.lock`); `ingest_trigger` returns
  `skipped_locked` when a pass is running; last pass summary in `.ingest_status.json`
  (`status`).
* **Macro facts** (`backend/macrofacts.py`, table `macro_facts`): numbers quoted in the articles
  (published prints, bank forecasts, consensus, previous prints, rate decisions). Each fact:
  `zone` (same codes as `fx_calls` / `area`), `geo` (statistical area inside the zone: `US`, `EA`,
  `DE`, `FR`, `ES`, `IT`, `UK`, `JP`, `JP-TKY` for Tokyo…), `indicator` (closed list
  `macrofacts.INDICATORS`), `kind` (`actual` `forecast` `consensus` `previous` `decision`), `value`,
  `unit` (`%` `bp` `k` `jobs` `index`), `period` (`YYYY`, `YYYY-MM`, `YYYY-Qn`, `YYYY-MM-DD`, null when
  the text gives none), `horizon` (forecasts), `quote` (exact excerpt ≤ 200 chars), `method`
  (`regex` | `llm`), `confidence`, `event_id` (ForexFactory event of the same zone, geo, indicator and
  UTC day; `/api/events` serves the same `id`). **Golden rule: a fact whose quote does not contain
  `value` as written is rejected** — no unit conversion (119,000 → `119000 jobs`, 119K → `119 k`), no
  sign added ("GDP drops 0.2%" is skipped). Computed at each ingestion pass for new papers; catch-up:
  `scripts/macro_facts.py --days N [--force] [--no-llm]`. LLM pass: LFM-3, at most
  `MF_MAX_LLM_PER_RUN` (default 15) papers with `impact_score ≥ MF_LLM_MIN_IMPACT` (60) where the
  rules found nothing; its JSON is schema-checked, then the golden rule, exact-excerpt and kind/quote
  checks apply. No price levels.
* **Article sheets** (`backend/articlebriefs.py`, tables `article_briefs`, `brief_items`): one sheet
  per article, written by a local LLM (LFM-3, `AB_LLM_MODEL` to change it) from the **text actually
  read**, then checked in code. `text_access` says what was read: `full` (PDF or article body),
  `paywall` (subscription page: title + feed abstract only), `abstract` (page unreadable: title +
  feed abstract). Items: `kind` = `fact` (a number written in the quote: `value`, `consensus`,
  `previous`; `surprise` = value − consensus only when one clause of the quote compares them) |
  `opinion` (forecast or view, always signed: `who` = bank, analyst or official named in the text,
  or the source itself for "we") | `event` (decision, speech, announcement); `assets` with a
  `direction` (`bullish` `bearish` `neutral`) **only when the quote names the asset and a
  directional word of that sign**; `driver`; `horizon` (only if written). Every `quote` is an
  exact excerpt of the text read; an item that breaks a rule is dropped (counted in `n_rejected`).
  Asset codes: FX pairs in market order as in `fx_calls` (`EUR/USD`, `USD/JPY`, `DXY` for the
  dollar), `XAU/USD` `XAG/USD` `WTI` `BRENT` `NATGAS` `COPPER`, indices `SPX` `NDX` `DJI` `DE40`
  `UK100` `FR40` `EU50` `JP225` `HK50`. A sheet's article stance per asset (`stances`) comes from
  its signed opinions. The text tone (`tone`, EmbeddingProp, the engine that replaced FinBERT) is a
  tone, never an opinion.
  **Importance 1-3**, computed in code: points = source rank (central bank, statistical office,
  multilateral 2; major press, wire, bank / fund research 1; aggregators — Seeking Alpha,
  Investing.com, FXStreet, ForexLive, Nasdaq — 0, or 1 when the page carries a Reuters byline) +
  surprise vs consensus (large ≥ max(0.2, 10 % of consensus) 2, small 1) + market driver (rates,
  inflation, growth, labour, risk, energy, metals, liquidity, fx_policy with a macro word in the
  quote, or a traded asset named: 1) + novelty (first report: 1); 3 if ≥ 4, 2 if 2-3, else 1. An
  item with no zone and no traded asset (a company, a foreign economy) scores 0. **Dedup**: items
  join the group of the earliest earlier item (≤ 72 h) reporting the same thing (same number and
  indicator / words, or same holder and asset for an opinion); a group's importance is its best
  member's points + 1: **the number of reprises never counts**. Gate before the LLM: academic
  sources, dataset listings, single-company news and texts without macro words are not sent
  (`status` `gated`, `reason`). Processing: newest first, in the background after each ingestion
  pass (budget `BRIEFS_BUDGET_MIN`, default 25 min; lock `.briefs.lock`; a slow or absent LLM
  never blocks ingestion); catch-up `scripts/article_briefs.py --days 7 [--budget-min M] [--max N]`;
  per-pass cost (seconds per article, volume) appended to `logs/article_briefs.jsonl`.
* **Events**: ForexFactory weekly JSON (this week + next week), 1 h memory cache, last good copy
  per file kept in `.events_cache.json` (the feed rate-limits with HTTP 429; next week appears
  late in the week). No hand-typed fallback calendar.

## Capabilities

### 1. `GET /mcp/papers_search`

Search stored research (central banks, desks, funds, multilateral, academic, news) with filters and an optional boolean query.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `horizon_days` | integer |  | Last N days (1-3650). |
| `start` | string |  | Window start, UTC (overrides horizon_days). |
| `end` | string |  | Window end, UTC (default now). Point-in-time cut. |
| `categories` | array<string> |  | Union of: central_bank, commercial_bank, fund, multilateral, academic, macro_news. |
| `zone` | string |  | USD EUR GBP JPY CHF CAD AUD NZD SEK INR GLB (source zone or paper area). |
| `sentiment` | string (positive / negative / neutral) |  |  |
| `pair` | string |  | EURUSD or EUR/USD. |
| `thematic_tags` | array<string> |  |  |
| `min_importance` | integer |  | 0-10: impact_score >= 10 x value. |
| `source_kind` | string (rss / scrape / article_scrape / portal) |  |  |
| `source` | string |  | Source name substring. |
| `q` | string |  | Boolean query: AND OR NOT ( ) "phrase", -term; juxtaposition = AND. |
| `sort` | string (date / impact) |  |  |
| `skip` | integer |  |  |
| `limit` | integer |  | <= 200 |

### 2. `GET /mcp/search_by_keywords`

Same as papers_search with a mandatory boolean query.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `horizon_days` | integer |  | Last N days (1-3650). |
| `start` | string |  | Window start, UTC (overrides horizon_days). |
| `end` | string |  | Window end, UTC (default now). Point-in-time cut. |
| `categories` | array<string> |  | Union of: central_bank, commercial_bank, fund, multilateral, academic, macro_news. |
| `zone` | string |  | USD EUR GBP JPY CHF CAD AUD NZD SEK INR GLB (source zone or paper area). |
| `sentiment` | string (positive / negative / neutral) |  |  |
| `pair` | string |  | EURUSD or EUR/USD. |
| `thematic_tags` | array<string> |  |  |
| `min_importance` | integer |  | 0-10: impact_score >= 10 x value. |
| `source_kind` | string (rss / scrape / article_scrape / portal) |  |  |
| `source` | string |  | Source name substring. |
| `q` | string | yes | Boolean query: AND OR NOT ( ) "phrase", -term; juxtaposition = AND. |
| `sort` | string (date / impact) |  |  |
| `skip` | integer |  |  |
| `limit` | integer |  | <= 200 |

### 3. `GET /mcp/papers_by_asset`

Papers about an asset class (keyword match).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `asset` | string (FX / Rates/Bonds / Equities / Commodities / Crypto / Volatility / Futures) | yes |  |
| `horizon_days` | integer |  | Last N days (1-3650). |
| `start` | string |  | Window start, UTC (overrides horizon_days). |
| `end` | string |  | Window end, UTC (default now). Point-in-time cut. |
| `categories` | array<string> |  | Union of: central_bank, commercial_bank, fund, multilateral, academic, macro_news. |
| `zone` | string |  | USD EUR GBP JPY CHF CAD AUD NZD SEK INR GLB (source zone or paper area). |
| `sentiment` | string (positive / negative / neutral) |  |  |
| `pair` | string |  | EURUSD or EUR/USD. |
| `thematic_tags` | array<string> |  |  |
| `min_importance` | integer |  | 0-10: impact_score >= 10 x value. |
| `source_kind` | string (rss / scrape / article_scrape / portal) |  |  |
| `source` | string |  | Source name substring. |
| `q` | string |  | Boolean query: AND OR NOT ( ) "phrase", -term; juxtaposition = AND. |
| `sort` | string (date / impact) |  |  |
| `skip` | integer |  |  |
| `limit` | integer |  | <= 200 |

### 4. `GET /mcp/papers_resolve`

Resolve citation refs (RP-xxxxxxxx, prefix or uuid) to papers.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `refs` | string | yes | Comma-separated refs. |

### 5. `GET /mcp/cite`

Frozen citation record of a paper (ref, institution, dates, url, excerpt) for a thesis or report.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `paper_id` | string | yes |  |

### 6. `GET /mcp/paper_fulltext`

Full text of a paper (PDF or article body), fetched once and stored.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `paper_id` | string | yes |  |
| `max_chars` | integer |  | default 20000, ≤ 200000 |
| `refresh` | boolean |  | fetch again |

Accepts the `ref` of `articles_catalog` (`RP-xxxxxxxx`), an 8-hex prefix or the UUID. Answer:
`ref`, `title`, `text_source` (`pdf` | `html` | `abstract`), `chars`, `truncated`, `text`, `url`,
`fetched_at`. An article listed `unread` in the catalogue is fetched on this first call and
stored; one listed `gated` (paywall) returns title + feed abstract only (`text_source = abstract`):
nothing more can be read there.

### 7. `GET /mcp/get_paper_by_id`

One paper with full metadata.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `paper_id` | string | yes |  |

### 8. `GET /mcp/window_digest`

Counts and top papers of a UTC window by zone and category (report collection).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `start` | string | yes | Window start, UTC (overrides horizon_days). |
| `end` | string |  | Window end, UTC (default now). Point-in-time cut. |
| `zones` | string |  |  |
| `per_zone` | integer |  |  |

### 9. `GET /mcp/platform_health`

Per-source freshness, document count, last ingestion error and, for a source in trouble, where to
fix it (`backend/sourcehealth.py`, same rows as `/api/health`).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `detailed` | boolean |  | per-source rows (default true) |

Each row: `name`, `kind` (`rss` `scrape` `article_scrape` `portal` `retired`), `category`, `zone`,
`last_published`, `days_since_last`, `max_age_days`, `status`, `total_docs`, `last_error`, `fix`,
`note`, `feed`, `portal`.

* `status`: `healthy` (newest item ≤ max(7, max_age/4) days), `warning` (≤ `max_age_days`),
  `error` (older, or nothing stored). `max_age_days` is the source's cadence (30 by default; 60-100
  for monthly / quarterly publications such as the RBA Statement on Monetary Policy). `portal`
  (link-only desk) and `retired` (feed dead upstream, kept for the rows already stored; `note` says
  why and what replaces it) are never errors and are not counted.
* `fix` (error / warning only): where to look — module, configuration entry and the command that
  tests the source alone, e.g. `/opt/anaconda3/bin/python3 scripts/ingest.py --only "Fed Press"
  --no-analyze`. Horacle Orchestrator shows it as is in its freshness guard.
* `counts`: `ingested_sources`, `error`, `warning`, `portal`, `retired`; `overall` = `error` when
  more than a quarter of the ingested sources are in error, `degraded` with any error or warning.

### 10. `GET /mcp/get_stats`

Database counts.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `horizon_days` | integer |  | Last N days (1-3650). |

### 11. `GET /mcp/get_sources`

Provenance catalogue.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `detailed` | boolean |  |  |

### 12. `GET /mcp/get_central_banks`

Central-bank output by monetary zone.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `days` | integer |  |  |
| `per_zone` | integer |  |  |

### 13. `GET /mcp/get_by_institution`

Recent papers grouped by institution for a category.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `category` | string | yes |  |
| `days` | integer |  |  |
| `per` | integer |  |  |

### 14. `GET /mcp/fx_calls`

Directional FX stances of bank/fund notes (no levels).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `days` | integer |  |  |
| `pair` | string |  |  |
| `category` | string |  |  |

### 15. `GET /mcp/get_board`

Mean FinBERT sentiment by currency bloc.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `days` | integer |  |  |

### 16. `GET /mcp/get_events`

Upcoming high-impact events (ForexFactory).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `limit` | integer |  |  |
| `include_medium` | boolean |  |  |

### 17. `GET /mcp/quant_search`

arXiv q-fin search.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `q` | string |  |  |
| `asset` | string |  |  |
| `strategy` | string |  |  |
| `sort` | string |  |  |
| `limit` | integer |  |  |

### 18. `POST /mcp/get_digest`

Net sentiment over a list of paper ids.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `ids` | array<string> | yes |  |

### 19. `POST /mcp/link_thesis`

Tag a paper with a Horacle thesis id (backlink).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `paper_id` | string | yes |  |
| `thesis_id` | string | yes |  |

### 20. `POST /mcp/ingest_trigger`

Start one ingestion pass (no-op if one is running).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `analyze` | boolean |  |  |

### 21. `GET /mcp/macro_facts`

Numbers quoted in articles, each with its exact quote. Same body at `GET /api/macro/facts`
(which also returns the `indicators` dictionary).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `zone` | string |  | USD EUR GBP JPY CHF CAD AUD NZD CNY SEK NOK INR MXN |
| `indicator` | string |  | one of `macrofacts.INDICATORS` (422 otherwise) |
| `kind` | string |  | actual, forecast, consensus, previous, decision |
| `geo` | string |  | US EA DE FR ES IT NL BE UK JP JP-TKY CH CA AU NZ CN SE NO IN MX |
| `days` | integer |  | 1-730, default 30 (paper publication date) |
| `paper_id` | string |  |  |
| `limit` | integer |  | ≤ 2000, default 200 |

### 22. `GET /mcp/macro_board`

Per zone / geo / indicator / unit: `last_actual` (latest period; `confirmations`, `conflicts`),
`consensus` (same period), `surprise` = actual − consensus (same period and unit only),
`previous`, `decision`, `forecasts` per target period (latest forecast of each institution;
`median`, `dispersion` = max − min, `count`, `institutions`, quoted `values`). Median, dispersion and
surprise are the only computed numbers; the response repeats this in `method`. `coverage` lists the
indicator families present per zone. Same body at `GET /api/macro/board`.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `days` | integer |  | 1-365, default 14 |
| `zones` | string |  | comma-separated, e.g. `USD,EUR,GBP,JPY` |

### 23. `GET /mcp/article_briefs`

What the articles of a window say, sorted for analysis: **groups** of articles reporting the same
thing, sorted by `importance` (3 → 1) then by latest date; each group gives `headline` (quote of its
best item), `kind`, `who`, `zones`, `assets` (`directions_written`), `first_seen` / `last_seen`,
`n_sources`, `sources` (ref, source, institution, `source_tier`, `text_access`, url) and `items`
(every item with its exact `quote`, `value` / `consensus` / `previous` / `surprise`, `horizon`,
`first_report`, ref and url of its article). **`desk_consensus`** per asset: latest view of each desk
(bank, fund, central bank, multilateral) in the window — `bullish`, `bearish`, `neutral`, `holders`,
`desk_net` = (bullish − bearish) / holders, `views` (holder, view, quote, ref) — then `tone` (mean
EmbeddingProp tone of the articles citing the asset) and `gap_desk_minus_tone` (a flag, not a
signal); press and unnamed authors go to `other_views`. `coverage`: sheets of the window by
`status` and `text_access`, articles in the window. `method` repeats the rules. Same body at
`GET /api/briefs`.

Point-in-time: only items whose article was available (`available_at`) at `end`; group membership
and `first_report` depend only on earlier items. `strict=true` also requires the sheet to have been
written by `end` (backtests).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `hours` | number |  | window length, default 24 (72 = 3 d, 168 = 7 d) |
| `days` | number |  | window in days (overrides `hours`) |
| `zone` | string |  | USD EUR GBP JPY CHF CAD AUD NZD CNY SEK NOK INR MXN GLB |
| `asset` | string |  | `EUR/USD`, `USD/JPY`, `DXY`, `XAU/USD`, `WTI`, `SPX`… (`EURUSD`, `gold` accepted) |
| `min_importance` | integer |  | 1-3, default 1 |
| `kinds` | string |  | comma-separated subset of `fact,opinion,event` |
| `end` | date-time |  | window end, UTC, default now |
| `strict` | boolean |  | default false |
| `max_groups` | integer |  | ≤ 200, default 60 |

Example: `GET /mcp/article_briefs?zone=GBP&hours=24&min_importance=2`.

### 24. `GET /mcp/article_brief`

One article's sheet: `text_access`, `chars_read`, `status` (`ok` `empty` `gated` `invalid`),
`zones`, `assets`, `stances`, `novelty` (`new` | `repeat`), `importance`, `tone`, `model`,
`llm_seconds`, `n_rejected`, `items`.

| Parameter | Type | Required | Description |
|---|---|---|---|
| `paper_id` | string | ✓ | uuid, `RP-xxxxxxxx` ref or prefix |

### 25. `GET /mcp/articles_catalog`

Every article of the last N hours, one line each, so that an analysis LLM (Claude, Gemini) picks
the 20-40 worth reading and then reads them with `paper_fulltext`. No LLM in the selection: the
score comes from the news engine (`backend/newsengine.py`).

| Parameter | Type | Required | Description |
|---|---|---|---|
| `hours` | number |  | window, default 24, ≤ 168 |
| `format` | string |  | `json` (default) or `csv` |
| `min_score` | number |  | 0-100, default 0 (every article) |
| `types` | string |  | comma-separated subset of the types below |
| `zone` | string |  | keep articles naming this zone (USD EUR GBP JPY CHF CAD AUD NZD CNY…) |
| `collapse` | boolean |  | one line per duplicate group (best rank), other refs in `also` |
| `ticker` | string |  | `USD`, `EURUSD`, `DXY`: impact measured on those currencies, articles about them; `NAS100`, `XAUUSD`, `WTI`…: articles naming the asset, importance alone |
| `min_sel` | number |  | 0-100, default 0; 85 = top 15 % of the reference flow |
| `limit` | integer |  | ≤ 6000, default all; `coverage.truncated` counts what was cut |
| `end` | date-time |  | window end, UTC (default now); point-in-time cut on `available_at` |

**CSV columns** (sorted by `sel`, then score, then date; the members of a duplicate group are adjacent):

| Column | Meaning |
|---|---|
| `rank` | position |
| `ref` | `RP-xxxxxxxx`, give it to `paper_fulltext` |
| `sel` | rank for reading 0-100 (below) |
| `score` | importance 0-100 (below) |
| `type` | `data` release · `cb` central bank · `policy` fiscal / political / trade · `flows` risk, positioning · `supply` commodity supply · `geo` geopolitics · `opinion` signed view (bank / fund research, outlook, preview, price forecast) · `market` market move · `research` working paper · `company` single company · `other` |
| `themes` | 3 most probable themes with their probability |
| `zones` | currencies / countries / central banks named in title, abstract and start of text (+ zone of a central-bank source) |
| `assets` | FX pairs, DXY, XAU/USD XAG/USD WTI BRENT NATGAS COPPER, SPX NDX DJI DE40 UK100 FR40 EU50 JP225 HK50 named in the same text |
| `access` | `full` (text stored) · `abstract` (only the feed abstract exists) · `gated` (paywall: title + abstract) · `unread` (not fetched yet; `paper_fulltext` fetches it) |
| `chars` | characters readable (full text, else abstract) |
| `src` `cat` `tier` | source, category (`central_bank` `commercial_bank` `fund` `multilateral` `academic` `macro_news`), rank 1 official · 2 major press / desk · 3 aggregator |
| `pub` | `available_at`, UTC |
| `grp` `dup_n` | duplicate group (ref of the first report) and its size, empty when alone |
| `title` `url` | |

JSON: `window`, `filters`, `coverage` (`articles`, `embedded`, `embed_seconds`, `embed_model`,
`embed_error`, counts by `access` and `type`), `articles` (same fields plus `published`,
`institution`, `raw`, `themes` with cosines), `method`.

**Score.** `score` is the importance given by the news engine (below), `score_basis: "moteur"`. An
article not read yet gets a stand-in (cosine to prototype sentences, `score_basis: "prototypes"`, another
scale). `fx` gives the direction of each currency named, `read` the status and what was read. Dataset
listings (Eurostat "Dataset: updated structure") get 0. A ranking aid: the reading LLM decides.

**Rank for reading (`sel`).** Each article gets three percentiles against a fixed reference (the
readings of the current model over the period of its scale, `coverage.selection`): importance,
impact (largest `|z|` among the currencies read; with `ticker`, the `|z|` of its currencies, 0 when
none is read) and risk tone (`|score|`). `sel` is the percentile of the mean of the first two;
`pcts` gives all three. Fixed reference: `sel` 85 means the same thing every day (top 15 % of the
flow). An asset the engine does not read (index, gold, oil): importance alone, `pcts.impact` null.

The risk tone is shown, not counted. Measured on 823 labelled articles (human importance ≥ 60 = important,
17 % of them): top 15 % by importance alone, 49 % important;
by importance and impact, 47 %, every one of them about a currency; by importance, impact and risk
tone, 37 %; by risk tone alone, 18 %. The importance head was trained on these labels: its figures
are in-sample and flatter it; the gap with the tone is too wide to come from that alone.

For a daily: `hours=24&min_sel=85&collapse=true&limit=30`. A weekday holds 100 to 180 events at
85 or more (one line per event), a weekend day about 10 to 20: the limit keeps the best.

**Duplicates.** Same title, or cosine to the group's *first* report ≥ 0.85 (≥ 0.60 when the two
titles share a number such as `2.2%`, ≥ 0.75 when their article sheets share a group), within
48 h. Comparing with the first report only avoids chains of loosely related headlines.

**If Ollama is down** the catalogue still answers (by date), `score` empty and
`coverage.embed_error` set.

Example: `GET /mcp/articles_catalog?hours=24&format=csv&min_sel=85&collapse=true&limit=30`, then
`GET /mcp/paper_fulltext?paper_id=RP-xxxxxxxx` for each pick.

### 26. News engine: `GET /mcp/news_zones`, `GET /mcp/news_pulse`, `GET /mcp/news_engine`, `POST /mcp/news_score`

`backend/newsengine.py`. One reading per article, Qwen3 embeddings only (`qwen3-embedding:0.6b`,
1024 d, frozen, Ollama), no generative model: importance 0-100, theme (18), risk tone, direction of
each currency named. The currency question is asked on the sentences that name it. Reading comes
first (`backend/reader.py`: text of the free articles, paywalls marked, never bypassed).

**Rule: score and tone always agree, otherwise it is an error.** The label is derived from the score;
the sign is read twice (classifier and regression); in a headline about one pair both sides come from
the reading of its first currency, with opposite signs; a headline that writes the opposite move counts as a contradiction. An
error has no score, label `error`, is left out of every average and is counted. Writing a
contradictory `sentiment_score` / `sentiment_label` raises `ScoreToneMismatch`.

| Route | Answer |
|---|---|
| `news_zones?hours=48` | per currency: `net` with its 95 % interval `lo` / `hi` (`err` = half of it), `sign` (+1 / -1 only when the interval leaves zero out, 0 = sign not established), `label` (hausse, baisse, partagé, trop peu), `risk`, `coverage` (texts read, extracts, paywalls), `up` / `down` (articles that carry it), `themes` (share against its own past), `attention`, `history` by day, `vs_past` (10 days at least), `errors` |
| `news_pulse?days=14` | per currency, hour by hour: `net` of the last 24 h, `lo` / `hi`, `sign`, `z` (distance to its own past in standard deviations, 10 days of past at least) and `extremes` (first hour beyond 2 standard deviations, sign established, with the headlines that carry it) |
| `news_engine?days=7` | articles read, scored, in error, measures of the model in cross-validation |
| `news_score` | body `{"items": [{"title", "text", "source"}]}`, 200 at most: the same reading for another project (the Hub), drivers included |

Also: `GET /api/papers/{id}/neighbours` (closest articles in our space), `POST /api/papers/{id}/label`
(correction by the reader, weight 5 in the next training).

**Training.** `scripts/train_news.py` prints the cross-validation, `--publish` writes
`backend/newsengine_data/model.npz`. Labels: `newsengine_data/labels.json` (one annotator, title and
start of abstract) and the corrections of `news_labels`. Directions also learn from 2 265 forex headlines of 2023
labelled by people (zenodo.org/record/7976208, weight 0.1, not versioned). Measures of 2026-12-12 (827 articles,
903 article-currency pairs), 95 % intervals resampled by article:

| Reading | Measure | 95 % interval | Verdict |
|---|---|---|---|
| theme | 74.0 % right | 70.9 to 77.0 | established |
| currency | 73.3 % right, +16.0 points on "no direction" | +12.6 to +19.4 | established |
| stated direction | right 70.1 % of the time | 65.1 to 74.8 | established |
| stated direction | opposite 8.7 % of the time | 5.9 to 12.0 | |
| risk tone | 72.4 % right, +2.8 points on "neutral" | -0.6 to +6.2 | **not established: the interval holds zero** |

**Interval of a net.** Articles on one subject in the same 6 hours, or of one outlet, are not independent:
the variance is clustered both ways. Checked on two random halves of the outlets: the gap between the
halves is covered 95.6 % of the time (the former 90 % margin covered 77 %).

**One scale for every article.** `fx.<currency>.z` = score x importance, in multiples of the usual article of
that currency (root mean square over 2026-11-25 to 2026-12-12, stored in the model file, so the same article
keeps the same value). No centring: the sign never changes. `pct` = rank of the importance on the same period.

**Link with prices** (2026-12-12). Net of the last 24 h against the move of the currency index: same day, rank
correlation +0.37 [+0.12 ; +0.61] on our articles (12 days), +0.38 [+0.24 ; +0.50] on the 2023 headlines (57 days).
Next day: +0.10 [-0.09 ; +0.25] and -0.06 [-0.20 ; +0.08], not established. The engine describes a move, it does
not announce one. To run again as the history grows: Hub, `scripts/news_vs_indices.py`.

### 27. Drivers of the news: `GET /mcp/news_drivers`

`backend/drivers.py`. An article does not move a price; the idea behind it does. Each article is read for
its **drivers**, a closed list labelled by hand, each with a direction of its own:

| Code | Driver | + | - | Zone |
|---|---|---|---|---|
| `cb` | central bank | tighter | easier | currency |
| `inf` | inflation | hotter | cooler | currency |
| `act` | activity | stronger | weaker | currency |
| `fis` | budget and debt | slippage | consolidation | currency |
| `pol` | domestic politics | instability | stabilisation | currency |
| `fxi` | FX intervention | supports the currency | weakens it | currency |
| `trade` | tariffs | tightening | easing | world |
| `geo.me` | Middle East | escalation | de-escalation | world |
| `nrj` | energy | tighter supply | ample supply | world |
| `fin` | financial stability | stress | relief | world |

`geo.ru`, `geo.as`, `geo.ot` exist in the list but are left out of the model (fewer than 50 labelled examples).
**The direction is that of the driver, never that of a price.**

Reading: presence = logistic regression per driver on the article vector (threshold chosen out of fold on F1),
3 drivers at most per article. Direction = one question per driver and zone, embedded like the currency
question ("Does this financial news point to tighter monetary policy in the US dollar (USD) area, to easier
monetary policy, or to neither?"), read by a 3-class head and a ridge head: they must agree, otherwise the
reading is an `error`, as for currencies. **A direction is published only for a driver whose direction beats
the constant answer out of fold (lower bound of the 95 % interval above the base rate)**; elsewhere the
reading carries `"sens": false` and no score.

In each reading (`news_read.drivers`, `articles_catalog.articles[].drivers`, CSV column `drv`):
`{"d": "cb", "z": "USD", "p": 0.97, "score": 0.8, "label": "positive", "check": 0.6}`. CSV: `cb.USD+` =
central bank of the dollar tighter, `nrj-` = energy supply ampler, `geo.me` = Middle East, direction not read,
`?` = unreadable.

`news_drivers?hours=48` answers, per driver, hottest first:

| Field | Meaning |
|---|---|
| `n`, `share` | events of the driver in the window (copies count once), share of the flow in % |
| `past_share`, `past_windows`, `heat_z` | its share in the past windows of the same length (21 days), and the distance in standard deviations; a share, not a count: weekends do not cool everything |
| `direction_read` | true when the direction of this driver is published |
| `net`, `zones` | net direction of the driver with its 95 % interval (weight importance x probability x 0.5^(age / 24 h), clustered by 6-hour subject and by outlet), by zone for zoned drivers |
| `stories` | articles of one driver whose vector stays close to the story's centre (cosine >= 0.70): title of the best source, `media` (distinct outlets), `articles`, `tier`, `first` / `last`, `last_12h`, `novelty` (1 - highest similarity with the 7 previous days), `items`, `direction` |
| `history` | events and net by day |

Also `measures` (out-of-fold measures of the model, below), `model`, `trained_at`, `left_out`, `method`.

**Training.** `scripts/train_drivers.py` prints the measures; `--save` writes a local trial model
(`data/newsengine/drivers.npz`, read first), `--publish` writes `backend/newsengine_data/drivers.npz`.
Labels: `backend/newsengine_data/driver_labels.json`, 1 432 articles of 2026-11-25 to 2026-12-13 (1 157 drawn at
random, 275 picked by keywords for the rare drivers), one annotator (Claude), not yet reviewed by Léo.
Measures of model `drv:6d1877bc`, 5 folds x 4 seeds, 95 % intervals resampled by article:

| Driver | Presence AUC | Precision | Recall | Direction right | Constant answer | Direction |
|---|---|---|---|---|---|---|
| cb | 0.976 | 0.81 | 0.88 | 0.79 [0.74 ; 0.83] | 0.68 | published |
| inf | 0.978 | 0.69 | 0.81 | 0.77 [0.68 ; 0.85] | 0.43 | published |
| act | 0.972 | 0.78 | 0.78 | 0.72 [0.65 ; 0.79] | 0.56 | published |
| pol | 0.983 | 0.81 | 0.81 | 0.71 [0.62 ; 0.78] | 0.56 | published |
| nrj | 0.993 | 0.88 | 0.85 | 0.75 [0.66 ; 0.84] | 0.56 | published |
| geo.me | 0.991 | 0.78 | 0.87 | 0.75 [0.64 ; 0.85] | 0.68 | not established |
| fis | 0.984 | 0.80 | 0.74 | 0.57 | 0.51 | not established |
| fxi | 0.996 | 0.96 | 0.88 | 0.63 | 0.59 | not established |
| trade | 0.989 | 0.82 | 0.82 | 0.59 | 0.52 | not established |
| fin | 0.964 | 0.63 | 0.62 | 0.73 | 0.72 | not established |

All drivers: direction right 0.72 [0.69 ; 0.75] against 0.51, opposite sign 4.8 %. Zone found 0.94 [0.92 ; 0.96]
(748 pairs). Limits: the keyword draw raises the prevalence of rare drivers; thresholds and C chosen out of fold
(slightly optimistic); December 2026 is a hiking period, so `cb+` dominates the labels.

## Additional live routes & aliases

Additional live MCP routes present in `backend/mcp.py`:

* `GET /mcp/status` — summary status endpoint
* `GET /mcp/market_sentiment` — market risk tone summary
* `GET /mcp/semantic_search` — semantic search across stored papers
* `GET /mcp/quant_taxonomy` — quantitative research taxonomy tree

Slash-style aliases also resolve to their underscore counterparts:
`/mcp/papers/search` → `papers_search`, `/mcp/papers/by-asset` → `papers_by_asset`,
`/mcp/platform/health` → `platform_health`, `/mcp/quant/search` → `quant_search`,
`/mcp/ingest/trigger` → `ingest_trigger`.

REST note: parameterised paper endpoints in `backend/main.py` use `{paper_id}`
(e.g. `/api/papers/{paper_id}/label`, `/api/papers/{paper_id}/neighbours`).

## Legacy aliases

Old paths still answer (hidden from the schema): `/mcp/fx/calls` and `/mcp/get_transactions`
→ `fx_calls`. The previous documentation listed routes that did not exist; use the paths above.

## Citation workflow (Models-Macro)

1. find: `articles_catalog` (every article of the window, ranked, to pick from) /
   `papers_search` / `window_digest` / `get_central_banks`;
2. read: `article_briefs` (sorted sheets of the window) then `paper_fulltext` before quoting a
   number or a sentence the sheets do not carry;
3. cite: write `[RP-xxxxxxxx]` in the thesis or report text; `cite` returns the frozen card
   (title, institution, tier, published_date, precision, available_at, url, excerpt);
4. Models-Macro checks at save time that `available_at` ≤ the thesis creation (or report cut)
   and refuses anachronistic, unknown, ambiguous or `suspect` refs; `link_thesis` appends the
   thesis id to the paper's `thesis_tags`.
