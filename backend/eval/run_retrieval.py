"""Is the right answer in what was retrieved? No model calls, so it's free and repeatable.

    python eval/run_retrieval.py pallets_click pytest_dev_pytest
    python eval/run_retrieval.py --scale astral_sh_ruff

--scale writes the questions from the records themselves, on a repo too large for one prompt.
A pass means every gold name is in the retrieved text. It doesn't mean a model would answer.
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import random
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from eval.run import BM25, K, records  # noqa: E402  (also pins the clock)
from graphsight_memory import Memory  # noqa: E402

PER_KIND = 25


def load(name: str) -> dict:
    path = HERE / f"corpus/{name}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(gzip.decompress(path.with_suffix(".json.gz").read_bytes()))


def scale_tasks(corpus: dict) -> list[dict]:
    pulls = sorted(corpus["pulls"], key=lambda p: p["merged_at"], reverse=True)
    rng = random.Random(7)
    pick = lambda xs: rng.sample(xs, min(PER_KIND, len(xs)))  # noqa: E731
    who = lambda p: p["user"]["login"]  # noqa: E731
    pr = lambda p: f"PR #{p['number']}"  # noqa: E731
    by_file, by_person = defaultdict(list), defaultdict(list)
    for p in pulls:  # newest first, so [0] is the latest
        if who(p):
            by_person[who(p)].append(p)
            for f in p["files"]:
                by_file[f["filename"]].append(p)
    out = []
    add = lambda kind, q, *gold: out.append({"category": kind, "question": q, "gold": list(gold)})  # noqa: E731
    for p in pick([p for p in pulls if who(p)]):
        add("author", f"Who authored {pr(p)}?", who(p))
    for p in pick([p for p in pulls if any(r["user"]["login"] not in (None, who(p)) for r in p["reviews"])]):
        add("reviewers", f"Who reviewed {pr(p)}?",
            *sorted({r["user"]["login"] for r in p["reviews"]} - {None, who(p)}))
    for p in pick(pulls):
        add("title", f"Which PR was about: {p['title']}?", pr(p))
    for f in pick(sorted(f for f, ps in by_file.items() if 2 <= len(ps) <= 10)):
        add("file, quiet", f"Who last changed {f}, and in which PR?", who(by_file[f][0]), pr(by_file[f][0]))
    for f in pick(sorted(f for f, ps in by_file.items() if len(ps) > 10)):
        add("file, busy", f"Who last changed {f}, and in which PR?", who(by_file[f][0]), pr(by_file[f][0]))
    for w in pick(sorted(w for w, ps in by_person.items() if len(ps) > 10)):
        add("person, busy", f"Which PR did {w} merge most recently?", pr(by_person[w][0]))
    newest = pulls[0]
    for q in ("Who wrote the most recent changes?", "What was the latest PR to be merged?",
              "What changed recently?", "Show me the newest PR and who wrote it."):
        add("latest", q, who(newest), pr(newest))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="+")
    ap.add_argument("--scale", action="store_true")
    ap.add_argument("--misses", action="store_true", help="print the questions the graph missed")
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    for name in args.corpus:
        corpus = load(name)
        tasks = scale_tasks(corpus) if args.scale else [
            json.loads(x) for x in (HERE / f"tasks/{name}.jsonl").read_text(encoding="utf-8").splitlines()]
        docs = records(corpus)
        bm25 = BM25(docs)
        rows, spent = defaultdict(lambda: [0, 0, 0]), 0.0
        size = [0, 0]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, Memory(Path(tmp) / "g.lbug") as mem:
            t = time.perf_counter()
            mem.load("eval/repo", corpus)
            built = time.perf_counter() - t
            for task in tasks:
                gold = [g.lower() for g in task["gold"]]
                if not gold:
                    continue
                t = time.perf_counter()
                graph = mem.recall(task["question"]).text
                spent += time.perf_counter() - t
                plain = "\n".join(docs[i] for i in bm25.top(task["question"], K))
                hit = [all(g in text.lower() for g in gold) for text in (graph, plain)]
                size[0] += len(graph)
                size[1] += len(plain)
                for key in (task["category"], "all"):
                    rows[key][0] += 1
                    rows[key][1] += hit[0]
                    rows[key][2] += hit[1]
                if args.misses and not hit[0]:
                    print("  missed:", task["question"], task["gold"])
        n = rows["all"][0]
        print(f"\n{name}: {len(docs)} records, about {sum(map(len, docs)) // 4:,} tokens. "
              f"Built in {built:.0f}s, {1000 * spent / n:.0f} ms a question.")
        print(f"| Question | tasks | graph | BM25 |\n|---|---|---|---|")
        for key, (total, g, b) in rows.items():
            if key != "all":
                print(f"| {key} | {total} | {g} | {b} |")
        print(f"| **all** | {n} | {rows['all'][1]} | {rows['all'][2]} |")
        print(f"Characters retrieved per question: graph {size[0] // n:,}, BM25 {size[1] // n:,}")


if __name__ == "__main__":
    main()
