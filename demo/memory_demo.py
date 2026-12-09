"""The graph memory engine on real data, offline: pydantic's GitHub history from a
committed snapshot. No API key, no network, no LLM call.

    python demo/memory_demo.py            # runs straight through
    python demo/memory_demo.py --pause    # waits for Enter between steps
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from graphsight_memory import Memory, config

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "backend/eval/corpus/pydantic_pydantic.json"
FILE = "tests/test_titles.py"
JOIN = "Who authored the PR that touches the file the schema team owns?"
OWNER = f"which team owns {FILE}?"
PAUSE = "--pause" in sys.argv


def step(title: str) -> None:
    if PAUSE:
        input()
    print(f"\n=== {title}")


def show(recall, only=lambda f: True, limit: int = 8) -> None:
    facts = [f for f in recall.facts if only(f)]
    for f in facts[:limit]:
        print("   ", f.text, f"  <- remembered, source: {f.source}" if f.remembered else "")
    if not facts:
        print("    (no matching facts)")


def main() -> None:
    config.GROQ_API_KEY = config.OPENROUTER_API_KEY = None   # keep the run offline

    with tempfile.TemporaryDirectory() as tmp, Memory(Path(tmp) / "demo.lbug") as mem:
        step("1. Build the graph from GitHub history (25 PRs, 25 issues, 25 commits)")
        stats = mem.load("pydantic/pydantic", SNAPSHOT)
        print(f"    {stats['nodes']} nodes, {stats['edges']} typed edges: {stats['by_relation']}")

        step("2. A lookup: 'who authored PR #14299?'")
        r = mem.recall("who authored PR #14299?")
        i = r.trace["intent"]
        print(f"    intent {i['type']}: vector weight {i['alpha']}, graph weight {i['beta']}")
        print(f"    exact ID match seeds the walk: {r.trace['execution_path']['linked_seeds']}")
        show(r, lambda f: "14299" in f.text)

        about_file = lambda f: FILE in f.text or "14299" in f.text  # noqa: E731
        step(f"3. A join GitHub can't answer alone: '{JOIN}'")
        show(mem.recall(JOIN), about_file)

        step("4. Tell it one fact, then ask again")
        mem.remember(FILE, "OWNED_BY", "schema team", source="standup 2026-12-01")
        print(f"    remember({FILE!r}, 'OWNED_BY', 'schema team')")
        show(mem.recall(JOIN), about_file)
        print("    team -> file -> PR -> author: three hops, one told fact joined to two GitHub facts")

        step("5. The fact changes: replace it")
        mem.remember(FILE, "OWNED_BY", "docs team", source="reorg memo", replace=True)
        show(mem.recall(OWNER), lambda f: f.remembered)

        step("6. The fact stops being true: retract it")
        print(f"    retracted {mem.retract(FILE, 'OWNED_BY')} fact")
        show(mem.recall(OWNER), lambda f: f.remembered)

        step("7. GitHub facts can't be forgotten")
        print(f"    forget('PR #14299', 'TOUCHES', {FILE!r}) deleted "
              f"{mem.forget('PR #14299', 'TOUCHES', FILE)} facts")

        step("8. A semantic question: 'explain the recent changes to serialization'")
        r = mem.recall("explain the recent changes to serialization")
        i = r.trace["intent"]
        print(f"    intent {i['type']}: vector weight {i['alpha']}, graph weight {i['beta']}")
        print(f"    {'node':<34}{'total':>7}{'vector':>8}{'graph':>7}{'recency':>9}{'age (days)':>12}")
        for n in r.results[:5]:
            age = "" if n.age_days is None else f"{n.age_days:.0f}"
            print(f"    {n.label:<34}{n.score_total:>7.3f}{n.score_vector:>8.3f}"
                  f"{n.score_graph:>7.3f}{n.recency:>9.2f}{age:>12}")
        print("    total = (alpha * vector + beta * graph) * recency")


if __name__ == "__main__":
    main()
