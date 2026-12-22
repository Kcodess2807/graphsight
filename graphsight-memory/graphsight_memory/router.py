"""Intent-based hybrid router: vector recall + graph traversal, fused by intent."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field

from typing import TYPE_CHECKING

from . import config
from .recency import age_days, decay_factor

if TYPE_CHECKING:  # keeps the scoring logic importable without the DB driver
    from .db import TraceDB

logger = logging.getLogger(__name__)

# an id in the question is exact, so finding it mustn't depend on NER or similarity
_ID_RE = re.compile(r"\b(pr|issue)\s*#\s*(\d+)", re.IGNORECASE)

# "what changed recently?" names nothing, so there is nothing to look up but the newest items
_RECENT_RE = re.compile(r"\b(latest|newest|recent|recently|last|lately|today|yesterday|this week)\b", re.I)
_WORD_RE = re.compile(r"[\w@./\[\]-]{3,}")
_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)  # PR template instructions
_BLANKS_RE = re.compile(r"\n\s*\n+")
_DATED = ("PR", "Ticket", "Commit")
_MAX_DATES = 20

# Dedicated, bounded pool for the CPU-heavy embedding step. torch releases the
# GIL during encode, so threads parallelize; bounding the workers keeps a burst
# of embeds from starving the request threads (or the FastAPI threadpool).
# Module-level + lazy so it is shared across requests and survives graph swaps.
_EMBED_EXECUTOR = ThreadPoolExecutor(
    max_workers=config.EMBED_WORKERS, thread_name_prefix="embed"
)


def shutdown_embed_executor(wait: bool = True) -> None:
    """Stop the shared embed executor, letting in-flight encodes finish first.

    Called from the FastAPI lifespan shutdown so worker threads are joined
    cleanly on Ctrl+C instead of being abandoned at interpreter exit.
    """
    _EMBED_EXECUTOR.shutdown(wait=wait)


@dataclass
class RoutedNode:
    id: str
    label: str | None
    type: str | None
    score_total: float
    score_vector: float
    score_graph: float
    recency: float = 1.0          # age multiplier applied to score_total
    age_days: float | None = None  # None when the node carries no timestamp
    documents: list[dict] = field(default_factory=list)


@dataclass
class RouterResponse:
    query: str
    results: list[RoutedNode]
    trace_log: dict
    # the typed links the walk found, as text the answer model can read
    facts: list[str] = field(default_factory=list)
    # "PR #7: 2026-11-01", newest first: without these the model can't tell which is latest
    dates: list[str] = field(default_factory=list)


def _markers(words: tuple[str, ...]) -> re.Pattern:
    # whole words only: "who" must not fire on "whole"
    return re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b")


_RELATIONAL_RE = _markers(config.RELATIONAL_QUERY_MARKERS)
_SEMANTIC_RE = _markers(config.SEMANTIC_QUERY_MARKERS)


def graph_facts(hops: list[dict], meta: dict[str, dict]) -> list[str]:
    """Typed hops as lines of text, nearest first. Without these the model sees
    entities and chunks but not one relation, so the graph can't change an answer."""
    seen: set[tuple[str, str, str]] = set()
    facts: list[str] = []
    remembered: list[str] = []
    for hop in hops:
        # the walk is undirected, but each edge knows which end it starts from
        src, dst = (hop["from_id"], hop["to_id"]) if hop.get("out", True) else (hop["to_id"], hop["from_id"])
        key = (src, dst, hop["relation"])
        # proximity is a guess, so it stays out of what the model treats as fact
        if key in seen or hop["relation"] == config.RELATION_CO_OCCURS:
            continue
        seen.add(key)
        a, b = (meta.get(i, {}).get("label") or i for i in (src, dst))
        fact = f"{a} {hop['relation']} {b}"
        # an agent's own fact must never pass for one read from the source system
        if hop.get("origin") == "agent":
            fact += f" (remembered, source: {hop.get('source') or 'unknown'})"
            remembered.append(fact)
        elif hop.get("origin") == "import":
            facts.append(f"{fact} (source: {hop.get('source') or 'unknown'})")
        else:
            facts.append(fact)
    # own budget for remembered facts, so a busy node's GitHub facts can't push them out
    return remembered[: config.GRAPH_MAX_FACTS] + facts[: config.GRAPH_MAX_FACTS]


