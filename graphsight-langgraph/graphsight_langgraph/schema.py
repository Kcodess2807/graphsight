"""AgentTrace: the framework-neutral trace contract. Plain dataclasses,
zero deps, JSON-ready via asdict."""


from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Literal, Optional

SCHEMA_VERSION = "0.2"  # 0.2 adds RetrievedItem.answer_overlap (additive)

SpanKind = Literal["node", "retriever", "llm", "tool"]
Arm = Literal["vector", "graph", "hybrid", "unknown"]
Outcome = Literal["success", "failure"]


@dataclass
class Span:
    """One unit of agent execution (a LangGraph node, a retriever call, ...)."""

    id: str
    name: str
    kind: SpanKind
    parent_id: Optional[str] = None
    start_ms: float = 0.0
    end_ms: Optional[float] = None
    status: Literal["ok", "error", "running"] = "running"


@dataclass
class RetrievedItem:
    """One retrieved chunk/entity with its provenance."""

    id: str
    label: str
    kind: str = "document"  # free-form; mapper folds it into the Studio's types
    score: Optional[float] = None
    vector_score: Optional[float] = None
    graph_score: Optional[float] = None
    content: Optional[str] = None
    source_uri: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # lexical overlap between this item and the final answer (0..1);
    # None when no answer was given. A heuristic, labeled as such.
    answer_overlap: Optional[float] = None


@dataclass
class TraceEdge:
    """Optional relational structure between retrieved items (graph retrievers)."""

    source: str
    target: str
    relation: Optional[str] = None
    weight: Optional[float] = None


@dataclass
class Retrieval:
    """One retrieval event inside the run."""

    span_id: str
    query: str
    arm: Arm = "unknown"
    items: list[RetrievedItem] = field(default_factory=list)
    edges: list[TraceEdge] = field(default_factory=list)


@dataclass
class AgentTrace:
    """The full trace of one agent run."""

    query: str
    framework: str = "langgraph"
    schema_version: str = SCHEMA_VERSION
    spans: list[Span] = field(default_factory=list)
    retrievals: list[Retrieval] = field(default_factory=list)
    answer: Optional[str] = None
    latency_ms: Optional[float] = None
    # did the run succeed? set by the caller; recall() only learns from labelled runs
    outcome: Optional[Outcome] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
