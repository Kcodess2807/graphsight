"""FastAPI backend for the dashboard."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from graphsight_memory import config
from graphsight_memory.db import GraphClosed, TraceDB
from graphsight_memory.github import (
    attach_pr_details, fetch_commits, fetch_issues, fetch_merged_prs, prune)
from graphsight_memory.github_graph import GitHubGraphBuilder
from graphsight_memory.memory import AgentMemory
from graphsight_memory.relations import RELATIONS
from graphsight_memory.router import TraceRouter, shutdown_embed_executor
from graphsight_memory.integrations.langchain import format_page_content

from cache import LRUCache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("graphsight.api")


def _client_ip(request: Request) -> str:
    # Behind a proxy every visitor has the proxy's address, so they'd share one limit.
    # The header can be faked, which is why answers also have ANSWERS_PER_HOUR.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


limiter = Limiter(key_func=_client_ip)
LLM_RATE_LIMIT = "10/minute"   # the answer endpoints call a billed model
# OpenRouter reserves credit for the cap; without one it is the model's full output size
ANSWER_MAX_TOKENS = 1000
ANSWERS_PER_HOUR = "300/hour"  # everyone together, whatever address they claim

_state: dict = {}


# ---- visitors: each one on /demo gets a graph of their own ---------------------
MAX_VISITORS = 100            # about 12 MB each; the one idle longest goes first
VISITOR_DB_BYTES = 2 ** 28
_visitors: OrderedDict[str, TraceDB] = OrderedDict()
_visitors_lock = threading.Lock()
_VISITOR_RE = re.compile(r"[0-9a-f-]{36}")


def _db(request: Request) -> TraceDB:
    """The visitor's own graph, or the configured one when no visitor is named."""
    visitor = request.headers.get("x-graph-visitor")
    if not visitor:
        return _state["db"]
    with _visitors_lock:
        if visitor not in _visitors:
            raise HTTPException(status_code=410, detail="This graph has expired. Read the repository again.")
        _visitors.move_to_end(visitor)
        return _visitors[visitor]


def _visitor(request: Request) -> str:
    visitor = request.headers.get("x-graph-visitor", "")
    if not _VISITOR_RE.fullmatch(visitor):
        raise HTTPException(status_code=422, detail="Reload the page and try again.")
    return visitor


