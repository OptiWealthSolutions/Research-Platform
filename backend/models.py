import uuid
from sqlalchemy import Column, String, Text, DateTime, JSON, Float, Integer, LargeBinary, UniqueConstraint
from .database import Base
from .timeutil import utcnow


class Paper(Base):
    __tablename__ = "papers"

    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    title = Column(String, nullable=False)
    authors = Column(String, nullable=True)  # Comma-separated or JSON
    abstract = Column(Text, nullable=True)
    published_date = Column(DateTime, index=True)  # naive UTC (see timeutil)
    published_precision = Column(String, nullable=True)  # datetime | date | suspect
    source = Column(String, index=True)
    country_tags = Column(JSON, default=[])   # JSON array of strings
    thematic_tags = Column(JSON, default=[])  # JSON array of strings
    currency_pairs = Column(JSON, default=[]) # FX pairs the paper bears on
    created_at = Column(DateTime, default=utcnow, index=True)  # ingest time (naive UTC)
    pdf_url = Column(String, nullable=True)
    source_url = Column(String, nullable=True)  # Direct link to the landing page
    image_url = Column(String, nullable=True)   # og:image / cover extracted from source
    doi = Column(String, unique=True, index=True, nullable=True)
    clean_title_hash = Column(String, unique=True, index=True, nullable=False)

    # --- Trader-focused analysis layer (EmbeddingProp: qwen3-embedding + LFM-3) ---
    summary = Column(Text, nullable=True)              # summary / takeaway
    keywords = Column(JSON, default=[])                # extracted key terms
    sentiment_label = Column(String, nullable=True)    # positive / negative / neutral
    sentiment_score = Column(Float, nullable=True)     # signed score in [-1, 1]
    sentiment_detail = Column(JSON, default={})        # {positive, negative, neutral} or engine detail
    interest_score = Column(Integer, nullable=True)    # trader value index 1..5
    impact_score = Column(Float, nullable=True)        # macro impact / quant applicability 0..100
    analyzed_at = Column(DateTime, nullable=True)      # when the analysis ran

    # --- EmbeddingProp Dual-Engine metadata ---
    doc_kind = Column(String, nullable=True)           # news | paper
    analysis_tier = Column(String, nullable=True)      # vector_only | lfm3_enriched | noise_filtered
    analysis_engine = Column(String, nullable=True)    # embedding_prop_v3
    relevance_score = Column(Float, nullable=True)     # semantic relevance 0..100
    content_depth = Column(String, nullable=True)      # full_text | snippet_only
    asset_impacts = Column(JSON, default=[])           # [{asset, asset_class, direction, conviction, rationale}]
    quant_taxonomy = Column(JSON, default={})          # {strategy_families, quant_concepts, methodology_type, ...}

    # --- Research thesis linkage (macro research hub) ---
    thesis = Column(String, nullable=True)             # free-text thesis this paper supports
    thesis_tags = Column(JSON, default=[])             # tags linking this paper to existing hub theses

    # --- Multi-asset / Area (macro research hub) ---
    area = Column(JSON, default=[])                    # monetary zones impacted (USD, EUR, GBP…)

    # --- Full text (PDF or article body), fetched at analysis or on demand ---
    full_text = Column(Text, nullable=True)
    text_source = Column(String, nullable=True)        # pdf | html | abstract
    text_access = Column(String, nullable=True)        # full | paywall | abstract (what was read)
    text_fetched_at = Column(DateTime, nullable=True)

    # --- Macro facts (backend/macrofacts.py): when they were last computed ---
    macro_facts_at = Column(DateTime, nullable=True)

    # --- Article brief (backend/articlebriefs.py): when it was last attempted ---
    brief_at = Column(DateTime, nullable=True)

    # --- News engine (backend/newsengine.py): importance, themes, risk tone, direction per currency ---
    news_read = Column(JSON, nullable=True)
    news_model = Column(String, nullable=True)         # id of the trained model that produced it
    news_scored_at = Column(DateTime, nullable=True)


