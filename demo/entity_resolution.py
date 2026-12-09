"""Two-tier entity resolution on real similarity scores. Offline: the LLM question
of the grey zone is printed instead of sent, and answered NO, which is the
engine's own fail-safe.

    python demo/entity_resolution.py
"""

import tempfile
from pathlib import Path

from graphsight_memory import config
from graphsight_memory.curation import CurationEngine, IngestStats
from graphsight_memory.db import TraceDB
from graphsight_memory.extract import ExtractedEntity

KNOWN = ["checkout-service", "Stripe SDK", "PostgreSQL", "payments team"]
INCOMING = ["checkout service", "stripe-sdk", "payment team", "Postgres",
            "payment-service", "billing team"]


def entity(name: str) -> ExtractedEntity:
    return ExtractedEntity(name, "Service", 1.0, 0, len(name), "demo")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = TraceDB(Path(tmp) / "er.lbug")
        db.init_schema()
        engine = CurationEngine(db)

        def ask(name: str, canonical: str) -> bool:
            print(f"{'':<20}  grey zone: one LLM call, \"Are '{name}' and '{canonical}' "
                  "the exact same entity?\" (NO here)")
            return False
        engine._ask_same_entity = ask

        for name in KNOWN:
            engine._resolve(entity(name), IngestStats())
        print(f"graph holds: {KNOWN}")
        print(f"fast merge at cosine >= {config.FAST_MERGE_THRESHOLD}, "
              f"LLM asked from {config.DEEP_MERGE_THRESHOLD}\n")
        print(f"{'incoming name':<20}  {'closest known':<18}{'cosine':>7}   decision")

        for name in INCOMING:
            top = engine._search(engine._embed(name))[0]
            node = engine._resolve(entity(name), IngestStats())
            decision = f"merged into {node}" if node == top["id"] else f"new node {node}"
            print(f"{name:<20}  {top['label']:<18}{top['similarity']:>7.3f}   {decision}")
        db.close()


if __name__ == "__main__":
    main()