def _drop(db: TraceDB) -> None:
    db.close()  # waits for the visitor's running queries
    for f in Path(db.db_path).parent.glob(Path(db.db_path).name + "*"):
        f.unlink(missing_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: open the DB + warm models. Shutdown: drain pools, flush to disk."""
    # ---- startup --------------------------------------------------------------
    db = TraceDB(config.DB_PATH)
    db.init_schema()
    _state["db"] = db
    _state["router"] = TraceRouter(db)

    # Cold-boot warmup: pull model weights into RAM and spin up the embed-executor
    # threads + spaCy pipeline, so the first real UI query skips the cold-start
    # latency spike. Runs off the event loop and never blocks boot on failure.
    try:
        await asyncio.to_thread(_state["router"].warm)
        logger.info("Warmup complete (embedder + executor threads + spaCy primed).")
    except Exception as exc:  # noqa: BLE001 — warmup is best-effort
        logger.warning("Router warmup skipped (%s).", exc)

    _state["visitor_dir"] = Path(tempfile.mkdtemp(prefix="graphsight-"))
    logger.info("Graphsight Studio API ready (db=%s)", config.DB_PATH)
    try:
        yield
    finally:
        # ---- graceful shutdown ------------------------------------------------
        for handle in [db, *_visitors.values()]:
            try:
                handle.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("DB close failed during shutdown: %s", exc)
        _visitors.clear()
        shutil.rmtree(_state["visitor_dir"], ignore_errors=True)
        # Join the embed executor's worker threads (let in-flight encodes finish).
        try:
            shutdown_embed_executor(wait=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Embed executor shutdown failed: %s", exc)
        logger.info("Graphsight shutdown complete (pools drained, flushed to disk).")


app = FastAPI(title="Graphsight Studio API", version="0.1.0", lifespan=lifespan)

# Rate limiting: slowapi reads the limiter off app.state, and the handler turns
# the library's RateLimitExceeded into a clean HTTP 429 (+ Retry-After header).
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(GraphClosed)
async def _graph_closed(_request: Request, _exc: GraphClosed) -> JSONResponse:
    # only in the moment a visitor's graph is replaced or expires
    return JSONResponse(status_code=503, headers={"Retry-After": "1"},
                        content={"detail": "This graph is being replaced. Try again in a moment."})

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,  # "*" by default; lock to the frontend in prod
    allow_methods=["*"],
    allow_headers=["*"],
)

class TraceRequest(BaseModel):
    query: str = Field(max_length=2000)
    top_k: int | None = Field(None, ge=1, le=50)


class SubgraphRequest(BaseModel):
    node_ids: list[str] = Field(max_length=500)


@app.post("/api/trace")
async def trace(request: Request, req: TraceRequest) -> dict:
    """Run the router and return the full trace for visualization."""
    router = copy.copy(_state["router"])  # shares the loaded models, reads this visitor's graph
    router.db = _db(request)
    # aroute offloads the blocking hybrid retrieval (DB pool + embed pool) off
    # the event loop, so concurrent requests no longer serialize on one thread.
    response = await router.aroute(req.query, top_k=req.top_k or config.TOP_K_VECTOR)
    payload = asdict(response)
    # rendered context the generation model would receive
    for node, result in zip(response.results, payload["results"], strict=True):
        result["page_content"] = format_page_content(node)
    payload["context"] = router.build_context(response.results, response.facts, response.dates)
    _ISSUED.set(payload["context"].strip(), True)
    return payload


@app.post("/api/subgraph")
async def subgraph(request: Request, req: SubgraphRequest) -> dict:
    """Requested nodes plus their 1-hop neighbors and edges."""
    db = _db(request)
    # blocking DB read -> offload so the loop stays free under concurrency
    return await asyncio.to_thread(db.subgraph, req.node_ids)


# ---- the website's /demo page: ingest a repo, then teach it facts -------------
_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_.-]{1,100}")
_SNAPSHOTS = Path(__file__).resolve().parent / "eval" / "corpus"
_BUILD_LOCK = threading.Lock()  # one build at a time
_built: dict[str, dict] = {}   # snapshots already built here: the next visitor gets a copy


class IngestRequest(BaseModel):
    repo: str
    snapshot: bool = False                 # a frozen copy from eval/corpus, no network
    limit: int = Field(15, ge=1, le=30)    # of each: merged PRs, issues, commits


class FactRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    relation: str = Field(min_length=1, max_length=60)
    object: str = Field("", max_length=200)
    source: str = Field("demo", max_length=80)
    replace: bool = False


def _snapshot_path(repo: str) -> Path:
    return _SNAPSHOTS / (repo.replace("/", "_").replace("-", "_") + ".json")


def _fetch_snapshot(repo: str, limit: int) -> dict:
    """Read a repo from GitHub. An expired token is worse than none, so retry without."""
    def fetch(token: str | None) -> dict:
        pulls = fetch_merged_prs(repo, limit, token)
        attach_pr_details(repo, pulls, token, files=True, reviews=True)
        return prune(pulls, fetch_issues(repo, limit, token), fetch_commits(repo, limit, token))
    token = os.getenv("GITHUB_TOKEN") or None
    try:
        return fetch(token)
    except RuntimeError as exc:
        if token and "GitHub API 401" in str(exc):
            logger.warning("GITHUB_TOKEN was refused; retrying without a token")
            return fetch(None)
        raise


def _examples(snapshot: dict) -> dict | None:
    """A real PR, its author and a file only that PR touches, so the page can
    suggest questions with one right answer."""
    pulls = [pr for pr in snapshot.get("pulls", ()) if (pr.get("user") or {}).get("login")]
    touched = Counter(f["filename"] for pr in pulls for f in pr.get("files") or () if f.get("filename"))
    best = None
    for pr in pulls:
        own = [f["filename"] for f in pr.get("files") or () if touched[f.get("filename")] == 1]
        if own and (best is None or len(pr["files"]) < len(best[0]["files"])):
            best = (pr, min(own, key=len))
    if best is None:
        return None
    pr, file = best
    return {"pr": pr["number"], "title": pr.get("title") or "", "author": pr["user"]["login"], "file": file}


@app.get("/api/demo/snapshots")
def demo_snapshots() -> dict:
    """Repos that can be loaded with no network: the frozen evaluation snapshots."""
    names = {"pallets_click": "pallets/click", "pydantic_pydantic": "pydantic/pydantic",
             "pytest_dev_pytest": "pytest-dev/pytest"}
    return {"repos": [repo for stem, repo in names.items() if (_SNAPSHOTS / f"{stem}.json").exists()]}


@app.post("/api/demo/ingest")
@limiter.limit("20/hour")
def demo_ingest(request: Request, req: IngestRequest) -> dict:
    """Build a graph from one repository, for this visitor only."""
    visitor = _visitor(request)
    repo = req.repo.strip().removeprefix("https://github.com/").strip("/")
    if not _REPO_RE.fullmatch(repo):
        raise HTTPException(status_code=422, detail="Write the repository as owner/name.")
    t0 = time.perf_counter()
    if req.snapshot:
        path = _snapshot_path(repo)
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"No frozen snapshot of {repo}.")
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    else:
        try:
            snapshot = _fetch_snapshot(repo, req.limit)
        except RuntimeError as exc:
            msg = str(exc)
            if "GitHub API 404" in msg:
                detail = f"GitHub has no public repository {repo}, or its pull requests can't be listed."
            elif "GitHub API 403" in msg or "GitHub API 429" in msg:
                detail = ("GitHub's rate limit is used up. Load a frozen snapshot instead, "
                          "or set GITHUB_TOKEN and restart the API.")
            else:
                detail = "GitHub could not be read. Load a frozen snapshot instead."
            logger.warning("demo ingest of %s failed: %s", repo, msg[:300])
            raise HTTPException(status_code=502, detail=detail) from None
        if not snapshot["pulls"] and not snapshot["issues"]:
            raise HTTPException(status_code=404, detail=f"{repo} has no merged PRs or issues to read.")
    fetched = time.perf_counter() - t0

    target = _state["visitor_dir"] / f"{visitor}-{time.time_ns()}.lbug"
    template = _state["visitor_dir"] / (repo.replace("/", "__") + ".built")
    with _BUILD_LOCK:
        done = _built.get(repo) if req.snapshot else None
        if done is None:
            built = template if req.snapshot else target
            for stale in built.parent.glob(built.name + "*"):  # left by a build that failed
                stale.unlink()
            with TraceDB(built, max_bytes=VISITOR_DB_BYTES) as db:
                db.init_schema()
                stats = GitHubGraphBuilder(db, _state["router"].embed_query, repo).build(
                    pulls=snapshot.get("pulls", ()), issues=snapshot.get("issues", ()),
                    commits=snapshot.get("commits", ()))
                db.build_vector_index()
            done = {
                "repo": repo, "source": "snapshot" if req.snapshot else "github",
                "records": {k: len(snapshot.get(k, ())) for k in ("pulls", "issues", "commits")},
                "nodes": stats.nodes, "edges": stats.edges, "by_relation": dict(stats.by_relation),
                "example": _examples(snapshot),
            }
            if req.snapshot:
                _built[repo] = done
        if req.snapshot:
            shutil.copyfile(template, target)

    mine = TraceDB(target, max_bytes=VISITOR_DB_BYTES)
    with _visitors_lock:
        gone = [_visitors.pop(visitor)] if visitor in _visitors else []
        _visitors[visitor] = mine
        while len(_visitors) > MAX_VISITORS:
            gone.append(_visitors.popitem(last=False)[1])
    for old in gone:
        _drop(old)
    return {**done, "fetch_seconds": round(fetched, 1),
            "build_seconds": round(time.perf_counter() - t0 - fetched, 1)}


def _demo_memory(request: Request) -> AgentMemory:
    _visitor(request)  # a fact goes in a visitor's graph, never the shared one
    return AgentMemory(_db(request), _state["router"].embed_query)


def _demo_relation(raw: str) -> str:
    rel = raw.strip().upper().replace(" ", "_")
    if rel not in RELATIONS:
        raise HTTPException(status_code=422, detail=f"Unknown relation {rel}. Use one of: {', '.join(RELATIONS)}.")
    return rel


@app.get("/api/demo/agent-trace")
@limiter.limit("20/hour")
def demo_agent_trace(request: Request, repo: str, question: str = "") -> dict:
    """Run the small traced LangGraph agent over a repo; returns a viewer trace.
    No auth: the viewer loads it by URL. The repo is validated and the route is rate limited."""
    if not _REPO_RE.fullmatch(repo):
        raise HTTPException(status_code=422, detail="Write the repository as owner/name.")
    try:
        from graphsight_langgraph.github_ingest import build_corpus, run_traced
        from graphsight_langgraph.mapper import to_tracestate
    except ImportError as exc:
        raise HTTPException(status_code=501, detail="graphsight-langgraph[example] is not installed.") from exc
    question = question.strip()[:300] or f"What changed recently in {repo}, and who drove it?"
    token = os.getenv("GITHUB_TOKEN") or None
    try:
        try:
            corpus = build_corpus(repo, token, 15, 15, 15)
        except SystemExit:  # the CLI's way of reporting a refused token
            if not token:
                raise
            corpus = build_corpus(repo, None, 15, 15, 15)
    except (SystemExit, OSError) as exc:
        raise HTTPException(status_code=502, detail=f"Couldn't read {repo} from GitHub: {exc}") from exc
    return to_tracestate(run_traced(corpus, question, repo, 10))


@app.post("/api/demo/remember")
@limiter.limit("60/hour")
def demo_remember(request: Request, req: FactRequest) -> dict:
    """Store SUBJECT RELATION OBJECT as a fact the agent was told."""
    if not req.object.strip():
        raise HTTPException(status_code=422, detail="Say what the subject is related to.")
    return _demo_memory(request).remember(req.subject, _demo_relation(req.relation), req.object,
                                          source=req.source.strip() or "demo", replace=req.replace)


@app.post("/api/demo/retract")
@limiter.limit("60/hour")
def demo_retract(request: Request, req: FactRequest) -> dict:
    """End every live fact of this relation on the subject."""
    return {"ended": _demo_memory(request).retract(req.subject, _demo_relation(req.relation))}


# per-entity-type question templates
_SUGGESTION_TEMPLATES: dict[str, str] = {
    "Person": "What did {label} work on?",
    "Team": "What does {label} own?",
    "Service": "What depends on {label}?",
    "Library": "What changed in {label}?",
    "Tool": "What is {label} used for?",
    "PR": "What is related to {label}?",
    "Ticket": "What is linked to {label}?",
}
_SUGGESTION_DEFAULT = "What is related to {label}?"


@app.get("/api/suggestions")
def suggestions(request: Request, limit: int = Query(5, ge=1, le=20)) -> dict:
    """Example questions built from the active graph's hub entities."""
    db = _db(request)
    try:
        hubs = db.top_entities(limit=limit * 4)  # over-fetch, then diversify
    except Exception as exc:  # noqa: BLE001
        logger.warning("top_entities failed: %s", exc)
        return {"suggestions": []}

    out: list[dict] = []
    seen_types: dict[str, int] = {}
    # one question per type, in degree order
    for ent in hubs:
        etype = ent.get("type") or ""
        label = (ent.get("label") or "").strip()
        if not label or seen_types.get(etype, 0) >= 1:
            continue
        tmpl = _SUGGESTION_TEMPLATES.get(etype, _SUGGESTION_DEFAULT)
        out.append({"query": tmpl.format(label=label), "entity": label, "type": etype})
        seen_types[etype] = seen_types.get(etype, 0) + 1
        if len(out) >= limit:
            break
    # backfill by degree if we still have room
    if len(out) < limit:
        used = {s["query"] for s in out}
        for ent in hubs:
            label = (ent.get("label") or "").strip()
            if not label:
                continue
            tmpl = _SUGGESTION_TEMPLATES.get(ent.get("type") or "", _SUGGESTION_DEFAULT)
            q = tmpl.format(label=label)
            if q in used:
                continue
            out.append({"query": q, "entity": label, "type": ent.get("type") or ""})
            used.add(q)
            if len(out) >= limit:
                break
    return {"suggestions": out}


class AnswerRequest(BaseModel):
    query: str = Field(max_length=2000)
    context: str = Field(max_length=200_000)


# bounded LRU shared by the blocking and streaming answer endpoints below
_ANSWER_CACHE: LRUCache[str, str] = LRUCache(capacity=512)
# contexts /api/trace returned. Only these get answered, or anyone could send the model any text.
_ISSUED: LRUCache[str, bool] = LRUCache(capacity=2000)
_NO_ANSWER = "The answer couldn’t be written. The facts below are what was found. Try again in a minute."


def _answer_key(query: str, context: str) -> str:
    return f"{query}\n#{hash(context)}"


def _answer_prompt(query: str, context: str) -> str:
    """Grounded-answer prompt shared by the blocking and streaming endpoints."""
    return (
        "You are answering a teammate's question about an engineering "
        "knowledge graph. Use ONLY the context below. Answer in 2-3 "
        "plain sentences a non-expert can follow, naming the specific "
        "PRs / people / components involved. If the context does not "
        "contain the answer, say so plainly rather than guessing.\n\n"
        f"Question: {query}\n\nContext:\n{context}"
    )


def _answer_client():
    """Lazily build and cache the OpenRouter client."""
    client = _state.get("llm")
    if client is None:
        from graphsight_memory.llm import make_client

        client = make_client()
        _state["llm"] = client
    return client


def _complete(req: AnswerRequest, stream: bool):
    """Ask the model. A refusal becomes a plain 503: the provider's message names our balance."""
    context = req.context.strip()
    if _ISSUED.get(context) is None:
        raise HTTPException(status_code=409, detail="Ask the question again to get an answer.")
    try:
        return _answer_client().chat.completions.create(
            model=config.OPENROUTER_MODEL,
            messages=[{"role": "user", "content": _answer_prompt(req.query, context)}],
            temperature=0,
            max_tokens=ANSWER_MAX_TOKENS,
            stream=stream,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("answer failed: %s", exc)
        raise HTTPException(status_code=503, detail=_NO_ANSWER) from None


@app.post("/api/answer")
@limiter.limit(LLM_RATE_LIMIT)
@limiter.limit(ANSWERS_PER_HOUR, key_func=lambda: "everyone")
def answer(request: Request, req: AnswerRequest) -> dict:
    """Plain-language answer grounded in the retrieved context, cached per (query, context)."""
    key = _answer_key(req.query, req.context)
    cached = _ANSWER_CACHE.get(key)
    if cached is not None:
        return {"answer": cached, "cached": True}
    text = (_complete(req, stream=False).choices[0].message.content or "").strip()
    _ANSWER_CACHE.set(key, text)
    return {"answer": text, "cached": False}


@app.post("/api/answer/stream")
@limiter.limit(LLM_RATE_LIMIT)
@limiter.limit(ANSWERS_PER_HOUR, key_func=lambda: "everyone")
def answer_stream(request: Request, req: AnswerRequest) -> StreamingResponse:
    """Same answer as /api/answer, streamed token-by-token as plain UTF-8 chunks."""
    key = _answer_key(req.query, req.context)
    cached = _ANSWER_CACHE.get(key)
    chunks = None if cached is not None else _complete(req, stream=True)

    def gen():
        if chunks is None:
            yield cached
            return
        parts: list[str] = []
        try:
            for chunk in chunks:
                delta = (chunk.choices[0].delta.content or "") if chunk.choices else ""
                if delta:
                    parts.append(delta)
                    yield delta
        except Exception as exc:  # noqa: BLE001
            logger.warning("answer stream failed: %s", exc)
            if not parts:
                yield _NO_ANSWER
            return
        full = "".join(parts).strip()
        if full:
            _ANSWER_CACHE.set(key, full)

    # no-store + disable proxy buffering so chunks flush immediately
    return StreamingResponse(
        gen(),
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/api/health")
def health() -> dict:
    db: TraceDB = _state["db"]
    return {"status": "ok", "nodes": db.count_nodes()}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api:app", host="127.0.0.1", port=8000, reload=True)
