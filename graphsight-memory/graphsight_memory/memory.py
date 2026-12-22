"""Agent-written memory: facts an agent stores, replaces and forgets in the graph.

These live beside the facts read from GitHub, marked origin='agent', so the two
can never overwrite each other, and the answer model is always told which is which.
"""

from __future__ import annotations

import json
import re
import time
from typing import Callable, Collection, Sequence

from . import config
from .curation import slugify
from .db import TraceDB

_MAX_NAME = 200
# ponytail: newest N facts go in the prompt; pick by similarity once memories outgrow it
_KNOWN_LIMIT = 100
_RELATION = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")


def _relation(raw: str) -> str:
    """'owned by' -> 'OWNED_BY'. Anything that still isn't a plain name is refused."""
    rel = re.sub(r"[^A-Za-z0-9]+", "_", (raw or "").strip()).strip("_").upper()
    if not _RELATION.match(rel):
        raise ValueError(f"relation must be a short name like OWNED_BY, got {raw!r}")
    return rel


_EXTRACT = """Extract the durable facts in this message as JSON, and nothing else:
{{"facts": [{{"subject": "...", "relation": "...", "object": "...", "replaces_previous": false}}]}}

- Make the thing being described the subject: the file, PR, issue, release or project.
- Copy names exactly as written: file paths, PR #N, Issue #N, logins.
- relation is a short name such as OWNED_BY, MAINTAINED_BY, BLOCKED_BY, ASSIGNED_TO,
  CONTACT, REVIEWED_BY, SCHEDULED_FOR, PUBLISHED_FROM, TRACKED_IN, SIGNED_WITH, MANAGED_BY.
  Use the same relation for the same kind of fact every time.
- Name the relation after what the message says, not a broader one near it: "is on call
  for" is ON_CALL_FOR, not OWNED_BY.
- When the message is about a fact already remembered below, reuse that fact's subject and
  relation exactly, so a change replaces it instead of standing beside it.
- replaces_previous is true only when the message says a fact changed to a new value: moved,
  reassigned, now, instead, took over, slipped.
- When the message says a fact no longer holds and nothing replaces it, give that fact with
  "object": null and "retracts": true.
- Return {{"facts": []}} if there is nothing durable.{vocabulary}

Already remembered (subject | relation | object):
{known}

Message: {text}"""


def _parse_facts(raw: str) -> list[dict]:
    """The facts list from a model reply, or [] when the reply isn't usable JSON."""
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    try:
        facts = json.loads(match.group(0)).get("facts") if match else []
    except (ValueError, AttributeError):
        return []
    return [f for f in facts or [] if isinstance(f, dict)]


def _name(raw: str, what: str) -> str:
    name = " ".join((raw or "").split())
    if not name or len(name) > _MAX_NAME:
        raise ValueError(f"{what} must be 1-{_MAX_NAME} characters")
    return name


class AgentMemory:
    """remember / forget over a TraceDB. embed turns a name into a vector, the same
    function ingest uses, so remembered names land in the same vector space."""

    def __init__(self, db: TraceDB, embed: Callable[[str], Sequence[float]]) -> None:
        self.db = db
        self.embed = embed

    def _find(self, name: str) -> str | None:
        nodes = self.db.find_nodes_by_label(name)
        if not nodes:
            return None
        # prefer the structural node (pr:..., person:...): it holds the typed edges
        return next((n["id"] for n in nodes if ":" in n["id"]), nodes[0]["id"])

    def _resolve(self, name: str) -> tuple[str, Sequence[float] | None]:
        """The node a name refers to, plus an embedding when it is memory's own node.
        A forget can drop a mem: node at any moment, so remember re-creates it inside
        its write. Embedding happens here, outside the lock, so reads aren't blocked
        on the model."""
        found = self._find(name)
        if found and not found.startswith("mem:"):
            return found, None  # structural nodes are never dropped by forget
        return found or f"mem:{slugify(name)}", self.embed(name)

    def remember(
        self, subject: str, relation: str, obj: str, *, source: str, replace: bool = False
    ) -> dict:
        """Store subject -RELATION-> obj. replace=True ends this subject's other facts
        of the same relation: they stop being retrieved but stay in the store."""
        subject, obj = _name(subject, "subject"), _name(obj, "object")
        relation = _relation(relation)
        (a, a_vec), (b, b_vec) = self._resolve(subject), self._resolve(obj)
        now = int(time.time())
        # One write. A concurrent forget used to drop a freshly created node before
        # its edge landed, and remember reported a fact it never stored.
        with self.db.writing():
            for node_id, name, vec in ((a, subject, a_vec), (b, obj, b_vec)):
                if vec is not None:
                    self.db.upsert_node(node_id, name, "Concept", vec)  # MERGE: no-op when present
            replaced = self.db.end_memory_edges(a, relation, keep_to_id=b, ts=now) if replace else 0
            self.db.add_memory_edge(a, b, relation, config.AGENT_FACT_WEIGHT, source, now)
        return {"subject": a, "relation": relation, "object": b, "replaced": replaced}

    def learn(self, text: str, llm, model: str, *, source: str,
              relations: Collection[str] | None = None) -> list[dict]:
        """Have the model pull facts out of a message, then remember each one.
        A fact the model got wrong is skipped rather than failing the rest.
        relations, when given, is the only vocabulary the model may use."""
        known = "\n".join(f"{f['subject']} | {f['relation']} | {f['object']}"
                          for f in self.db.live_memory_facts(_KNOWN_LIMIT)) or "(none)"
        vocabulary = ("\n- relation must be one of: " + ", ".join(relations)
                      + ". Skip a fact that fits none of them.") if relations else ""
        prompt = _EXTRACT.format(text=text, known=known, vocabulary=vocabulary)
        resp = llm.chat.completions.create(
            model=model, temperature=0, messages=[{"role": "user", "content": prompt}],
        )
        stored = []
        for fact in _parse_facts(resp.choices[0].message.content or ""):
            try:
                if relations and _relation(fact.get("relation", "")) not in relations:
                    continue
                if fact.get("retracts"):
                    ended = self.retract(fact["subject"], fact["relation"])
                    stored.append({"subject": fact["subject"], "relation": fact["relation"],
                                   "object": None, "retracted": ended})
                    continue
                stored.append(self.remember(
                    fact["subject"], fact["relation"], fact["object"],
                    source=source, replace=bool(fact.get("replaces_previous")),
                ))
            except (KeyError, TypeError, ValueError):
                continue
        return stored

    def retract(self, subject: str, relation: str) -> int:
        """End every live fact of this relation on subject, with nothing in its place:
        "X no longer has an owner". Kept as history, like a replace."""
        subject = _name(subject, "subject")
        relation = _relation(relation)
        found = self._find(subject)
        if not found:
            return 0
        # an id no edge points at, so every live fact of the relation is ended
        return self.db.end_memory_edges(found, relation, keep_to_id="", ts=int(time.time()))

    def forget(self, subject: str, relation: str, obj: str) -> int:
        """Delete a remembered fact, history included. Facts read from GitHub can't
        be forgotten this way. Returns how many edges were removed."""
        subject, obj = _name(subject, "subject"), _name(obj, "object")
        relation = _relation(relation)
        a, b = self._find(subject), self._find(obj)
        if not (a and b):
            return 0
        with self.db.writing():
            removed = self.db.delete_memory_edges(a, relation, b)
            self.db.drop_orphan_memory_nodes()
        return removed
