"""Freeze a repo's recent history for the evals: python eval/freeze.py owner/name [--prs 500]"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from graphsight_memory import github as gh


def scrub(text: str | None) -> str:
    """Commit trailers carry people's email addresses, which don't belong in this repo."""
    return re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "email", text or "")


ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("repo")
ap.add_argument("--prs", type=int, default=500)
ap.add_argument("--name", help="file name in corpus/, default from the repo")
args = ap.parse_args()
token = gh.github_token()
with ThreadPoolExecutor(3) as pool:
    jobs = [pool.submit(f, args.repo, n, token) for f, n in
            ((gh.fetch_merged_prs, args.prs), (gh.fetch_issues, args.prs), (gh.fetch_commits, 300))]
    pulls, issues, commits = (j.result() for j in jobs)
print("PRs missing details:", gh.attach_pr_details(args.repo, pulls, token, files=True, reviews=True))
snap = gh.prune(pulls, issues, commits)
for row in snap["pulls"] + snap["issues"]:
    row["title"], row["body"] = scrub(row["title"]), scrub(row["body"])[:2000]  # all the graph reads
for row in snap["commits"]:
    row["commit"]["message"] = scrub(row["commit"]["message"])  # not file names: ruff's contain an @
out = Path(__file__).parent / f"corpus/{args.name or re.sub(r'[^a-z0-9]+', '_', args.repo.lower())}.json.gz"
out.write_bytes(gzip.compress(json.dumps(snap, separators=(",", ":")).encode(), 9, mtime=0))
print(out.name, {k: len(v) for k, v in snap.items()}, out.stat().st_size // 1000, "KB")
