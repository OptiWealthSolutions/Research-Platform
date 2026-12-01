"""Kill switch of the local generative LLM (lfm3 via Ollama).

Off by default since 2026-12-01: lfm3 heats the Mac too much. Ollama only
serves embeddings (qwen3-embedding, EmbeddingProp); reading and judging the
articles is the job of the remote LLM agents (Claude, Gemini), which pick
them by relevance from the articles catalogue (`/mcp/articles_catalog`,
CSV/JSON) through the HTTP bridge. Every lfm3 path (macro facts pass 2,
article briefs, EmbeddingProp enrichment, backfill) checks `enabled()`;
`LOCAL_LLM_ENABLE=1` turns them back on (not advised).
"""
import os


def enabled() -> bool:
    return os.environ.get("LOCAL_LLM_ENABLE", "").strip() == "1"


REASON = "LLM local (lfm3) désactivé : LOCAL_LLM_ENABLE=1 pour le réactiver"
