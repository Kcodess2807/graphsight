"""Central configuration for Graphsight."""

from __future__ import annotations

import os
from pathlib import Path

# a .env in the working directory, if python-dotenv is installed; real env vars still win
try:
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
except ImportError:
    pass

def _env(name: str, default: str | None = None) -> str | None:
    # TRACERAG_ is the project's old name; settings made with it keep working
    return os.getenv("GRAPHSIGHT_" + name, os.getenv("TRACERAG_" + name, default))


DB_PATH = Path(_env("DB_PATH", "memory.lbug"))


EMBED_MODEL = _env("EMBED_MODEL", "all-MiniLM-L6-v2")
EMBED_DIM = 384  # must match the FLOAT[384] schema column

# Concurrency: LadybugDB parallelizes reads across connections (it releases the
# GIL in C++), so a small pool of read connections removes the single-connection
# convoy seen under load. Writes stay on one dedicated connection (single-writer).
DB_POOL_SIZE = 10
DB_POOL_TIMEOUT = 15  # s to wait for a free conn
# Embedding is CPU-heavy; bound concurrent encodes so they can't starve request
# threads. torch releases the GIL during encode, so threads (not processes) suffice.
EMBED_WORKERS = 4
# Query-side entity extraction (spaCy) is GIL-bound; cache results so repeated
# queries skip it. 0 disables (ingest path). Bounded LRU — no unbounded growth.
QUERY_EXTRACT_CACHE = 512
# Cap query length before retrieval. spaCy work grows with input size, so an
# oversized query is a CPU-DoS (a 50 KB query stalled a worker for ~90s in
# testing). Real questions are short; truncate the rest. Guards embed + extract.
MAX_QUERY_CHARS = 2000

# CORS allow-list. "*" (default) accepts any origin — fine for local/dev. In
# production set CORS_ORIGINS to your frontend origin(s), comma-separated,
# e.g. "https://graphsight.vercel.app".
CORS_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()
] or ["*"]

# MCP (Model Context Protocol) server — exposes the retrieval engine to IDE
# agents (Cursor, Claude Desktop) as typed, read-only semantic tools, never raw
# Cypher. Mounted as an ASGI sub-app on the FastAPI instance. Disable by setting
# GRAPHSIGHT_MCP_ENABLED=0. The knobs below bound each tool's payload/cost so an
# agent can't walk the whole graph or dump every document in one call.
MCP_ENABLED = _env("MCP_ENABLED", "1") not in ("0", "false", "False")
MCP_MOUNT_PATH = _env("MCP_MOUNT_PATH", "/mcp")
MCP_MAX_HOPS = 4       # trace_impact depth ceiling
MCP_MAX_IMPACT = 50  # blast-radius payload cap
MCP_MAX_CANDIDATES = 10  # find_entity cap
MCP_CITATIONS_PER_NODE = 2
MCP_SNIPPET_CHARS = 280
# Impact-trace fan-out. Unlike the RAG graph arm (small K, aggressive hub
# suppression for latency), an impact query WANTS the full neighborhood of the
# entity asked about. So the seed is expanded with a generous degree cap + wider
# K; deeper hops keep the normal MAX_DEGREE so a *downstream* super-hub still
# can't explode the traversal. MCP_MAX_IMPACT bounds the final payload regardless.
MCP_NEIGHBOR_K = 25
MCP_SEED_MAX_DEGREE = 200
# Floor for the semantic fallback when auto-resolving a seed name: below this
# cosine similarity, treat the name as unresolved (tell the agent to use
# find_entity) rather than tracing a spurious weak match.
# write tools (remember, forget) only exist when this is set; every call must pass it
MCP_WRITE_TOKEN = _env("MCP_WRITE_TOKEN") or None
MCP_RESOLVE_MIN_SIM = 0.40


OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
OPENROUTER_SITE_URL = os.getenv("OPENROUTER_SITE_URL",
                                "https://github.com/Kcodess2807/graphsight")
OPENROUTER_APP_TITLE = os.getenv("OPENROUTER_APP_TITLE", "Graphsight")

# groq for the latency-critical router intent call; falls back to openrouter if unset
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
# must answer in 4 tokens: reasoning models like gpt-oss spend them thinking and return nothing
GROQ_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")


# two-tier curation thresholds (cosine sim): >=fast auto-merge, >=deep ask llm, else new node
FAST_MERGE_THRESHOLD = 0.92
DEEP_MERGE_THRESHOLD = 0.85

CURATION_TOP_K = 5


# hybrid router weights (vector + graph = 1)
ROUTER_WEIGHTS_CONCEPTUAL = {"vector": 0.80, "graph": 0.20}
ROUTER_WEIGHTS_RELATIONAL = {"vector": 0.15, "graph": 0.85}

