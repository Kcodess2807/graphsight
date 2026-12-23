"""Build the memory graph straight from GitHub's structured payloads.

The API already knows who authored a PR, which issue it closes, and which
files it touched — so we read those relations instead of guessing them from
word proximity. Every edge here is a fact from the payload, never an
inference, and every node carries the event's timestamp for recency scoring.

Text extraction (extract.py + curation.py) still runs for prose; this module
covers the part of the graph that structure can answer exactly.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Iterable

from . import config

if TYPE_CHECKING:  # the builder only needs upsert_node/add_relationship
    from .db import TraceDB

logger = logging.getLogger(__name__)

# "Fixes #982", "closes JIRA-77" in a PR body — GitHub only auto-links some of these
_CLOSES_RE = re.compile(
    r"\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\s*:?\s+"
    r"(?:https?://github\.com/(?P<url_repo>[\w.-]+/[\w.-]+)/issues/(?P<url_number>\d+)"
    r"|(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<number>\d+))",
    re.IGNORECASE,
)


def _closes_refs(text: str, repo: str) -> set[int]:
    refs: set[int] = set()
    for match in _CLOSES_RE.finditer(text or ""):
        ref_repo = match.group("repo") or match.group("url_repo")
        if ref_repo and ref_repo.casefold() != repo.casefold():
            continue
        refs.add(int(match.group("number") or match.group("url_number")))
    return refs


@dataclass
class GraphStats:
    nodes: int = 0
    edges: int = 0
    by_relation: dict[str, int] = field(default_factory=dict)

    def count(self, relation: str) -> None:
        self.edges += 1
        self.by_relation[relation] = self.by_relation.get(relation, 0) + 1


def parse_ts(value: str | None) -> int:
    """GitHub ISO-8601 ('2026-07-24T09:12:31Z') -> unix seconds; 0 when absent."""
    if not value:
        return 0
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return 0
    if dt.tzinfo is None:
        # GitHub always sends Z, but a naive string would otherwise be read as
        # local time and shift the age by the machine's UTC offset.
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _login(actor: dict[str, Any] | None) -> str | None:
    if not actor:
        return None
    return actor.get("login") or actor.get("name")


_MAX_EVIDENCE_CHARS = 2000


class GitHubGraphBuilder:
    """Writes typed, timestamped edges from GitHub payloads into the graph.

    Nodes need an embedding, so the caller supplies an embed function — the
    same one curation uses, keeping one vector space across both paths.
    """

    def __init__(self, db: "TraceDB", embed_fn, repo: str) -> None:
        self.db = db
        self.embed = embed_fn
        self.repo = repo
        self.repo_id = f"repo:{repo}"
        self._seen: set[str] = set()
        self._vectors: dict[str, list[float]] = {}

    # nodes -------------------------------------------------------------
    def _node(self, node_id: str, label: str, node_type: str, ts: int = 0,
              text: str | None = None) -> str:
        """Upsert once per run; embeddings are the expensive part. text is what gets
        embedded when the label alone means nothing, as "PR #412" doesn't."""
        # the second case lets a newer event move the clock on a node already written
        if node_id not in self._seen or ts:
            text = text or label
            if text not in self._vectors:
                self._vectors[text] = self.embed(text)
            self.db.upsert_node(node_id, label, node_type, self._vectors[text], ts=ts)
            self._seen.add(node_id)
        return node_id

    def _evidence(self, node_id: str, text: str, url: str | None) -> None:
        """The record's own words on the node that holds its typed edges."""
        doc_id = f"gh:{node_id}"
        self.db.upsert_document(doc_id, content=text[:_MAX_EVIDENCE_CHARS], path=url or doc_id)
        self.db.add_mention(doc_id, node_id)

    def person(self, login: str) -> str:
        return self._node(f"person:{login}", login, "Person")

    def pull_request(self, number: int, title: str, ts: int) -> str:
        label = f"PR #{number}"
        return self._node(f"pr:{self.repo}#{number}", label, "PR", ts, f"{label}: {title}")

    def issue(self, number: int, title: str = "", ts: int = 0) -> str:
        label = f"Issue #{number}"
        text = f"{label}: {title}" if title else None
        return self._node(f"issue:{self.repo}#{number}", label, "Ticket", ts, text)

    def file(self, path: str) -> str:
        return self._node(f"file:{self.repo}:{path}", path, "File")

    def commit(self, sha: str, ts: int) -> str:
        return self._node(f"commit:{self.repo}:{sha[:7]}", sha[:7], "Commit", ts)

    def repository(self) -> str:
        return self._node(self.repo_id, self.repo.split("/")[-1], "Repo")

    # ingestion ---------------------------------------------------------
    def add_pull_request(self, pr: dict[str, Any], stats: GraphStats) -> None:
        number = pr.get("number")
        if number is None:
            return
        ts = parse_ts(pr.get("merged_at") or pr.get("closed_at") or pr.get("created_at"))
        title = pr.get("title") or ""
        pr_id = self.pull_request(number, title, ts)
        note = ""
        if pr.get("promotes"):
            note = (f"\nMoved {pr['promotes']} into {pr['merged_into']}: work from earlier PRs, "
                    "so its files are not listed.")
        elif pr.get("merged_into"):
            note = f"\nMerged into {pr['merged_into']}."
        self._evidence(pr_id, f"PR #{number}: {title}{note}\n\n{pr.get('body') or ''}", pr.get("html_url"))
        repo_id = self.repository()
        self.db.add_relationship(pr_id, repo_id, relation=config.RELATION_TOUCHES, ts=ts)
        stats.count(config.RELATION_TOUCHES)

        author = _login(pr.get("user"))
        if author:
            self.db.add_relationship(
                self.person(author), pr_id, relation=config.RELATION_AUTHORED, ts=ts
            )
            stats.count(config.RELATION_AUTHORED)

        # Reviews come from /pulls/N/reviews (attached as `reviews`). NOT from
        # requested_reviewers — that field is pending *requests*, which empties
        # out once someone actually reviews, so reading it both misses real
        # reviewers and credits people who never looked.
        reviewers = set()
        for review in pr.get("reviews") or []:
            login = _login(review.get("user"))
            if login and login != author:  # self-approval isn't a review
                reviewers.add(login)
        for login in sorted(reviewers):
            self.db.add_relationship(
                self.person(login), pr_id, relation=config.RELATION_REVIEWED, ts=ts
            )
            stats.count(config.RELATION_REVIEWED)

        # closes/fixes references — the causal link that makes tracing possible
        # GitHub's own links, which include the ones made by hand in the sidebar, plus the body's
        refs = _closes_refs(pr.get("body") or "", self.repo) | set(pr.get("closes") or ())
        for ref in sorted(refs):
            self.db.add_relationship(
                pr_id, self.issue(ref), relation=config.RELATION_RESOLVES, ts=ts
            )
            stats.count(config.RELATION_RESOLVES)

        # a promotion would otherwise be the last change to every file it carries
        for f in () if pr.get("promotes") else pr.get("files") or []:
            path = f.get("filename") if isinstance(f, dict) else f
            if path:
                self.db.add_relationship(
                    pr_id, self.file(path), relation=config.RELATION_TOUCHES, ts=ts
                )
                stats.count(config.RELATION_TOUCHES)

    def add_issue(self, issue: dict[str, Any], stats: GraphStats) -> None:
        if issue.get("number") is None or "pull_request" in issue:
            return  # the issues endpoint also returns PRs
        ts = parse_ts(issue.get("created_at"))
        title = issue.get("title") or ""
        issue_id = self.issue(issue["number"], title, ts)
        self._evidence(
            issue_id, f"Issue #{issue['number']}: {title}\n\n{issue.get('body') or ''}",
            issue.get("html_url"),
        )
        self.db.add_relationship(
            issue_id, self.repository(), relation=config.RELATION_TOUCHES, ts=ts
        )
        stats.count(config.RELATION_TOUCHES)
        reporter = _login(issue.get("user"))
        if reporter:
            self.db.add_relationship(
                self.person(reporter), issue_id,
                relation=config.RELATION_REPORTED, ts=ts,
            )
            stats.count(config.RELATION_REPORTED)

    def add_commit(self, commit: dict[str, Any], stats: GraphStats) -> None:
        sha = commit.get("sha")
        if not sha:
            return
        inner = commit.get("commit") or {}
        ts = parse_ts((inner.get("author") or {}).get("date"))
        commit_id = self.commit(sha, ts)
        self.db.add_relationship(
            commit_id, self.repository(), relation=config.RELATION_PART_OF, ts=ts
        )
        stats.count(config.RELATION_PART_OF)

        author = _login(commit.get("author")) or (inner.get("author") or {}).get("name")
        if author:
            self.db.add_relationship(
                self.person(author), commit_id,
                relation=config.RELATION_AUTHORED, ts=ts,
            )
            stats.count(config.RELATION_AUTHORED)

        for ref in _closes_refs(inner.get("message") or "", self.repo):
            self.db.add_relationship(
                commit_id, self.issue(int(ref)),
                relation=config.RELATION_RESOLVES, ts=ts,
            )
            stats.count(config.RELATION_RESOLVES)

    def build(
        self,
        pulls: Iterable[dict[str, Any]] = (),
        issues: Iterable[dict[str, Any]] = (),
        commits: Iterable[dict[str, Any]] = (),
    ) -> GraphStats:
        stats = GraphStats()
        # issues first: a PR's "Fixes #N" would otherwise create the node without its title
        for issue in issues:
            self.add_issue(issue, stats)
        for pr in pulls:
            self.add_pull_request(pr, stats)
        for commit in commits:
            self.add_commit(commit, stats)
        stats.nodes = len(self._seen)
        logger.info(
            "github graph: %d nodes, %d edges %s",
            stats.nodes, stats.edges, stats.by_relation,
        )
        return stats
