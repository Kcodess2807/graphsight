"""Read a repo's merged PRs, issues and commits from the GitHub REST API."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
_PER_PAGE = 100          # GitHub's max page size
_MAX_PR_FILES = 3000     # GitHub's own hard cap on a PR's file list
_MAX_PR_REVIEWS = 200
_DETAIL_WORKERS = 8      # concurrent per-PR detail fetches


def github_token() -> str | None:
    """GITHUB_TOKEN or GH_TOKEN, else the login the GitHub CLI already has."""
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if token:
        return token
    try:
        out = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"], text=True,
                             capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _headers(token: str | None) -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _get(url: str, token: str | None, params: dict | None = None):
    import requests

    resp = requests.get(url, headers=_headers(token), params=params, timeout=30)
    if resp.status_code != 200:
        if resp.status_code == 401:
            raise RuntimeError("GitHub refused the token (401). Check GITHUB_TOKEN, which a .env file here can also set, or remove it and run: gh auth login")
        hint = ("" if token or resp.status_code not in (403, 429) else
                " Set GITHUB_TOKEN: GitHub allows 60 requests an hour without one.")
        raise RuntimeError(f"GitHub API {resp.status_code} for {url}: {resp.text[:200]}{hint}")
    return resp.json()


_MAX_PAGES = 20


def _paged(url: str, limit: int, token: str | None, params: dict,
           keep=lambda item: True) -> list[dict]:
    """Page an endpoint until `limit` kept items, or the listing runs out."""
    out: list[dict] = []
    page = 1
    # ponytail: stops after _MAX_PAGES. A repo whose PRs are closed unmerged, or whose
    # issues live elsewhere, would page forever, and GitHub refuses deep pages with a 422.
    while len(out) < limit and page <= _MAX_PAGES:
        batch = _get(url, token, {**params, "per_page": _PER_PAGE, "page": page})
        if not batch:
            break
        out.extend(item for item in batch if keep(item))
        # a short page is the last page, which saves one request per call
        if len(batch) < _PER_PAGE:
            break
        page += 1
    return out[:limit]


def fetch_merged_prs(repo: str, limit: int, token: str | None) -> list[dict]:
    """Merged PRs, last updated first. GitHub's default is last opened first, which
    misses an old PR that was merged yesterday."""
    prs = _paged(f"{GITHUB_API}/repos/{repo}/pulls", limit, token,
                 {"state": "closed", "sort": "updated", "direction": "desc"}, keep=lambda pr: bool(pr.get("merged_at")))
    mark_branches(prs)
    return prs


def mark_branches(prs: list[dict]) -> None:
    """Note PRs merged outside the default branch, and the ones that only move merged work
    between long-lived branches, such as dev into staging."""
    ref = lambda pr, end: (pr.get(end) or {}).get("ref")  # noqa: E731
    repo = lambda pr, end: (pr.get(end) or {}).get("repo") or {}  # noqa: E731
    bases = {ref(pr, "base") for pr in prs}
    # a fork's main is not this repo's main
    own = [pr for pr in prs if ref(pr, "head") and repo(pr, "head").get("full_name") == repo(pr, "base").get("full_name")]
    heads = Counter(ref(pr, "head") for pr in own)
    for pr in prs:
        if ref(pr, "base") and ref(pr, "base") != repo(pr, "base").get("default_branch"):
            pr["merged_into"] = ref(pr, "base")
    for pr in own:
        head = ref(pr, "head")
        # merged more than once, because one PR stacked on another also uses its branch as a base
        # or a one-off branch cut for it, which only its name gives away: promote/dev-to-staging
        if (head == repo(pr, "base").get("default_branch") or (head in bases and heads[head] > 1)
                or (pr.get("merged_into") and re.match(r"promot(e|ion)\b", head, re.I))):
            pr["promotes"], pr["merged_into"] = head, ref(pr, "base")


def fetch_issues(repo: str, limit: int, token: str | None) -> list[dict]:
    """Issues only: the endpoint also returns PRs, which are dropped here."""
    if limit <= 0:
        return []
    return _paged(f"{GITHUB_API}/repos/{repo}/issues", limit, token,
                  {"state": "all"}, keep=lambda i: "pull_request" not in i)


def fetch_commits(repo: str, limit: int, token: str | None) -> list[dict]:
    if limit <= 0:
        return []
    return _paged(f"{GITHUB_API}/repos/{repo}/commits", limit, token, {})


# one GraphQL request returns files, reviews and linked issues for a batch of PRs
_PR_FIELDS = """number
files(first: 100) { totalCount nodes { path } }
reviews(first: 50) { nodes { author { login } } }
closingIssuesReferences(first: 20) { nodes { number repository { nameWithOwner } } }"""
_BATCH = 25


def _batch_details(repo: str, prs: list[dict], token: str) -> list[dict]:
    """Fill files, reviews and closes for these PRs. Returns the ones it couldn't fill."""
    import requests

    owner, name = repo.split("/", 1)
    wanted = " ".join(f"p{pr['number']}: pullRequest(number: {int(pr['number'])}) {{ {_PR_FIELDS} }}"
                      for pr in prs)
    query = f"query($o: String!, $n: String!) {{ repository(owner: $o, name: $n) {{ {wanted} }} }}"
    try:
        resp = requests.post(f"{GITHUB_API}/graphql", headers=_headers(token), timeout=60,
                             json={"query": query, "variables": {"o": owner, "n": name}})
        found = ((resp.json().get("data") or {}).get("repository") or {}) if resp.status_code == 200 else {}
    except (requests.RequestException, ValueError) as exc:
        logger.debug("[%s] batch detail fetch failed: %s", repo, exc)
        found = {}
    left = []
    for pr in prs:
        got = found.get(f"p{pr['number']}")
        # a PR with more files than one page holds goes to the paged endpoint
        if not got or not got["files"] or (got["files"]["totalCount"] > 100 and not pr.get("promotes")):
            left.append(pr)
            continue
        pr["files"] = [{"filename": f["path"]} for f in got["files"]["nodes"]]
        pr["reviews"] = [{"user": r["author"]} for r in got["reviews"]["nodes"]]
        pr["closes"] = [i["number"] for i in got["closingIssuesReferences"]["nodes"]
                        if i["repository"]["nameWithOwner"].lower() == repo.lower()]
    return left


