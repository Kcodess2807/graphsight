"""FastAPI backend for the dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler

from graphsight_memory import config
from graphsight_memory.db import TraceDB
from graphsight_memory.github import (
    attach_pr_details, fetch_commits, fetch_issues, fetch_merged_prs, prune)
from graphsight_memory.github_graph import GitHubGraphBuilder
from graphsight_memory.memory import AgentMemory
from graphsight_memory.relations import RELATIONS
from graphsight_memory.router import TraceRouter, shutdown_embed_executor
from graphsight_memory.integrations.langchain import format_page_content

from auth import get_current_user
from cache import LRUCache
from database import init_db
from ratelimit import limiter, LLM_RATE_LIMIT
from routers import history
import mcp_server

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tracerag.api")

# Error tracking + performance monitoring. No-op when SENTRY_DSN is unset, so
# dev runs are unaffected. Initialized before the app is created so Sentry's
# auto-enabled FastAPI/Starlette/asyncio/threading integrations hook in — the
# asyncio + threading ones are what capture errors raised inside our async
# routes and the embed ThreadPoolExecutor (they re-raise via future.result()).
if config.SENTRY_ENABLED:
    import sentry_sdk

    sentry_sdk.init(
        dsn=config.SENTRY_DSN,
        environment=config.SENTRY_ENVIRONMENT,
        traces_sample_rate=config.SENTRY_TRACES_SAMPLE_RATE,
        send_default_pii=False,  # don't ship request bodies / auth headers to Sentry
    )
    logger.info(
        "Sentry enabled (env=%s, traces_sample_rate=%.2f)",
        config.SENTRY_ENVIRONMENT, config.SENTRY_TRACES_SAMPLE_RATE,
    )

_state: dict = {}


# read live, so the MCP tools follow a graph switch
def _mcp_tenant() -> "mcp_server.Tenant":
    return mcp_server.Tenant(router=_state["router"], db=_state["db"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: open the DB + warm models. Shutdown: drain pools, flush to disk."""
    # ---- startup --------------------------------------------------------------
    db = TraceDB(config.DB_PATH)
    db.init_schema()
    _state["db"] = db
    _state["db_path"] = str(config.DB_PATH)
    _state["router"] = TraceRouter(db)

    # Cold-boot warmup: pull model weights into RAM and spin up the embed-executor
    # threads + spaCy pipeline, so the first real UI query skips the cold-start
    # latency spike. Runs off the event loop and never blocks boot on failure.
    try:
        await asyncio.to_thread(_state["router"].warm)
        logger.info("Warmup complete (embedder + executor threads + spaCy primed).")
    except Exception as exc:  # noqa: BLE001 — warmup is best-effort
        logger.warning("Router warmup skipped (%s).", exc)

    # history is optional; api still boots without it
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Postgres history disabled (%s).", exc)

    mcp_server.set_tenant_provider(_mcp_tenant)

    logger.info("TraceRAG STUDIO API ready (db=%s)", config.DB_PATH)
    try:
        # session_lifespan drives FastMCP's Streamable-HTTP session manager for
        # the mounted /mcp sub-app (a no-op when the MCP SDK isn't installed).
        async with mcp_server.session_lifespan():
            yield
    finally:
        # ---- graceful shutdown ------------------------------------------------
        # Close BOTH the original and the currently-active DB: a graph hot-swap
        # replaces _state["db"] with a new TraceDB, so the active one would
        # otherwise leak its pooled connections. close() drains every leased
        # connection and lets LadybugDB flush its WAL to disk (idempotent, so
        # closing an already-swapped-out handle is a safe no-op).
        for handle in {db, _state.get("db")}:  # set dedupes when no swap happened
            if handle is None:
                continue
            try:
                handle.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("DB close failed during shutdown: %s", exc)
        # Join the embed executor's worker threads (let in-flight encodes finish).
        try:
            shutdown_embed_executor(wait=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Embed executor shutdown failed: %s", exc)
        logger.info("TraceRAG shutdown complete (pools drained, flushed to disk).")


app = FastAPI(title="TraceRAG STUDIO API", version="0.1.0", lifespan=lifespan)

# Rate limiting: slowapi reads the limiter off app.state, and the handler turns
# the library's RateLimitExceeded into a clean HTTP 429 (+ Retry-After header).
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(history.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,  # "*" by default; lock to the frontend in prod
    allow_methods=["*"],
    allow_headers=["*"],
)

# Agent-facing MCP surface (Cursor / Claude Desktop) mounted as a Streamable-HTTP
# sub-app. Semantic tools only — no raw Cypher. The parent app's CORS middleware
# wraps it; the session manager is driven from the lifespan above. Skipped cleanly
# when disabled or the SDK is absent, so the core API is never affected.
if config.MCP_ENABLED and mcp_server.is_available():
    app.mount(config.MCP_MOUNT_PATH, mcp_server.build_app())
    logger.info("MCP server mounted at %s (tools: trace_impact, search_context, "
                "find_entity)", config.MCP_MOUNT_PATH)
elif config.MCP_ENABLED:
    logger.info("MCP enabled but SDK not installed; /mcp surface unavailable.")


class TraceRequest(BaseModel):
    query: str
    top_k: int | None = None
    session_id: str | None = None  # set -> persist this execution


class SubgraphRequest(BaseModel):
    node_ids: list[str]


@app.post("/api/trace")
async def trace(
    req: TraceRequest,
    user_id: str = Depends(get_current_user),           # who (Clerk user)
) -> dict:
    """Run the router and return the full trace for visualization."""
    router = _state["router"]
    # aroute offloads the blocking hybrid retrieval (DB pool + embed pool) off
    # the event loop, so concurrent requests no longer serialize on one thread.
    response = await router.aroute(req.query, top_k=req.top_k or config.TOP_K_VECTOR)
    payload = asdict(response)
    # rendered context the generation model would receive
    for node, result in zip(response.results, payload["results"]):
        result["page_content"] = format_page_content(node)
    payload["context"] = router.build_context(response.results, response.facts)
    if req.session_id:
        # Ownership check (write-side IDOR): only persist into a session that
        # belongs to the authenticated user. Unknown session → 404; someone
        # else's session → 403. A query with no session_id stays anonymous.
        # Postgres calls are blocking → run them off the loop too.
        owner = await asyncio.to_thread(history.session_owner, req.session_id)
        if owner is None:
            raise HTTPException(status_code=404, detail="session not found")
        if owner != user_id:
            raise HTTPException(status_code=403, detail="not your session")
        payload["trace_id"] = await asyncio.to_thread(
            history.persist_trace,
            session_id=req.session_id,
            query=req.query,
            execution_plan=payload["trace_log"],
            graph_payload=payload["results"],
        )
    return payload


@app.post("/api/subgraph")
async def subgraph(
    req: SubgraphRequest,
) -> dict:
    """Requested nodes plus their 1-hop neighbors and edges."""
    db = _state["db"]
    # blocking DB read -> offload so the loop stays free under concurrency
    return await asyncio.to_thread(db.subgraph, req.node_ids)


# swap the active .lbug without restarting; router models stay warm
def _graphs_dir() -> Path:
    return Path(__file__).resolve().parent / "graphs"


def _graph_label(path: Path) -> str:
    stem = path.stem
    if path.resolve() == config.DB_PATH.resolve():
        return f"{stem} (default)"
    return stem.replace("__", "/")  # pallets__flask -> pallets/flask


def discover_graphs() -> list[Path]:
    """Selectable .lbug files: the configured default plus graphs/*."""
    paths: list[Path] = []
    if config.DB_PATH.exists():
        paths.append(config.DB_PATH)
    gdir = _graphs_dir()
    if gdir.exists():
        paths.extend(sorted(gdir.glob("*.lbug")))
    seen: set[Path] = set()
    out: list[Path] = []
    for p in paths:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            out.append(p)
    return out


class SwitchGraphRequest(BaseModel):
    id: str  # the graph's file name


@app.get("/api/graphs")
def list_graphs() -> dict:
    active = _state.get("db_path")
    active_rp = Path(active).resolve() if active else None
    graphs = [
        {
            "id": p.name,
            "label": _graph_label(p),
            "active": active_rp is not None and p.resolve() == active_rp,
        }
        for p in discover_graphs()
    ]
    return {"graphs": graphs, "active": Path(active).name if active else None}


def _activate(target: Path) -> dict:
    """Make target the graph every endpoint and MCP tool reads; models stay warm."""
    old = _state.get("db")
    new_db = TraceDB(target)
    new_db.init_schema()
    _state["db"] = new_db
    _state["db_path"] = str(target)
    _state["router"].db = new_db
    if old is not None and old is not new_db:
        try:
            old.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("closing previous graph failed: %s", exc)
    logger.info("Switched active graph -> %s", target)
    return {"active": target.name, "label": _graph_label(target), "nodes": new_db.count_nodes()}


@app.post("/api/graphs/switch")
def switch_graph(req: SwitchGraphRequest) -> dict:
    """Hot-swap the active graph; id must be one of the discovered files."""
    target = next((p for p in discover_graphs() if p.name == req.id), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"unknown graph: {req.id}")
    return _activate(target)


# ---- the website's /demo page: ingest a repo, then teach it facts -------------
_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_.-]{1,100}")
_SNAPSHOTS = Path(__file__).resolve().parent / "eval" / "corpus"
_DEMO_LOCK = threading.Lock()  # one ingest or memory write at a time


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
def demo_ingest(request: Request, req: IngestRequest,
                _user: str = Depends(get_current_user)) -> dict:
    """Build a graph from one repository and make it the active one."""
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

    # a file of its own, so the graphs that were already here are never touched
    target = _graphs_dir() / ("demo__" + re.sub(r"[^a-z0-9_]+", "-", repo.lower().replace("/", "__")) + ".lbug")
    with _DEMO_LOCK:
        active = _state.get("db_path")
        if active and Path(active).resolve() == target.resolve():
            _state["db"].close()   # reloading the repo on screen: release its file first
        target.parent.mkdir(parents=True, exist_ok=True)
        for stale in target.parent.glob(target.name + "*"):
            stale.unlink()
        db = TraceDB(target)
        try:
            db.init_schema()
            stats = GitHubGraphBuilder(db, _state["router"].embed_query, repo).build(
                pulls=snapshot.get("pulls", ()), issues=snapshot.get("issues", ()),
                commits=snapshot.get("commits", ()))
            db.build_vector_index()
        finally:
            db.close()
        _activate(target)
    return {
        "repo": repo, "source": "snapshot" if req.snapshot else "github",
        "records": {k: len(snapshot.get(k, ())) for k in ("pulls", "issues", "commits")},
        "nodes": stats.nodes, "edges": stats.edges, "by_relation": dict(stats.by_relation),
        "fetch_seconds": round(fetched, 1),
        "build_seconds": round(time.perf_counter() - t0 - fetched, 1),
        "example": _examples(snapshot),
    }


