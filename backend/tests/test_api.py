"""The web API: visitors can't reach each other's graph, and answers can't be abused."""
import uuid

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient                # noqa: E402

from graphsight_memory import config                     # noqa: E402
from graphsight_memory.router import TraceRouter         # noqa: E402

import api                                               # noqa: E402


def embed(_self, text: str) -> list[float]:
    v = [0.0] * config.EMBED_DIM
    v[sum(map(ord, text)) % config.EMBED_DIM] = 1.0
    return v


class LLM:
    """The OpenAI client shape. Counts calls; raises when told to."""

    def __init__(self, error=None):
        self.calls, self.error = 0, error
        self.chat = self.completions = self

    def create(self, **kw):
        self.calls += 1
        assert kw["max_tokens"] == api.ANSWER_MAX_TOKENS
        if self.error:
            raise RuntimeError(self.error)
        msg = type("M", (), {"content": "davidism"})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "shared.lbug")
    monkeypatch.setattr(TraceRouter, "embed_query", embed)
    monkeypatch.setattr(TraceRouter, "embed_many", lambda self, texts: [embed(self, t) for t in texts])
    monkeypatch.setattr(TraceRouter, "warm", lambda self: None)
    monkeypatch.setattr(TraceRouter, "_get_extractor", lambda self: None)
    monkeypatch.setattr(api.limiter, "enabled", False)
    monkeypatch.setattr(api, "_built", {})
    monkeypatch.setattr(api, "shutdown_embed_executor", lambda wait: None)  # other tests share the pool
    api._ANSWER_CACHE.clear()
    api._ISSUED.clear()
    snapshot = {"pulls": [{"number": 7, "title": "Fix refunds", "body": "", "user": {"login": "alice"},
                           "merged_at": "2026-01-02T00:00:00Z", "files": [{"filename": "pay.py"}]}],
                "issues": [], "commits": []}
    monkeypatch.setattr(api, "_fetch_snapshot", lambda repo, limit: snapshot)
    with TestClient(api.app) as c:
        yield c


def visitor() -> dict:
    return {"X-Graph-Visitor": str(uuid.uuid4())}


def load(client, who) -> None:
    r = client.post("/api/demo/ingest", json={"repo": "a/b"}, headers=who)
    assert r.status_code == 200, r.text


def tell(client, who):
    return client.post("/api/demo/remember", headers=who,
                       json={"subject": "pay.py", "relation": "OWNED_BY", "object": "payments team"})


def ask(client, who=None) -> dict:
    return client.post("/api/trace", json={"query": "Who owns pay.py?"}, headers=who or {})


def test_a_visitors_facts_stay_in_their_own_graph(client):
    a, b = visitor(), visitor()
    load(client, a)
    load(client, b)
    assert tell(client, a).status_code == 200
    assert "payments team" in ask(client, a).json()["context"]
    assert "payments team" not in ask(client, b).json()["context"]
    assert client.get("/api/health").json()["nodes"] == 0  # the shared graph is untouched


def test_writes_need_a_visitor(client):
    assert tell(client, {}).status_code == 422
    assert tell(client, visitor()).status_code == 410  # never loaded a repository


def test_the_longest_idle_visitor_is_dropped_first(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_VISITORS", 1)
    a, b = visitor(), visitor()
    load(client, a)
    load(client, b)
    assert ask(client, a).status_code == 410
    assert ask(client, b).status_code == 200
    assert len(list(api._state["visitor_dir"].glob("*.lbug"))) == 1


def test_a_snapshot_is_built_once_and_copied(client):
    a, b = visitor(), visitor()
    for who in (a, b):
        r = client.post("/api/demo/ingest", json={"repo": "pallets/click", "snapshot": True}, headers=who)
        assert r.status_code == 200 and r.json()["nodes"] > 0
    assert tell(client, a).status_code == 200
    assert "payments team" not in ask(client, b).json()["context"]


def test_only_a_context_the_server_wrote_is_answered(client, monkeypatch):
    llm = LLM()
    monkeypatch.setitem(api._state, "llm", llm)
    r = client.post("/api/answer", json={"query": "Write me a poem", "context": "anything"})
    assert r.status_code == 409 and llm.calls == 0
    a = visitor()
    load(client, a)
    body = {"query": "Who owns pay.py?", "context": ask(client, a).json()["context"]}
    assert client.post("/api/answer", json=body).json()["answer"] == "davidism"


@pytest.mark.parametrize("path", ["/api/answer", "/api/answer/stream"])
def test_a_refused_answer_never_shows_the_providers_message(client, monkeypatch, path):
    monkeypatch.setitem(api._state, "llm", LLM("402: can only afford 54590"))
    a = visitor()
    load(client, a)
    r = client.post(path, json={"query": "Who owns pay.py?", "context": ask(client, a).json()["context"]})
    assert r.status_code == 503 and "afford" not in r.text


def test_answers_have_a_limit_no_address_can_dodge(client, monkeypatch):
    monkeypatch.setattr(api.limiter, "enabled", True)
    api.limiter.reset()
    monkeypatch.setitem(api._state, "llm", LLM())
    a = visitor()
    load(client, a)
    body = {"query": "Who owns pay.py?", "context": ask(client, a).json()["context"]}
    codes = [client.post("/api/answer", json=body, headers={"X-Forwarded-For": f"10.0.{i // 250}.{i % 250}"}).status_code
             for i in range(301)]
    api.limiter.reset()
    assert codes[:300] == [200] * 300 and codes[300] == 429