def attach_pr_details(repo: str, prs: list[dict], token: str | None, *,
                      files: bool = False, reviews: bool = False,
                      workers: int = _DETAIL_WORKERS) -> int:
    """Fill each PR's `files` / `reviews` in place. With a token, 25 PRs per request and
    their linked issues as `closes`; otherwise one request per PR per kind.
    Returns how many PRs came back incomplete."""
    if not (files or reviews):
        return 0
    todo = [pr for pr in prs if pr.get("number")]

    def fetch_one(pr: dict) -> None:
        base = f"{GITHUB_API}/repos/{repo}/pulls/{pr['number']}"
        if files and not pr.get("promotes"):
            pr["files"] = _paged(f"{base}/files", _MAX_PR_FILES, token, {})
        if reviews:
            pr["reviews"] = _paged(f"{base}/reviews", _MAX_PR_REVIEWS, token, {})

    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        if token and files and reviews:
            batches = [todo[i:i + _BATCH] for i in range(0, len(todo), _BATCH)]
            todo = [pr for left in pool.map(lambda b: _batch_details(repo, b, token), batches)
                    for pr in left]
        for pr, fut in [(pr, pool.submit(fetch_one, pr)) for pr in todo]:
            try:
                fut.result()
            except Exception as exc:  # noqa: BLE001 — one bad PR isn't fatal
                failed += 1
                last = exc
    if failed:
        logger.warning("[%s] files or reviews are missing for %d of %d PRs: %s",
                       repo, failed, len(prs), last)
    return failed


def prune(prs: list[dict], issues: list[dict], commits: list[dict]) -> dict:
    """Only the fields the graph reads: a raw GitHub payload is mostly URLs."""
    user = lambda x: {"login": (x.get("user") or {}).get("login")}  # noqa: E731
    return {
        "pulls": [{
            **{k: pr.get(k) for k in ("number", "title", "body", "html_url",
                                      "merged_at", "closed_at", "created_at")},
            "user": user(pr),
            "files": [{"filename": f.get("filename")} for f in pr.get("files") or []],
            "reviews": [{"user": user(r)} for r in pr.get("reviews") or []],
            **{k: pr[k] for k in ("closes", "merged_into", "promotes") if pr.get(k)},
        } for pr in prs],
        "issues": [{
            **{k: i.get(k) for k in ("number", "title", "body", "html_url", "created_at")},
            "user": user(i),
        } for i in issues],
        "commits": [{
            "sha": c.get("sha"),
            "author": {"login": (c.get("author") or {}).get("login")},
            "commit": {
                "message": (c.get("commit") or {}).get("message"),
                "author": {k: ((c.get("commit") or {}).get("author") or {}).get(k)
                           for k in ("name", "date")},
            },
        } for c in commits],
    }