def _demo_memory() -> AgentMemory:
    return AgentMemory(_state["db"], _state["router"].embed_query)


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
def demo_remember(request: Request, req: FactRequest,
                  _user: str = Depends(get_current_user)) -> dict:
    """Store SUBJECT RELATION OBJECT as a fact the agent was told."""
    if not req.object.strip():
        raise HTTPException(status_code=422, detail="Say what the subject is related to.")
    with _DEMO_LOCK:
        return _demo_memory().remember(req.subject, _demo_relation(req.relation), req.object,
                                       source=req.source.strip() or "demo", replace=req.replace)


@app.post("/api/demo/retract")
@limiter.limit("60/hour")
def demo_retract(request: Request, req: FactRequest,
                 _user: str = Depends(get_current_user)) -> dict:
    """End every live fact of this relation on the subject."""
    with _DEMO_LOCK:
        return {"ended": _demo_memory().retract(req.subject, _demo_relation(req.relation))}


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
def suggestions(
    limit: int = 5,
) -> dict:
    """Example questions built from the active graph's hub entities."""
    db = _state["db"]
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
    query: str
    context: str


# bounded LRU shared by the blocking and streaming answer endpoints below
_ANSWER_CACHE: LRUCache[str, str] = LRUCache(capacity=512)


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


