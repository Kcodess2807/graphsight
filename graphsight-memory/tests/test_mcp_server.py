"""The stdio MCP server: repo detection, first sync, and what the agent is told when it fails."""

import asyncio
import os
import threading

import pytest
from test_memory_api import SNAPSHOT, embed

from graphsight_memory import Memory
from graphsight_memory.mcp_server import FIRST, Server, build, parse_repo


@pytest.mark.parametrize("text, repo", [
    ("pallets/click", "pallets/click"),
    ("https://github.com/pallets/click.git\n", "pallets/click"),
    ("git@github.com:socketio/socket.io.git", "socketio/socket.io"),
    ("https://github.com/pallets/click/", "pallets/click"),
    ("click", None),
    ("https://gitlab.com/a/b", None),
])
def test_parse_repo(text, repo):
    assert parse_repo(text) == repo


class Fake(Memory):
    fail = False
    missing = 0
    syncs = 0

    def __init__(self, path):
        super().__init__(path, embed=embed)

    def sync_github(self, repo, **_kw):
        type(self).syncs += 1
        if self.fail:
            raise RuntimeError("GitHub API 403")
        return {**self.load(repo, SNAPSHOT), "incomplete": self.missing}


@pytest.fixture(autouse=True)
def login(monkeypatch):
    monkeypatch.setattr("graphsight_memory.mcp_server.github_token", lambda: "t")


def run(tmp_path, fake):
    s = Server("acme/shop", tmp_path / "s.lbug", open_memory=fake)
    s._load()
    return s


def test_tools_answer_and_a_fresh_store_is_not_resynced(tmp_path):
    fake = type("F", (Fake,), {})
    s = run(tmp_path, fake)
    s.remember("src/checkout.py", "OWNED_BY", "payments team", source="standup")
    s.mem.close()

    s = run(tmp_path, fake)
    out = s.recall("who owns src/checkout.py?")
    assert "payments team (remembered, source: standup)" in out
    assert fake.syncs == 2  # the newest few, then all of them, and none on the second start
    s.mem.close()


def test_failed_first_sync_is_reported_and_retried(tmp_path):
    fake = type("F", (Fake,), {"fail": True})
    s = run(tmp_path, fake)
    with pytest.raises(RuntimeError, match="403"):
        s.recall("anything")
    assert not (tmp_path / "s.lbug.synced").exists()


def test_partial_sync_is_flagged_and_retried(tmp_path):
    fake = type("F", (Fake,), {"missing": 2})
    s = run(tmp_path, fake)
    assert "missing for 2 PRs" in s.recall("who authored PR #7?")
    s.mem.close()
    fake.fail = True  # a refused refresh still serves the data it has
    s = run(tmp_path, fake)
    assert "alice AUTHORED PR #7" in s.recall("who authored PR #7?")
    assert fake.syncs == 3
    s.mem.close()


class Gated(Fake):
    """The full sync waits until the test has asked its question."""

    def sync_github(self, repo, *, prs, **kw):
        if prs > FIRST:
            assert self.gate.wait(20)
            if self.fail_full:
                raise RuntimeError("GitHub API 502")
        return super().sync_github(repo, **kw)


@pytest.mark.parametrize("fail_full", [False, True])
def test_the_newest_prs_answer_while_the_rest_load(tmp_path, fail_full):
    fake = type("F", (Gated,), {"gate": threading.Event(), "fail_full": fail_full})
    s = Server("acme/shop", tmp_path / "s.lbug", open_memory=fake)
    loader = threading.Thread(target=s._load)
    loader.start()
    early = s.recall("who authored PR #7?")
    assert "alice AUTHORED PR #7" in early and "still loading" in early
    fake.gate.set()
    loader.join(20)
    late = s.recall("who authored PR #7?")
    assert ("502" in late) == fail_full and "still loading" not in late
    assert (tmp_path / "s.lbug.synced").exists() != fail_full  # a failed one is retried next start
    s.mem.close()


def test_a_stale_store_answers_before_it_refreshes(tmp_path):
    fake = type("F", (Gated,), {"gate": threading.Event(), "fail_full": False})
    fake.gate.set()
    run(tmp_path, fake).mem.close()
    os.utime(tmp_path / "s.lbug.synced", (0, 0))
    fake.gate.clear()
    s = Server("acme/shop", tmp_path / "s.lbug", open_memory=fake)
    loader = threading.Thread(target=s._load)
    loader.start()
    assert "alice AUTHORED PR #7" in s.recall("who authored PR #7?")
    fake.gate.set()
    loader.join(20)
    s.mem.close()


def test_http_ingest_takes_json_from_this_machine_only(tmp_path):
    from starlette.testclient import TestClient
    s = run(tmp_path, type("F", (Fake,), {}))
    http = TestClient(build(s, port=4631).streamable_http_app(), base_url="http://127.0.0.1:4631")
    body = {"source": "jira", "records": [{"id": "SHOP-77", "text": "Broke after PR #7"}]}
    assert http.post("/ingest", json=body).json() == {"records": 1, "links": 1}
    assert "SHOP-77 MENTIONS PR #7 (source: jira)" in s.recall("what is SHOP-77 about?")
    assert http.post("/ingest", json={"source": "jira", "records": [{}]}).status_code == 400
    assert http.post("/ingest", content="{}", headers={"content-type": "text/plain"}).status_code == 415
    assert http.post("/ingest", json=body, headers={"host": "evil.example"}).status_code == 403
    s.mem.close()


def test_tool_list(tmp_path):
    tools = {t.name: t for t in asyncio.run(build(Server("a/b", tmp_path / "x")).list_tools())}
    assert set(tools) == {"recall", "remember", "retract", "add_records"}
    assert "OWNED_BY" in tools["remember"].description
