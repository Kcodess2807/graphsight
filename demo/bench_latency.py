"""Latency of one recall, end to end on CPU: embed the question, HNSW search,
graph walk, score fusion, context build. No LLM call, no network.

    python demo/bench_latency.py
    python demo/bench_latency.py --corpus backend/eval/corpus/pydantic_pydantic.json -n 100
"""

from __future__ import annotations

import argparse
import statistics
import tempfile
import time
from pathlib import Path

from graphsight_memory import Memory, config

ROOT = Path(__file__).resolve().parents[1]

# every question routes on a keyword, so intent never needs an LLM
QUESTIONS = [
    "who authored the most recent pull request?",
    "which PR fixed a bug in option parsing?",
    "who reviewed the changes to the documentation?",
    "which issue does the latest PR resolve?",
    "explain the recent changes to the test suite",
    "which files did the last merged PR touch?",
    "who reported the issue about error messages?",
    "explain how type hints changed",
]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--corpus", type=Path, default=ROOT / "backend/eval/corpus/pallets_click.json")
    p.add_argument("-n", type=int, default=64, help="timed recalls")
    args = p.parse_args()

    config.GROQ_API_KEY = config.OPENROUTER_API_KEY = None   # keep the run offline

    with tempfile.TemporaryDirectory() as tmp, Memory(Path(tmp) / "bench.lbug") as mem:
        t = time.perf_counter()
        stats = mem.load(args.corpus.stem.replace("_", "/", 1), args.corpus)
        print(f"graph   {stats['nodes']} nodes, {stats['edges']} typed edges "
              f"(built in {time.perf_counter() - t:.1f}s from {args.corpus.name})")
        print(f"config  {config.EMBED_MODEL}, {config.EMBED_DIM}-dim HNSW, "
              f"up to {config.GRAPH_MAX_HOPS} hops")

        for q in QUESTIONS:                                  # warm-up, not timed
            mem.recall(q)

        ms = []
        for i in range(args.n):
            t = time.perf_counter()
            r = mem.recall(QUESTIONS[i % len(QUESTIONS)])
            ms.append((time.perf_counter() - t) * 1000)
            assert r.results, "a recall came back empty"
        ms.sort()

    def pct(q: float) -> float:
        return ms[min(len(ms) - 1, int(len(ms) * q))]

    print(f"recall  p50 {pct(.5):.0f} ms, p95 {pct(.95):.0f} ms, mean {statistics.mean(ms):.0f} ms,"
          f" min/max {ms[0]:.0f}/{ms[-1]:.0f} ms   (n={args.n}, warm, CPU)")


if __name__ == "__main__":
    main()