def _dates(meta: dict[str, dict], ids: set[str]) -> list[str]:
    dated = sorted((m for i, m in meta.items() if i in ids and m.get("ts") and m.get("type") in _DATED),
                   key=lambda m: -m["ts"])
    return [f"{m['label']}: {time.strftime('%Y-%m-%d', time.gmtime(m['ts']))}" for m in dated[:_MAX_DATES]]


class TraceRouter:
    """Hybrid retriever: vector + graph, fused by query intent."""

    def __init__(self, db: "TraceDB", embed_model: str = config.EMBED_MODEL) -> None:
        self.db = db
        self.embed_model = embed_model
        self._embedder = None
        self._llm = None
        self._intent_llm = None
        self._extractor = None

    def warm(self) -> None:
        """Cold-boot warmup: load model weights into RAM and spin up the worker
        threads, so the first real query skips the cold-start latency spike.

        Routes through ``embed_query`` (not the raw embedder) so the bounded embed
        executor's threads are created and the model is loaded; and through
        the extractor so the spaCy pipeline is loaded into memory.
        """
        self.embed_query("warmup query")          # warms embedder + executor threads
        try:
            self._get_extractor().extract("warmup query")  # warms spaCy pipeline
        except Exception as exc:  # noqa: BLE001 — never let warmup break boot
            logger.debug("extractor warmup skipped (%s)", exc)

    def _get_embedder(self):
        if self._embedder is None:
            from .embed import embedder

            self._embedder = embedder(self.embed_model)
        return self._embedder

    def _get_extractor(self):
        if self._extractor is None:
            from .extract import EntityExtractor

            # query-side linking only needs the spaCy ruler; gliner is ingest-time
            self._extractor = EntityExtractor(prefer_gliner=False)
        return self._extractor

    def _link_query_entities(self, query: str, meta: dict[str, dict], db: "TraceDB") -> list[str]:
        """Extract query entities and match them to graph nodes by exact label."""
        ids: list[str] = []
        for kind, number in _ID_RE.findall(query):
            label = f"{'PR' if kind.lower() == 'pr' else 'Issue'} #{number}"
            for node in db.find_nodes_by_label(label):
                meta.setdefault(node["id"], {"label": node["label"], "type": node["type"]})
                ids.append(node["id"])
        # a file path, a login or a ticket key, written out in the question
        words = [w.rstrip("./-") for w in _WORD_RE.findall(query)]
        for node in db.find_named(list(dict.fromkeys(words))):
            meta.setdefault(node["id"], {k: node[k] for k in ("label", "type", "ts")})
            ids.append(node["id"])
        try:
            entities = self._get_extractor().extract(query)
        except Exception as exc:  # noqa: BLE001 — never let linking break a query
            logger.debug("query entity extraction failed (%s)", exc)
            return ids
        for ent in entities:
            for node in db.find_nodes_by_label(ent.text):
                nid = node["id"]
                meta.setdefault(nid, {"label": node["label"], "type": node["type"]})
                ids.append(nid)
        return list(dict.fromkeys(ids))

    def _encode(self, text: str) -> list[float]:
        return self._get_embedder()(text)

    def embed_query(self, text: str) -> list[float]:
        # Offload the encode to the dedicated bounded pool: concurrent embeds are
        # isolated and capped, so a burst can't monopolize the request threads.
        # .result() blocks the calling worker thread, never the event loop.
        return _EMBED_EXECUTOR.submit(self._encode, text).result()

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        embed = self._get_embedder()
        many = getattr(embed, "many", None)  # an embedder passed in by the caller may not have it
        return many(texts) if many else [embed(t) for t in texts]

    async def aroute(self, query: str, top_k: int | None = None) -> "RouterResponse":
        """Async entry point: run the (blocking) hybrid route off the event loop.

        The retrieval itself stays synchronous — its concurrency now comes from
        the DB read pool (parallel graph/vector reads) and the bounded embed
        pool. This wrapper just keeps the asyncio loop free so the API can serve
        many requests at once without blocking.
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.route, query, top_k)

    def _get_llm(self):
        if self._llm is None:
            from .llm import make_client

            self._llm = make_client()
        return self._llm

    def _get_intent_llm(self) -> tuple[object, str]:
        if self._intent_llm is None:
            from .llm import make_intent_client

            self._intent_llm = make_intent_client()
        return self._intent_llm

    def _classify_intent(self, query: str) -> tuple[float, float, str]:
        q = query.lower()
        if _RELATIONAL_RE.search(q):
            w = config.ROUTER_WEIGHTS_RELATIONAL
            return w["vector"], w["graph"], "relational"
        if _SEMANTIC_RE.search(q):
            w = config.ROUTER_WEIGHTS_CONCEPTUAL
            return w["vector"], w["graph"], "semantic"
        if not (config.GROQ_API_KEY or config.OPENROUTER_API_KEY):
            # no key: the same default a failed call falls back to, without the call
            w = config.ROUTER_WEIGHTS_CONCEPTUAL
            return w["vector"], w["graph"], "semantic"
        return self._classify_intent_llm(query)

    def _classify_intent_llm(self, query: str) -> tuple[float, float, str]:
        prompt = (
            "Reply with ONE word — RELATIONAL if the query traces a sequence of "
            "events/people/links, else SEMANTIC.\n\n" + query
        )
        try:
            # one token, short timeout: fail fast to SEMANTIC, never dominate latency
            client, model = self._get_intent_llm()
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=4,
                timeout=6,
            )
            answer = (resp.choices[0].message.content or "").strip().upper()
            if not answer:
                # an empty reply silently became "semantic" when a model was retired
                logger.warning("Intent LLM %s returned nothing; defaulting to semantic.", model)
        except Exception as exc:  # noqa: BLE001 — default to semantic on failure
            logger.warning("Intent LLM failed (%s); defaulting to semantic.", exc)
            answer = "SEMANTIC"
        if "RELATIONAL" in answer:
            w = config.ROUTER_WEIGHTS_RELATIONAL
            return w["vector"], w["graph"], "relational"
        w = config.ROUTER_WEIGHTS_CONCEPTUAL
        return w["vector"], w["graph"], "semantic"

    def _vector_hits(
        self, query: str, k: int, meta: dict[str, dict], db: "TraceDB"
    ) -> list[tuple[str, float]]:
        """Top-k vector hits as an ordered (id, similarity) list, best first."""
        embedding = self.embed_query(query)
        try:
            hits = db.vector_search(embedding, k=k)
        except Exception as exc:  # noqa: BLE001 — empty index, etc.
            logger.debug("vector_search returned nothing (%s)", exc)
            return []
        out: list[tuple[str, float]] = []
        for h in hits:
            nid = h["id"]
            if nid is None:
                continue
            meta.setdefault(nid, {"label": h.get("label"), "type": h.get("type"),
                                  "ts": h.get("ts", 0)})
            out.append((nid, float(h["similarity"])))
        return out

    def _graph_stream(
        self, seeds: list[str], meta: dict[str, dict], db: "TraceDB", named: list[str] = ()
    ) -> tuple[dict[str, float], list[dict]]:
        s_g: dict[str, float] = {seed: 1.0 for seed in seeds}
        hops: list[dict] = []

        # multiplicative BFS: path score = product of edge weights. A hop's weight
        # is the relation's own strength (AUTHORED 0.95 vs CO_OCCURS 0.35), so a
        # structural two-hop path beats a proximity guess one hop away.
        frontier: dict[str, float] = {seed: 1.0 for seed in seeds}
        visited: set[str] = set(seeds)
        for depth in range(config.GRAPH_MAX_HOPS):
            if not frontier:
                break
            expanded = db.expand_frontier(
                list(frontier), config.GRAPH_NEIGHBOR_K, config.MAX_DEGREE,
                named=() if depth else named,
            )
            next_frontier: dict[str, float] = {}
            for node_id, acc in frontier.items():
                for nb in expanded.get(node_id, []):
                    to_id = nb["id"]
                    relation = nb.get("relation") or config.RELATION_CO_OCCURS
                    conf = nb["confidence"]
                    path_score = acc * conf
                    hops.append({
                        "from_id": node_id, "to_id": to_id,
                        "confidence": conf, "relation": relation,
                        "origin": nb.get("origin", "api"), "source": nb.get("source", ""),
                        "out": nb.get("out", True),
                    })
                    meta.setdefault(to_id, {"label": nb["label"], "type": nb["type"],
                                            "ts": nb.get("ts", 0)})
                    if path_score > s_g.get(to_id, 0.0):
                        s_g[to_id] = path_score
                    if to_id not in visited:
                        visited.add(to_id)
                        if path_score > next_frontier.get(to_id, 0.0):
                            next_frontier[to_id] = path_score
            frontier = next_frontier
        return s_g, hops

    def _attach_documents(self, results: list[RoutedNode], db: "TraceDB") -> None:
        docs_by_entity = db.documents_for_entities([r.id for r in results])
        for r in results:
            r.documents = docs_by_entity.get(r.id, [])

    def build_context(self, results: list[RoutedNode], facts: list[str] = (),
                      dates: list[str] = ()) -> str:
        """Assemble deduplicated context: cheap graph traces first, heavy text last."""
        seen_chunk_ids: set[str] = set()
        graph_traces: list[str] = []
        text_chunks: list[str] = []

        for node in results:
            label = node.label or node.id
            ntype = node.type or "Unknown"
            graph_traces.append(f"- {label} ({ntype})")
            for d in node.documents:
                cid = d.get("doc_id")
                text = (d.get("content") or "").strip()
                if not text:
                    continue
                if cid not in seen_chunk_ids:
                    seen_chunk_ids.add(cid)
                    text = _BLANKS_RE.sub("\n", _COMMENT_RE.sub("", text)).strip()
                    # what the question is about keeps its text; its neighbours get a headline
                    cap = config.SEED_TEXT_CHARS if node.score_graph >= 1 else config.LINKED_TEXT_CHARS
                    if len(text) > cap:
                        text = text[:cap].rstrip() + "..."
                    text_chunks.append(f"[{label}] {text}")
                else:
                    # duplicate chunk: keep the relationship fact, drop the text
                    graph_traces.append(f"  [Trace: {label} ({ntype}) -> {cid}]")

        sections: list[str] = []
        if facts:
            sections.append("GRAPH FACTS:\n" + "\n".join(f"- {f}" for f in facts))
        if dates:
            sections.append("DATES, NEWEST FIRST:\n" + "\n".join(f"- {d}" for d in dates))
        if graph_traces:
            sections.append("SYSTEM TRACES:\n" + "\n".join(graph_traces))
        if text_chunks:
            sections.append("DOCUMENT CHUNKS:\n" + "\n\n".join(text_chunks))
        return "\n\n".join(sections)

    def route(self, query: str, top_k: int | None = None) -> RouterResponse:
        # One store for the whole query. A graph switch replaces self.db, and reading
        # it again partway through used to stitch two graphs into one trace.
        with ExitStack() as hold:
            for attempt in range(2):
                db = self.db
                try:
                    hold.enter_context(db.pinned())  # its close waits for this query
                    break
                except RuntimeError:  # GraphClosed: a switch published its successor first
                    if attempt:
                        raise
            return self._route(db, query, top_k)

    def _route(self, db: "TraceDB", query: str, top_k: int | None) -> RouterResponse:
        # Bound input size: spaCy/embedding cost scales with length, so an
        # oversized query is a CPU-DoS. Real questions are short — truncate.
        query = (query or "")[: config.MAX_QUERY_CHARS]
        t0 = time.perf_counter()
        alpha, beta, intent = self._classify_intent(query)
        t_intent = time.perf_counter()
        total_k = top_k if top_k is not None else config.TOP_K_VECTOR
        meta: dict[str, dict] = {}

        pool = self._vector_hits(query, config.TOP_K_VECTOR, meta, db)
        t_vector = time.perf_counter()

        # seeds: deterministic entity links first, then fuzzy cosine seeds
        linked_seeds = self._link_query_entities(query, meta, db)
        fuzzy_seeds = [
            nid for nid, sv in sorted(pool, key=lambda kv: -kv[1])
            if sv >= config.GRAPH_SEED_MIN_SIM
        ][: config.GRAPH_SEED_TOP_N]
        newest: list[str] = []
        if not linked_seeds and _RECENT_RE.search(query):
            kind = ("Ticket" if re.search(r"\b(issue|ticket|bug)s?\b", query, re.I) else
                    "Commit" if re.search(r"\bcommits?\b", query, re.I) else "PR")
            for node in db.newest(kind, config.GRAPH_SEED_TOP_N):
                meta.setdefault(node["id"], {k: node[k] for k in ("label", "type", "ts")})
                newest.append(node["id"])
        seeds = list(dict.fromkeys(linked_seeds + newest + fuzzy_seeds))

        # fallback: anchor on top vector hits so a relational query never idles at 0 hops
        if not seeds and pool:
            seeds = [
                nid for nid, _ in sorted(pool, key=lambda kv: -kv[1])
            ][: config.GRAPH_SEED_TOP_N]
        t_seeds = time.perf_counter()

        graph_scores, hops = self._graph_stream(seeds, meta, db, linked_seeds)
        t_graph = time.perf_counter()
        seed_set = set(seeds)
        graph_hits = sum(1 for nid in graph_scores if nid not in seed_set)

        # dynamic throttle: more graph hits -> fewer bulky vector chunks
        vector_k = max(2, total_k - graph_hits)
        vector_scores = dict(pool[:vector_k])

        results: list[RoutedNode] = []
        for nid in set(vector_scores) | set(graph_scores):
            sv = vector_scores.get(nid, 0.0)
            sg = graph_scores.get(nid, 0.0)
            info = meta.get(nid, {})
            ts = info.get("ts") or 0
            ntype = info.get("type")
            # recency multiplies the fused score: yesterday's change outranks a
            # stale one that merely reads like the query
            decay = decay_factor(ts, ntype)
            results.append(RoutedNode(
                id=nid,
                label=info.get("label"),
                type=ntype,
                score_total=(alpha * sv + beta * sg) * decay,
                score_vector=sv,
                score_graph=sg,
                recency=round(decay, 4),
                age_days=(lambda a: round(a, 1) if a is not None else None)(age_days(ts)),
            ))
        results.sort(key=lambda r: r.score_total, reverse=True)
        results = results[:total_k]

        self._attach_documents(results, db)
        t_docs = time.perf_counter()

        logger.info(
            "route timings (ms): intent=%.0f vector=%.0f seeds=%.0f graph=%.0f "
            "assemble=%.0f | TOTAL=%.0f  [intent=%s seeds=%d hops=%d]",
            (t_intent - t0) * 1000, (t_vector - t_intent) * 1000,
            (t_seeds - t_vector) * 1000, (t_graph - t_seeds) * 1000,
            (t_docs - t_graph) * 1000, (t_docs - t0) * 1000,
            intent, len(seeds), len(hops),
        )

        trace_log = {
            "intent": {"alpha": alpha, "beta": beta, "type": intent},
            "execution_path": {
                "linked_seeds": linked_seeds,
                "vector_seeds": seeds,
                "graph_hops": hops,          # each hop carries its relation
            },
            "recency": {
                "enabled": config.RECENCY_ENABLED,
                "floor": config.RECENCY_FLOOR,
                # per-node age + multiplier, so the viewer can show *why* something ranked
                "applied": [
                    {"id": r.id, "age_days": r.age_days, "factor": r.recency}
                    for r in results if r.age_days is not None
                ],
            },
            "metrics": {
                "graph_hits": graph_hits,
                "vector_k": vector_k,
                "total_nodes_evaluated": len(vector_scores) + len(graph_scores),
            },
        }
        return RouterResponse(
            query=query, results=results, trace_log=trace_log, facts=graph_facts(hops, meta),
            dates=_dates(meta, set(graph_scores)),
        )
