"""LadybugDB connection and schema management. LadybugDB is a Kuzu fork, same API."""

from __future__ import annotations

import logging
import os
import queue
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

if os.name == "nt":
    # ponytail: ladybug's Windows wheels link to OpenSSL 3 but don't ship it, so
    # borrow the DLLs from PATH or Git for Windows. Drop when the wheel bundles them.
    for _dir in [*os.environ.get("PATH", "").split(os.pathsep), r"C:\Program Files\Git\mingw64\bin"]:
        if _dir and os.path.isfile(os.path.join(_dir, "libssl-3-x64.dll")):
            os.add_dll_directory(_dir)
            break

import ladybug as lb

from . import config

logger = logging.getLogger(__name__)

_TS = "CAST($ts AS INT64)"  # see upsert_node — small ints infer as INT8


def _added_columns() -> dict[str, list[tuple[str, str, str]]]:
    """Columns that arrived after the first schema shipped: (name, type, default).

    CREATE TABLE IF NOT EXISTS is a no-op on a store that already exists, so a
    pre-0.3 .lbug keeps the old shape and only fails later, at query time, on
    e.ts / r.relation. ALTER ... ADD backfills existing rows with the default,
    so migrating is lossless — no reingest.
    """
    return {
        config.NODE_TABLE: [("ts", "INT64", "0")],
        config.REL_TABLE: [
            ("relation", "STRING", f"'{config.RELATION_CO_OCCURS}'"),
            ("ts", "INT64", "0"),
            ("origin", "STRING", "'api'"),
            ("ended", "INT64", "0"),
            ("source", "STRING", "''"),
        ],
    }


