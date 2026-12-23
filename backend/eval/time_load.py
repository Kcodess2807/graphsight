"""Measure snapshot loading and question retrieval latency.

Run from backend/:
    python eval/time_load.py pallets_click

The first run may download the embedding model used by the memory engine.
That one-time setup cost is separate from the measured snapshot load time.
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import random
import statistics
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUESTION_COUNT = 20
QUESTION_SEED = 7


def load_corpus(name: str) -> dict:
    """Read a JSON snapshot, transparently decompressing .json.gz snapshots."""
    path = HERE / "corpus" / f"{name}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))

    compressed_path = path.with_suffix(".json.gz")
    if compressed_path.is_file():
        with gzip.open(compressed_path, "rt", encoding="utf-8") as source:
            return json.load(source)

    raise FileNotFoundError(
        f"No snapshot found for {name!r}. Expected {path.name} or "
        f"{compressed_path.name} in {path.parent}."
    )


def load_questions(name: str) -> list[str]:
    """Choose a stable sample of answerable, standalone evaluation questions."""
    # Some corpora use a different task-file name, and task files are a mix
    # of JSON arrays and JSONL records.
    task_names = {
        "home_assistant_core": "home_assistant_gh",
    }
    task_name = task_names.get(name, name)
    tasks_dir = HERE / "tasks"
    jsonl_path = tasks_dir / f"{task_name}.jsonl"
    json_path = tasks_dir / f"{task_name}.json"

    if jsonl_path.is_file():
        tasks = [
            json.loads(line)
            for line in jsonl_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        tasks_path = jsonl_path
    elif json_path.is_file():
        task_data = json.loads(json_path.read_text(encoding="utf-8"))
        tasks = task_data.get("tasks", []) if isinstance(task_data, dict) else task_data
        tasks_path = json_path
    else:
        expected = f"{jsonl_path.name} or {json_path.name}"
        raise FileNotFoundError(
            f"No question file found for {name!r}. Expected {expected} "
            f"in {tasks_dir}."
        )

    # Follow-ups rely on an earlier seed interaction; unanswerable questions
    # test absence of evidence rather than retrieval performance.
    eligible = [
        task for task in tasks
        if task.get("category") not in {"followup", "unanswerable"}
        and task.get("question")
        and task.get("gold")
    ]
    if not eligible:
        raise ValueError(f"No standalone answerable questions found in {tasks_path}")

    rng = random.Random(QUESTION_SEED)
    selected = rng.sample(eligible, min(QUESTION_COUNT, len(eligible)))
    return [task["question"] for task in selected]


def benchmark(name: str) -> None:
    # Import after argument parsing and corpus/task validation so setup failures
    # are easier to distinguish from the measured operations.
    from graphsight_memory import Memory

    corpus = load_corpus(name)
    questions = load_questions(name)

    load_seconds: float
    query_seconds: list[float] = []

    with tempfile.TemporaryDirectory(prefix="graphsight-eval-") as tmp:
        database_path = Path(tmp) / "benchmark.lbug"
        with Memory(database_path) as memory:
            # Initialise the embedding model before timing snapshot loading.
            memory.router.embed_query("warm up")

            start = time.perf_counter()
            memory.load(f"eval/{name}", corpus)
            load_seconds = time.perf_counter() - start

            for question in questions:
                start = time.perf_counter()
                memory.recall(question)
                query_seconds.append(time.perf_counter() - start)

    median_ms = statistics.median(query_seconds) * 1000
    slowest_ms = max(query_seconds) * 1000

    print(f"Corpus: {name}")
    print(f"Questions: {len(query_seconds)}")
    print(f"Snapshot load: {load_seconds:.3f} seconds")
    print(f"Median question time: {median_ms:.2f} ms")
    print(f"Slowest question time: {slowest_ms:.2f} ms")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus", help="snapshot name in eval/corpus/")
    args = parser.parse_args()

    logging.disable(logging.WARNING)
    benchmark(args.corpus)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