class MacroFact(Base):
    """A number stated in a paper (print, forecast, consensus, previous, rate
    decision) with the exact quote that contains it. See backend/macrofacts.py."""
    __tablename__ = "macro_facts"
    __table_args__ = (UniqueConstraint("paper_id", "zone", "geo", "indicator", "kind", "period",
                                       name="uq_macro_facts_key"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    paper_id = Column(String, index=True, nullable=False)
    source = Column(String, nullable=True)
    institution = Column(String, nullable=True)
    published_date = Column(DateTime, index=True)       # paper's, naive UTC
    zone = Column(String, index=True, nullable=False)   # USD EUR GBP JPY… (fxcalls codes)
    geo = Column(String, nullable=False)                # US EA DE FR UK JP JP-TKY…
    indicator = Column(String, index=True, nullable=False)
    kind = Column(String, nullable=False)               # actual forecast consensus previous decision
    value = Column(Float, nullable=False)
    unit = Column(String, nullable=False)               # % bp k jobs index
    period = Column(String, nullable=False, default="")  # YYYY | YYYY-MM | YYYY-Qn | YYYY-MM-DD | "" unknown
    horizon = Column(String, nullable=True)             # forecast target date
    quote = Column(String, nullable=False)              # exact excerpt <= 200 chars containing value
    method = Column(String, nullable=False)             # regex | llm
    confidence = Column(Float, nullable=False)
    event_id = Column(String, nullable=True)            # ForexFactory event (see /api/events)
    created_at = Column(DateTime, default=utcnow)


class ArticleBrief(Base):
    """One sorted sheet per article (backend/articlebriefs.py): what was read,
    which zones / assets it touches, the author's stance per asset, novelty and
    importance. Point-in-time key: `available_at` (the article's, see
    timeutil.available_at); `created_at` says when the sheet was written."""
    __tablename__ = "article_briefs"

    paper_id = Column(String, primary_key=True)
    source = Column(String, index=True)
    institution = Column(String, nullable=True)
    source_tier = Column(Integer, nullable=True)        # 1 official | 2 major press / desk research | 3 aggregator
    published_date = Column(DateTime, nullable=True)
    available_at = Column(DateTime, index=True, nullable=True)
    text_access = Column(String, nullable=True)         # full | paywall | abstract (what the LLM read)
    chars_read = Column(Integer, nullable=True)         # characters given to the LLM
    status = Column(String, nullable=False)             # ok | empty | gated | invalid | llm_error
    reason = Column(String, nullable=True)              # gate reason / error class
    zones = Column(JSON, default=[])
    assets = Column(JSON, default=[])
    stances = Column(JSON, default=[])                  # [{asset, stance, holder, quote}]
    recap = Column(Integer, default=0)                  # the article says it repeats earlier news
    novelty = Column(String, nullable=True)             # new | repeat (from the dedup groups)
    importance = Column(Integer, nullable=True)         # 1..3, max over its items
    n_items = Column(Integer, default=0)
    n_rejected = Column(Integer, default=0)             # LLM items dropped by validation
    model = Column(String, nullable=True)
    prompt_version = Column(String, nullable=True)
    llm_seconds = Column(Float, nullable=True)
    fetch_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, index=True)


class BriefItem(Base):
    """A fact / opinion / event of an article, tied to its exact quote."""
    __tablename__ = "brief_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    paper_id = Column(String, index=True, nullable=False)
    available_at = Column(DateTime, index=True, nullable=True)
    source_tier = Column(Integer, nullable=True)
    kind = Column(String, nullable=False)               # fact | opinion | event
    quote = Column(Text, nullable=False)                # exact excerpt of the text read
    who = Column(String, nullable=True)                 # author / institution / actor
    value = Column(Float, nullable=True)
    consensus = Column(Float, nullable=True)
    previous = Column(Float, nullable=True)
    surprise = Column(Float, nullable=True)             # value - consensus, both in the quote
    zones = Column(JSON, default=[])
    assets = Column(JSON, default=[])                   # [{asset, direction}] direction only if written
    driver = Column(String, nullable=True)
    horizon = Column(String, nullable=True)
    base_points = Column(Integer, nullable=True)        # importance points without novelty
    importance = Column(Integer, nullable=True)         # 1..3 for this item in this article
    group_id = Column(String, index=True, nullable=True)
    is_first = Column(Integer, nullable=True)           # first report of its group
    created_at = Column(DateTime, default=utcnow)


class PaperEmbedding(Base):
    """Cached Qwen vector of an article (backend/artcatalog.py): `title. start
    of abstract`, L2-normalised float32. `text_hash` changes with the text or
    the model, and the vector is then recomputed."""
    __tablename__ = "paper_embeddings"

    paper_id = Column(String, primary_key=True)
    model = Column(String, nullable=False)              # qwen3-embedding:0.6b@256
    dim = Column(Integer, nullable=False)
    text_hash = Column(String, nullable=False)
    vec = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, default=utcnow)


class NewsVector(Base):
    """Qwen vector of an article for the news engine (1024 d, float16): kind `doc`
    (title + abstract + body) or a currency code (the question asked for it).
    A retrained model rescores from these without embedding again."""
    __tablename__ = "news_vectors"

    paper_id = Column(String, primary_key=True)
    kind = Column(String, primary_key=True)
    text_hash = Column(String, nullable=False)
    vec = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, default=utcnow)


class NewsLabel(Base):
    """A correction made by the reader in the UI: it trains the next model."""
    __tablename__ = "news_labels"

    paper_id = Column(String, primary_key=True)
    importance = Column(Float, nullable=True)           # 0..100
    theme = Column(String, nullable=True)
    risk = Column(Integer, nullable=True)               # -1 0 1
    fx = Column(JSON, default={})                       # {"USD": -1 | 0 | 1}
    updated_at = Column(DateTime, default=utcnow)