RELATIONAL_QUERY_MARKERS = (
    "who", "whom", "whose", "which", "what caused", "caused by", "because of",
    "related to", "connected to", "depends on", "owns", "owned by", "between",
    "path from", "linked to", "responsible for", "which pr", "which ticket",
)

SEMANTIC_QUERY_MARKERS = (
    "explain", "architecture", "overview", "summary", "summarise", "summarize",
    "describe", "what is", "how does", "concept", "definition", "purpose of",
)

TOP_K_VECTOR = 10
TOP_K_GRAPH = 10

GRAPH_SEED_TOP_N = 3
GRAPH_SEED_MIN_SIM = 0.35
GRAPH_NEIGHBOR_K = 5
# Three hops, because a told fact is one hop on its own: team -> file -> PR -> author.
# At two the walk found the PR and never its author, and at a cap of 20 the fact that
# answered was cut. Both were needed: either change alone left 4 of 6 joins unanswered.
GRAPH_MAX_HOPS = 3
GRAPH_MAX_FACTS = 60  # relations handed to the answer model
MAX_DEGREE = 10  # skip hub nodes above this degree
# Record text is most of an answer's tokens, and the relations usually hold the answer.
SEED_TEXT_CHARS = 1200    # records the question is about
LINKED_TEXT_CHARS = 160   # records reached from them: the title and a line


GLINER_MODEL = _env("GLINER_MODEL", "urchade/gliner_medium-v2.1")
SPACY_MODEL = _env("SPACY_MODEL", "en_core_web_sm")

ENTITY_LABELS = ["Person", "Service", "Library", "Ticket", "PR", "Team", "Tool"]

# spaCy fallback over-extracts, so allow/block lists keep only high-signal labels
SPACY_ALLOWED_LABELS = ("PERSON", "ORG", "PRODUCT", "GPE",
                        "TICKET", "PULL_REQUEST", "SERVICE")
SPACY_BLOCKED_LABELS = ("CARDINAL", "DATE", "TIME", "PERCENT", "MONEY",
                        "QUANTITY", "ORDINAL")
MIN_ENTITY_CHARS = 3

GLINER_THRESHOLD = 0.55

# word-based sliding window so long docs don't drop entities past gliner's limit
GLINER_WINDOW_WORDS = 300
GLINER_WINDOW_OVERLAP = 50



# ladybugdb schema (kùzu-compatible cypher ddl)
NODE_TABLE = "Entity"
REL_TABLE = "RELATES_TO"          # entity -> entity; carries relation + ts
DOC_TABLE = "Document"           # source doc node, no embedding
MENTIONS_TABLE = "MENTIONS"      # document -> entity
VECTOR_INDEX = "idx_entity_embedding"

# Relation vocabulary. Structured sources (the GitHub API) emit these directly;
# CO_OCCURS is the weak fallback for text we can only infer from proximity.
RELATION_AUTHORED = "AUTHORED"
RELATION_REVIEWED = "REVIEWED"
RELATION_RESOLVES = "RESOLVES"
RELATION_TOUCHES = "TOUCHES"
RELATION_PART_OF = "PART_OF"
RELATION_REPORTED = "REPORTED"
RELATION_CO_OCCURS = "CO_OCCURS"

# How much a hop through each relation is worth. Traversal multiplies these, so
# a 2-hop path through two strong edges still beats one weak hop.
RELATION_WEIGHTS = {
    RELATION_AUTHORED: 0.95,
    RELATION_RESOLVES: 0.92,
    RELATION_REVIEWED: 0.85,
    RELATION_TOUCHES: 0.80,
    RELATION_PART_OF: 0.80,
    RELATION_REPORTED: 0.75,
    RELATION_CO_OCCURS: 0.35,   # proximity is a hint, not a fact
}
DEFAULT_RELATION_WEIGHT = 0.5
# an agent's own fact: above a proximity guess, below anything read from the API
AGENT_FACT_WEIGHT = 0.6

# Recency: score *= 0.5 ** (age_days / half_life) — at half_life days an item
# keeps half its score. Incidents go stale in weeks, service definitions in a
# year, so the half-life is per entity type.
RECENCY_ENABLED = _env("RECENCY", "1") not in ("0", "false", "False")
RECENCY_HALF_LIFE_DAYS = {
    "Ticket": 21.0,
    "Issue": 21.0,
    "PR": 60.0,
    "Commit": 45.0,
    "Person": 180.0,
    "File": 120.0,
    "Service": 365.0,
    "Repo": 365.0,
}
DEFAULT_HALF_LIFE_DAYS = 90
# Never decay an item to nothing — old but on-topic still beats unrelated.
RECENCY_FLOOR = 0.35
# Set to a unix time to age items against a fixed clock; evals pin it so a frozen
# snapshot scores the same next month. None means the real clock.
RECENCY_NOW: float | None = None
VECTOR_METRIC = "cosine"
