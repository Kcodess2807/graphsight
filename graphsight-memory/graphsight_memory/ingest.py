"""Records from any system into the graph.

    {"id": "SHOP-77", "type": "Ticket", "title": "Refunds fail", "text": "Broke after PR #7",
     "url": "https://...", "date": "2026-11-02", "links": [{"relation": "ASSIGNED_TO", "to": "alice"}]}

Only id is required. A link has "to" when the record is the subject, or "from" when it is the
object. PR #N and Issue #N in the title or text are linked on their own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from . import config
from .curation import slugify
from .github_graph import parse_ts

MAX_RECORDS = 5000
_MAX_TEXT = 2000
_REF = re.compile(r"\b(PR|issue)\s*#(\d+)", re.IGNORECASE)


def _clean(rec: dict, n: int) -> dict:
    """Check one record before anything is written, so a bad one can't leave half an import."""
    from .memory import _name, _relation

    if not isinstance(rec, dict):
        raise ValueError(f"record {n} is not an object")
    try:
        links = []
        for link in rec.get("links") or []:
            if ("to" in link) == ("from" in link):
                raise ValueError('a link needs either "to" or "from"')
            links.append((_relation(link["relation"]), _name(str(link.get("to", link.get("from"))), "link"),
                          "to" in link))
        date = rec.get("date") or 0
        return {
            "id": _name(str(rec["id"]), "id"), "type": str(rec.get("type") or "Note"),
            "title": str(rec.get("title") or ""), "text": str(rec.get("text") or "")[:_MAX_TEXT],
            "url": rec.get("url"), "links": links,
            "ts": int(date) if isinstance(date, (int, float)) else parse_ts(str(date)),
        }
    except KeyError as exc:
        raise ValueError(f"record {n} has no {exc}") from None
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"record {n}: {exc}") from None


def ingest(db, embed, agent, records: Iterable[dict], source: str) -> dict:
    """Write records in one transaction. Sending a record again updates it."""
    from .memory import _name

    source = _name(source, "source")
    clean = [_clean(r, n) for n, r in enumerate(records)]
    if len(clean) > MAX_RECORDS:
        raise ValueError(f"send at most {MAX_RECORDS} records at a time")

    # names and vectors are worked out before the write, so reads aren't held up by the model
    nodes: dict[str, tuple] = {}
    ids: dict[str, str] = {}

    def node(name: str, kind: str = "Concept", text: str = "", ts: int = 0) -> str:
        key = name.lower()
        if key not in ids:
            ids[key] = agent._find(name) or f"rec:{slugify(source)}:{slugify(name)}"
        if ids[key] not in nodes or text:
            nodes[ids[key]] = (name, kind, embed(text or name), ts)
        return ids[key]

    rows = []
    for r in clean:
        head = f"{r['id']}: {r['title']}" if r["title"] else r["id"]
        rows.append((node(r["id"], r["type"], f"{head} {r['text'][:300]}".strip(), r["ts"]), head, r))
    edges = []
    for rid, head, r in rows:
        found = {(rid, "MENTIONS", hit) for kind, num in _REF.findall(f"{head} {r['text']}")
                 if (hit := agent._find(f"{'PR' if kind.lower() == 'pr' else 'Issue'} #{num}")) and hit != rid}
        for relation, name, outward in r["links"]:
            other = node(name)
            found.add((rid, relation, other) if outward else (other, relation, rid))
        edges += [(*e, r["ts"]) for e in sorted(found)]

    with db.transaction():
        for nid, (name, kind, vec, ts) in nodes.items():
            db.upsert_node(nid, name, kind, vec, ts=ts)
        for rid, head, r in rows:
            db.drop_imported_edges(rid, source)
            doc = f"{slugify(source)}:{rid}"
            db.upsert_document(doc, content=f"{head}\n\n{r['text']}".strip(), path=r["url"] or f"{source}: {r['id']}")
            db.add_mention(doc, rid)
        for a, relation, b, ts in edges:
            weight = config.RELATION_WEIGHTS.get(relation, config.AGENT_FACT_WEIGHT)
            db.add_memory_edge(a, b, relation, weight, source, ts, origin="import")
    if rows:
        try:
            db.vector_search([0.0] * (config.EMBED_DIM - 1) + [1.0], k=1)
        except RuntimeError:  # a store that never had an index
            db.build_vector_index()
    return {"records": len(rows), "links": len(edges)}