@app.post("/api/answer")
@limiter.limit(LLM_RATE_LIMIT)  # per-user cap; needs the `request` param below
def answer(
    request: Request,  # required by slowapi to read the rate-limit key
    req: AnswerRequest,
    _user: str = Depends(get_current_user),  # require a valid token (LLM = billed)
) -> dict:
    """Plain-language answer grounded in the retrieved context, cached per (query, context)."""
    key = _answer_key(req.query, req.context)
    cached = _ANSWER_CACHE.get(key)
    if cached is not None:
        return {"answer": cached, "cached": True}
    context = (req.context or "").strip()
    if not context:
        return {"answer": "No supporting context was retrieved for this query.",
                "cached": False}
    try:
        resp = _answer_client().chat.completions.create(
            model=config.OPENROUTER_MODEL,
            messages=[{"role": "user", "content": _answer_prompt(req.query, context)}],
            temperature=0,
        )
        text = (resp.choices[0].message.content or "").strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("answer failed: %s", exc)
        return {"answer": "", "cached": False, "error": str(exc)}
    _ANSWER_CACHE.set(key, text)
    return {"answer": text, "cached": False}


@app.post("/api/answer/stream")
@limiter.limit(LLM_RATE_LIMIT)  # same per-user cap — the streaming twin hits the
                               # same billing API, so it must be capped too
def answer_stream(
    request: Request,  # required by slowapi to read the rate-limit key
    req: AnswerRequest,
    _user: str = Depends(get_current_user),  # require a valid token (LLM = billed)
) -> StreamingResponse:
    """Same answer as /api/answer, streamed token-by-token as plain UTF-8 chunks."""

    def gen():
        key = _answer_key(req.query, req.context)
        cached = _ANSWER_CACHE.get(key)
        if cached is not None:
            yield cached
            return
        context = (req.context or "").strip()
        if not context:
            yield "No supporting context was retrieved for this query."
            return
        parts: list[str] = []
        try:
            stream = _answer_client().chat.completions.create(
                model=config.OPENROUTER_MODEL,
                messages=[{"role": "user", "content": _answer_prompt(req.query, context)}],
                temperature=0,
                stream=True,
            )
            for chunk in stream:
                # guard every level; providers differ
                delta = ""
                try:
                    delta = chunk.choices[0].delta.content or ""
                except (AttributeError, IndexError):
                    delta = ""
                if delta:
                    parts.append(delta)
                    yield delta
        except Exception as exc:  # noqa: BLE001
            logger.warning("answer stream failed: %s", exc)
            if not parts:
                yield "Sorry — the answer could not be generated right now."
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