class TraceDB:
    """Wrapper over LadybugDB with a read-connection pool.

    LadybugDB (a Kuzu fork) parallelizes reads across *separate* connections — it
    releases the GIL in C++ — but a single connection serializes everything. So:

      * reads lease one of N pooled connections (``_fetch`` / ``_lease``), giving
        true read concurrency under load;
      * writes/DDL go through one dedicated connection under a lock, matching the
        engine's single-writer model (ingestion is single-threaded anyway).
    """

    def __init__(
        self, db_path: str | Path = config.DB_PATH, *, pool_size: int | None = None
    ) -> None:
        self.db_path = str(db_path)
        self._db = lb.Database(self.db_path)
        self._closed = False

        # dedicated write/DDL connection (single-writer); guarded by a lock
        self._write_lock = threading.Lock()
        self._write_conn = self._new_connection()

        # bounded pool of read connections; reads parallelize across them
        self._pool_size = max(1, config.DB_POOL_SIZE if pool_size is None else pool_size)
        self._pool: "queue.Queue" = queue.Queue(maxsize=self._pool_size)
        self._read_conns: list = []  # kept for clean shutdown
        for _ in range(self._pool_size):
            conn = self._new_connection()
            self._read_conns.append(conn)
            self._pool.put(conn)
        logger.info(
            "Opened LadybugDB at %s (read pool=%d)", self.db_path, self._pool_size
        )
        # every caller opens files directly, so migrating here is the one place
        # that keeps an older graph readable; init_schema alone left them broken
        self.migrated = self.migrate_schema()

    # ---- connection plumbing -------------------------------------------------

    def _new_connection(self):
        """Create a connection with the VECTOR extension loaded (per-connection)."""
        conn = lb.Connection(self._db)
        self._load_vector_on(conn)
        return conn

    @staticmethod
    def _load_vector_on(conn) -> None:
        """LOAD the VECTOR extension on a connection; INSTALL once if missing."""
        try:
            conn.execute("LOAD VECTOR;")
        except Exception:  # noqa: BLE001 — not installed yet on this machine
            try:
                conn.execute("INSTALL VECTOR;")
                conn.execute("LOAD VECTOR;")
            except Exception as exc:  # noqa: BLE001
                logger.warning("VECTOR extension unavailable: %s", exc)

    def _load_vector_extension(self) -> None:
        """Reload VECTOR on the write connection (used before index rebuilds)."""
        self._load_vector_on(self._write_conn)

    @contextmanager
    def _lease(self) -> Iterator[Any]:
        """Borrow a read connection from the pool, returning it on exit."""
        if self._closed:
            raise RuntimeError("TraceDB is closed")
        conn = self._pool.get(timeout=config.DB_POOL_TIMEOUT)
        try:
            yield conn
        finally:
            self._pool.put(conn)

    def execute(self, query: str, params: dict[str, Any] | None = None):
        """Write/DDL path: runs on the single write connection under a lock.

        Reads should use ``_fetch`` so they fan out across the pool; this is kept
        for schema, upserts and index builds (and any caller that ignores the
        result). The returned result must be consumed before the next write.
        """
        with self._write_lock:
            return self._write_conn.execute(query, params or {})

    def _fetch(
        self, query: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Read path: lease a pooled connection, run, materialize, release.

        Materializing (``get_as_df``) inside the lease is required — the result
        is bound to its connection, so it must be consumed before the connection
        goes back to the pool.
        """
        with self._lease() as conn:
            return self._records(conn.execute(query, params or {}))

    def init_schema(self) -> None:
        # ts = unix seconds of the underlying event (merge/creation), 0 when unknown
        self.execute(
            f"CREATE NODE TABLE IF NOT EXISTS {config.NODE_TABLE} ("
            f"id STRING PRIMARY KEY, label STRING, type STRING, ts INT64, "
            f"embedding FLOAT[{config.EMBED_DIM}]);"
        )
        self.execute(
            f"CREATE NODE TABLE IF NOT EXISTS {config.DOC_TABLE} ("
            f"id STRING PRIMARY KEY, path STRING, content STRING);"
        )
        self.execute(
            f"CREATE REL TABLE IF NOT EXISTS {config.REL_TABLE} ("
            f"FROM {config.NODE_TABLE} TO {config.NODE_TABLE}, "
            f"confidence DOUBLE, relation STRING, ts INT64, "
            # origin 'agent' marks facts an agent wrote; ended > 0 means replaced
            f"origin STRING DEFAULT 'api', ended INT64 DEFAULT 0, source STRING DEFAULT '');"
        )
        self.execute(
            f"CREATE REL TABLE IF NOT EXISTS {config.MENTIONS_TABLE} ("
            f"FROM {config.DOC_TABLE} TO {config.NODE_TABLE});"
        )
        self.migrate_schema()
        # HNSW index built later via build_vector_index(); writes stay visible to it after
        logger.info("Schema ready (node=%s, rel=%s)",
                    config.NODE_TABLE, config.REL_TABLE)

    def table_columns(self, table: str) -> set[str]:
        """Column names on a table; empty set when the table doesn't exist."""
        try:
            rows = self._fetch(f"CALL TABLE_INFO('{table}') RETURN *;")
        except Exception as exc:  # noqa: BLE001 — table absent, or older engine
            logger.debug("TABLE_INFO('%s') unavailable: %s", table, exc)
            return set()
        return {r["name"] for r in rows}

    def migrate_schema(self) -> list[str]:
        """Bring an older store up to the current shape. Returns what it added."""
        added: list[str] = []
        for table, columns in _added_columns().items():
            existing = self.table_columns(table)
            if not existing:
                continue  # freshly created above, already correct
            for name, sql_type, default in columns:
                if name in existing:
                    continue
                self.execute(
                    f"ALTER TABLE {table} ADD {name} {sql_type} DEFAULT {default};"
                )
                added.append(f"{table}.{name}")
                if (table, name) == (config.REL_TABLE, "relation"):
                    self._downgrade_legacy_confidence()
        if added:
            logger.warning(
                "Migrated %s to the 0.3 schema: added %s. Existing rows use the "
                "column default — reingest to populate real timestamps and relations.",
                self.db_path, ", ".join(added),
            )
        return added

    def _downgrade_legacy_confidence(self) -> None:
        """Reprice pre-0.3 edges as what they actually are: proximity guesses.

        The old writer stored every edge at 1.0, which made traversal flat. Left
        alone those edges would also outrank every typed relation (max 0.95) and
        could never be upgraded, since the ON MATCH guard needs a strictly higher
        confidence. The ALTER just labelled them all CO_OCCURS — so give them the
        CO_OCCURS weight to match.
        """
        weight = config.RELATION_WEIGHTS[config.RELATION_CO_OCCURS]
        self.execute(
            f"MATCH ()-[r:{config.REL_TABLE}]->() "
            f"WHERE r.confidence > $weight SET r.confidence = $weight;",
            {"weight": float(weight)},
        )
        logger.warning(
            "Repriced legacy edges to the %s weight (%.2f) so structured "
            "relations can outrank and upgrade them.",
            config.RELATION_CO_OCCURS, weight,
        )

    def build_vector_index(self) -> None:
        """(Re)build the HNSW index over current embeddings; call after ingestion."""
        self._load_vector_extension()
        try:
            self.execute(
                f"CALL DROP_VECTOR_INDEX('{config.NODE_TABLE}', "
                f"'{config.VECTOR_INDEX}');"
            )
        except Exception:  # noqa: BLE001 — no index to drop on first build
            pass
        self.execute(
            f"CALL CREATE_VECTOR_INDEX('{config.NODE_TABLE}', "
            f"'{config.VECTOR_INDEX}', 'embedding', metric := '{config.VECTOR_METRIC}');"
        )
        logger.info("Built vector index %s", config.VECTOR_INDEX)

    def upsert_node(
        self,
        node_id: str,
        label: str,
        node_type: str,
        embedding: Sequence[float],
        ts: int = 0,
    ) -> None:
        # no ON MATCH SET on label/type: never clobber a canonical node with a
        # noisier surface form. ts does move forward — recency is the newest fact.
        self._check_dim(embedding)
        self.execute(
            f"MERGE (e:{config.NODE_TABLE} {{id: $id}}) "
            f"ON CREATE SET e.label = $label, e.type = $type, e.ts = $ts, "
            f"e.embedding = $embedding "
            # CAST is load-bearing: the driver infers a small $ts (0 for undated
            # items) as INT8, and the CASE then overflows on a real epoch value.
            f"ON MATCH SET e.ts = CASE WHEN {_TS} > e.ts THEN {_TS} ELSE e.ts END",
            {"id": node_id, "label": label, "type": node_type, "ts": int(ts),
             "embedding": list(embedding)},
        )

    def add_relationship(
        self,
        from_id: str,
        to_id: str,
        confidence: float | None = None,
        relation: str = config.RELATION_CO_OCCURS,
        ts: int = 0,
    ) -> None:
        """Typed edge. Confidence defaults to the relation's configured weight,
        so a structural AUTHORED hop outranks a proximity guess."""
        if confidence is None:
            confidence = config.RELATION_WEIGHTS.get(
                relation, config.DEFAULT_RELATION_WEIGHT
            )
        self.execute(
            f"MATCH (a:{config.NODE_TABLE} {{id: $from_id}}), "
            f"(b:{config.NODE_TABLE} {{id: $to_id}}) "
            # api edges only: an agent's fact on the same pair is a separate edge
            f"MERGE (a)-[r:{config.REL_TABLE} {{origin: 'api'}}]->(b) "
            f"ON CREATE SET r.confidence = $confidence, r.relation = $relation, r.ts = $ts "
            # a stronger relation later (CO_OCCURS then AUTHORED) upgrades the edge.
            # SET items apply left to right, so relation must be decided BEFORE
            # confidence is overwritten — otherwise its guard compares the new
            # value against itself and the label never moves.
            f"ON MATCH SET r.relation = CASE WHEN $confidence > r.confidence "
            f"THEN $relation ELSE r.relation END, "
            f"r.ts = CASE WHEN {_TS} > r.ts THEN {_TS} ELSE r.ts END, "
            f"r.confidence = CASE WHEN $confidence > r.confidence "
            f"THEN $confidence ELSE r.confidence END",
            {"from_id": from_id, "to_id": to_id, "confidence": float(confidence),
             "relation": relation, "ts": int(ts)},
        )

    # --- agent-written memory: only ever touches origin='agent' edges ---------

    def add_memory_edge(
        self, from_id: str, to_id: str, relation: str, confidence: float, source: str, ts: int
    ) -> None:
        self.execute(
            f"MATCH (a:{config.NODE_TABLE} {{id: $from_id}}), "
            f"(b:{config.NODE_TABLE} {{id: $to_id}}) "
            f"MERGE (a)-[r:{config.REL_TABLE} {{origin: 'agent', relation: $relation, ended: 0}}]->(b) "
            f"ON CREATE SET r.confidence = $confidence, r.source = $source, r.ts = {_TS} "
            f"ON MATCH SET r.source = $source, r.ts = {_TS}",
            {"from_id": from_id, "to_id": to_id, "relation": relation,
             "confidence": float(confidence), "source": source, "ts": int(ts)},
        )

    def end_memory_edges(self, from_id: str, relation: str, keep_to_id: str, ts: int) -> int:
        """Mark this subject's other live agent facts of this relation as replaced."""
        match = (
            f"MATCH (a:{config.NODE_TABLE} {{id: $from_id}})-[r:{config.REL_TABLE}]->"
            f"(b:{config.NODE_TABLE}) WHERE r.origin = 'agent' AND r.relation = $relation "
            f"AND r.ended = 0 AND b.id <> $keep "
        )
        params = {"from_id": from_id, "relation": relation, "keep": keep_to_id}
        n = self._records(self.execute(match + "RETURN count(r) AS n;", params))[0]["n"]
        if n:
            self.execute(match + f"SET r.ended = {_TS};", {**params, "ts": int(ts)})
        return int(n)

    def live_memory_facts(self, limit: int) -> list[dict[str, Any]]:
        """The newest live agent facts, as labels, for the extractor to reuse."""
        return self._fetch(
            f"MATCH (a:{config.NODE_TABLE})-[r:{config.REL_TABLE}]->(b:{config.NODE_TABLE}) "
            f"WHERE r.origin = 'agent' AND r.ended = 0 "
            f"RETURN a.label AS subject, r.relation AS relation, b.label AS object "
            f"ORDER BY r.ts DESC LIMIT $limit;",
            {"limit": int(limit)},
        )

    def delete_memory_edges(self, from_id: str, relation: str, to_id: str) -> int:
        """Remove agent facts outright, history included. API facts are never touched."""
        match = (
            f"MATCH (a:{config.NODE_TABLE} {{id: $from_id}})-[r:{config.REL_TABLE}]->"
            f"(b:{config.NODE_TABLE} {{id: $to_id}}) "
            f"WHERE r.origin = 'agent' AND r.relation = $relation "
        )
        params = {"from_id": from_id, "relation": relation, "to_id": to_id}
        n = self._records(self.execute(match + "RETURN count(r) AS n;", params))[0]["n"]
        if n:
            self.execute(match + "DELETE r;", params)
        return int(n)

    def drop_orphan_memory_nodes(self) -> int:
        """Delete nodes memory created that no longer have any edge, so a forgotten
        name stops turning up in vector search."""
        match = (
            f"MATCH (e:{config.NODE_TABLE}) WHERE e.id STARTS WITH 'mem:' "
            f"AND NOT EXISTS {{ MATCH (e)-[:{config.REL_TABLE}]-() }} "
        )
        n = self._records(self.execute(match + "RETURN count(e) AS n;"))[0]["n"]
        if n:
            self.execute(match + "DETACH DELETE e;")
        return int(n)

    def upsert_document(
        self, doc_id: str, content: str | None = None, path: str | None = None
    ) -> None:
        # documents are raw source, not canonical: refresh content on re-ingestion
        self.execute(
            f"MERGE (d:{config.DOC_TABLE} {{id: $id}}) "
            f"ON CREATE SET d.path = $path, d.content = $content "
            f"ON MATCH  SET d.path = $path, d.content = $content",
            {"id": doc_id, "path": path or doc_id, "content": content or ""},
        )

    def add_mention(self, doc_id: str, entity_id: str) -> None:
        self.execute(
            f"MATCH (d:{config.DOC_TABLE} {{id: $doc_id}}), "
            f"(e:{config.NODE_TABLE} {{id: $entity_id}}) "
            f"MERGE (d)-[:{config.MENTIONS_TABLE}]->(e)",
            {"doc_id": doc_id, "entity_id": entity_id},
        )

    def find_nodes_by_label(self, label: str) -> list[dict[str, Any]]:
        """Exact, case-insensitive match of entities by their label."""
        return self._fetch(
            f"MATCH (e:{config.NODE_TABLE}) WHERE lower(e.label) = lower($label) "
            f"RETURN e.id AS id, e.label AS label, e.type AS type;",
            {"label": label},
        )

    def node_exists(self, node_id: str) -> bool:
        rows = self._fetch(
            f"MATCH (e:{config.NODE_TABLE} {{id: $id}}) RETURN e.id AS id LIMIT 1;",
            {"id": node_id},
        )
        return len(rows) > 0

    def vector_search(
        self,
        query_embedding: Sequence[float],
        k: int = config.CURATION_TOP_K,
    ) -> list[dict[str, Any]]:
        """Top-k cosine neighbours via the HNSW index; similarity = 1 - distance."""
        self._check_dim(query_embedding)
        result = self._fetch(
            f"CALL QUERY_VECTOR_INDEX('{config.NODE_TABLE}', "
            f"'{config.VECTOR_INDEX}', $q, {int(k)}) "
            f"RETURN node.id AS id, node.label AS label, node.type AS type, "
            f"node.ts AS ts, distance ORDER BY distance;",
            {"q": list(query_embedding)},
        )
        rows = []
        for r in result:
            distance = float(r["distance"])
            rows.append({
                "id": r["id"], "label": r["label"], "type": r["type"],
                "ts": int(r["ts"]) if r.get("ts") is not None else 0,
                "distance": distance, "similarity": 1.0 - distance,
            })
        return rows

    def neighbors(self, node_id: str, k: int = config.TOP_K_GRAPH) -> list[dict[str, Any]]:
        """One-hop graph neighbours, strongest edge first (deterministic order)."""
        return self._fetch(
            f"MATCH (a:{config.NODE_TABLE} {{id: $id}})"
            f"-[r:{config.REL_TABLE}]-(b:{config.NODE_TABLE}) "
            f"RETURN b.id AS id, b.label AS label, b.type AS type, "
            f"r.confidence AS confidence "
            f"ORDER BY r.confidence DESC, b.id ASC "
            f"LIMIT $k;",
            {"id": node_id, "k": k},
        )

    def node_degree(self, node_id: str) -> int:
        """Distinct one-hop neighbour count — used to detect hub super-nodes."""
        rows = self._fetch(
            f"MATCH (a:{config.NODE_TABLE} {{id: $id}})"
            f"-[r:{config.REL_TABLE}]-(b:{config.NODE_TABLE}) "
            f"RETURN count(DISTINCT b.id) AS d;",
            {"id": node_id},
        )
        return int(rows[0]["d"]) if rows else 0

    def expand_frontier(
        self, node_ids: list[str], k: int, max_degree: int
    ) -> dict[str, list[dict[str, Any]]]:
        """Batched 1-hop expansion of a whole frontier in one query (avoids N+1)."""
        if not node_ids:
            return {}
        # both directions, each tagged, so "PR BLOCKED_BY Issue" can't be read backwards
        ret = (
            f"WHERE a.id IN $ids AND r.ended = 0 "
            f"RETURN a.id AS from_id, b.id AS to_id, b.label AS label, "
            f"b.type AS type, b.ts AS ts, r.confidence AS confidence, "
            f"r.relation AS relation, r.origin AS origin, r.source AS source, "
        )
        node, rel = config.NODE_TABLE, config.REL_TABLE
        rows = self._fetch(
            f"MATCH (a:{node})-[r:{rel}]->(b:{node}) {ret} true AS out "
            f"UNION ALL MATCH (a:{node})<-[r:{rel}]-(b:{node}) {ret} false AS out;",
            {"ids": list(node_ids)},
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(r["from_id"], []).append({
                "out": bool(r["out"]),
                "id": r["to_id"], "label": r["label"], "type": r["type"],
                "ts": int(r["ts"]) if r.get("ts") is not None else 0,
                "relation": r.get("relation") or config.RELATION_CO_OCCURS,
                "confidence": float(r["confidence"])
                if r["confidence"] is not None else 1.0,
                "origin": r.get("origin") or "api",
                "source": r.get("source") or "",
            })
        out: dict[str, list[dict[str, Any]]] = {}
        for from_id, nbrs in grouped.items():
            # Hubness is per relation, not per node. A repo TOUCHES everything,
            # so that relation says nothing specific and is dropped — but the
            # repo's other edges still work. Judging the node as a whole would
            # hide any PR with a wide diff, which is the opposite of the point.
            by_relation: dict[str, list[dict[str, Any]]] = {}
            for n in nbrs:
                by_relation.setdefault(n["relation"], []).append(n)
            kept = [
                n
                for group in by_relation.values()
                if len({x["id"] for x in group}) <= max_degree
                for n in group
            ]
            if not kept:
                continue  # every relation fans out too wide: a true hub
            kept.sort(key=lambda n: (-n["confidence"], n["id"]))
            # agent facts weigh less, so on a busy node the top k would always cut them
            extra = [n for n in kept[k:] if n["origin"] == "agent"][:k]
            out[from_id] = kept[:k] + extra
        return out

    def documents_for_entities(self, entity_ids: list[str]) -> dict[str, list[dict]]:
        """Chunk text of every Document mentioning the given entities, keyed by entity id."""
        if not entity_ids:
            return {}
        rows = self._fetch(
            f"MATCH (d:{config.DOC_TABLE})-[:{config.MENTIONS_TABLE}]->"
            f"(e:{config.NODE_TABLE}) "
            f"WHERE e.id IN $ids "
            f"RETURN e.id AS entity_id, d.id AS doc_id, d.path AS path, "
            f"d.content AS content;",
            {"ids": entity_ids},
        )
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            grouped.setdefault(r["entity_id"], []).append(
                {"doc_id": r["doc_id"], "path": r["path"], "content": r["content"]}
            )
        return grouped

    def subgraph(self, node_ids: list[str]) -> dict:
        """Requested nodes plus their 1-hop neighbors and the edges among that set."""
        if not node_ids:
            return {"nodes": [], "edges": []}

        # optional match so isolated requested nodes still appear
        rows = self._fetch(
            f"MATCH (a:{config.NODE_TABLE}) WHERE a.id IN $ids "
            f"OPTIONAL MATCH (a)-[:{config.REL_TABLE}]-(b:{config.NODE_TABLE}) "
            f"RETURN a.id AS a_id, a.label AS a_label, a.type AS a_type, "
            f"b.id AS b_id, b.label AS b_label, b.type AS b_type;",
            {"ids": node_ids},
        )

        requested = set(node_ids)
        nodes: dict[str, dict] = {}

        def _add(nid, label, ntype):
            if nid is not None and nid not in nodes:
                nodes[nid] = {"id": nid, "label": label, "type": ntype,
                              "requested": nid in requested}

        for r in rows:
            _add(r["a_id"], r["a_label"], r["a_type"])
            _add(r["b_id"], r["b_label"], r["b_type"])

        # edges strictly between visible nodes
        all_ids = list(nodes)
        edge_rows = self._fetch(
            f"MATCH (a:{config.NODE_TABLE})-[r:{config.REL_TABLE}]->"
            f"(b:{config.NODE_TABLE}) "
            f"WHERE a.id IN $ids AND b.id IN $ids "
            f"RETURN a.id AS source, b.id AS target, r.confidence AS confidence, "
            f"r.relation AS relation;",
            {"ids": all_ids},
        ) if all_ids else []
        edges = [
            {"source": r["source"], "target": r["target"],
             "confidence": r["confidence"],
             "relation": r.get("relation") or config.RELATION_CO_OCCURS}
            for r in edge_rows
        ]
        return {"nodes": list(nodes.values()), "edges": edges}

    def count_nodes(self) -> int:
        rows = self._fetch(
            f"MATCH (e:{config.NODE_TABLE}) RETURN count(e) AS n;")
        return int(rows[0]["n"]) if rows else 0

    def top_entities(self, limit: int = 12) -> list[dict[str, Any]]:
        """Most-connected entities (highest distinct degree), with type."""
        # aggregate via WITH before ordering; ordering by a.label alongside the aggregate
        # fails in Kuzu ("Variable a is not in scope")
        return self._fetch(
            f"MATCH (a:{config.NODE_TABLE})-[r:{config.REL_TABLE}]-(b:{config.NODE_TABLE}) "
            f"WITH a, count(DISTINCT b) AS degree "
            f"RETURN a.id AS id, a.label AS label, a.type AS type, degree "
            f"ORDER BY degree DESC, a.label ASC "
            f"LIMIT $limit;",
            {"limit": int(limit)},
        )

    @staticmethod
    def _check_dim(embedding: Sequence[float]) -> None:
        if len(embedding) != config.EMBED_DIM:
            raise ValueError(
                f"Embedding has {len(embedding)} dims, expected {config.EMBED_DIM}."
            )

    @staticmethod
    def _records(result) -> list[dict[str, Any]]:
        return result.get_as_df().to_dict(orient="records")

    def close(self) -> None:
        """Drain the read pool and close every connection (idempotent).

        Safe across the hot-swap path: ``/api/graphs/switch`` builds a new
        TraceDB and closes the old one, so each pool is owned by exactly one
        TraceDB and never outlives it.
        """
        if self._closed:
            return
        self._closed = True
        handles = list(self._read_conns) + [self._write_conn, self._db]
        for handle in handles:
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass
        logger.info("Closed LadybugDB at %s", self.db_path)

    def __enter__(self) -> "TraceDB":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def get_db(db_path: str | Path = config.DB_PATH, *, init: bool = True) -> TraceDB:
    db = TraceDB(db_path)
    if init:
        db.init_schema()
    return db
