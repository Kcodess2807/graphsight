"""Memory end to end on a tiny snapshot: load, remember, recall, replace, retract.
Offline: a hashed stand-in replaces the embedding model."""

import hashlib

import pytest

from graphsight_memory import RELATIONS, Memory

SNAPSHOT = {
    "pulls": [
        {"number": 7, "title": "Speed up the checkout path", "body": "Fixes #3",
         "merged_at": "2026-11-01T10:00:00Z", "user": {"login": "alice"},
         "files": [{"filename": "src/checkout.py"}], "reviews": [{"user": {"login": "bob"}}]},
        {"number": 8, "title": "Docs for refunds", "body": "",
         "merged_at": "2026-11-02T10:00:00Z", "user": {"login": "carol"},
         "files": [{"filename": "docs/refunds.md"}], "reviews": []},
    ],
    "issues": [{"number": 3, "title": "Checkout is slow", "body": "",
                "created_at": "2026-10-30T10:00:00Z", "user": {"login": "dave"}}],
    "commits": [],
}


def embed(text: str) -> list[float]:
    """Deterministic 384-dim unit vector from a hash: no model download."""
    raw = hashlib.sha256(text.encode()).digest() * 12
    v = [b - 127.5 for b in raw[:384]]
    norm = sum(x * x for x in v) ** 0.5
    return [x / norm for x in v]


@pytest.fixture
def mem(tmp_path):
    m = Memory(tmp_path / "t.lbug", embed=embed)
    m.load("acme/shop", SNAPSHOT)
    yield m
    m.close()


def remembered(recall) -> list[str]:
    return [f.text for f in recall.facts if f.remembered]


def test_github_facts_are_typed_and_directed(mem):
    facts = [f.text for f in mem.recall("who authored PR #7?").facts]
    assert "alice AUTHORED PR #7" in facts
    assert "PR #7 RESOLVES Issue #3" in facts


def test_a_told_fact_joins_to_github(mem):
    """The join the graph is for: team -> file -> PR -> author, three hops."""
    mem.remember("src/checkout.py", "owned by", "payments team", source="standup")
    r = mem.recall("Who authored the PR that touches the file the payments team owns?")
    texts = [f.text for f in r.facts]
    assert "src/checkout.py OWNED_BY payments team" in texts
    assert "alice AUTHORED PR #7" in texts
    assert [f.source for f in r.facts if f.remembered] == ["standup"]
    assert "alice" in str(r)


def test_replace_then_retract(mem):
    mem.remember("src/checkout.py", "OWNED_BY", "payments team", source="a")
    mem.remember("src/checkout.py", "OWNED_BY", "billing team", source="b", replace=True)
    assert remembered(mem.recall("which team owns src/checkout.py?")) == ["src/checkout.py OWNED_BY billing team"]
    assert mem.retract("src/checkout.py", "OWNED_BY") == 1
    assert remembered(mem.recall("which team owns src/checkout.py?")) == []


def test_forget_never_touches_github(mem):
    assert mem.forget("PR #7", "TOUCHES", "src/checkout.py") == 0
    assert "PR #7 TOUCHES src/checkout.py" in [f.text for f in mem.recall("what did PR #7 touch?").facts]


def test_unknown_relations_are_refused_unless_allowed(tmp_path):
    with Memory(tmp_path / "a.lbug", embed=embed) as m:
        with pytest.raises(ValueError, match="unknown relation LIKES"):
            m.remember("x", "likes", "y", source="s")
    with Memory(tmp_path / "b.lbug", embed=embed, relations=None) as m:
        assert m.remember("x", "likes", "y", source="s")["relation"] == "LIKES"


def test_every_relation_example_reads_subject_relation_object():
    for name, example in RELATIONS.items():
        assert f" {name} " in example, name


def test_learn_without_an_llm_says_what_to_do(mem, monkeypatch):
    from graphsight_memory import config
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    with pytest.raises(RuntimeError, match="learn\\(\\) needs an LLM"):
        mem.learn("alice owns checkout", source="s")


def test_learn_keeps_only_known_relations(mem):
    class LLM:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    assert "relation must be one of" in kw["messages"][0]["content"]
                    reply = ('{"facts": [{"subject": "src/checkout.py", "relation": "OWNED_BY", "object": "payments team"},'
                             ' {"subject": "alice", "relation": "LIKES", "object": "tea"}]}')
                    msg = type("M", (), {"content": reply})()
                    return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()
    stored = mem.learn("payments owns checkout; alice likes tea", source="chat", llm=LLM, model="m")
    assert [s["relation"] for s in stored] == ["OWNED_BY"]


def test_only_the_record_asked_about_brings_its_text(tmp_path):
    body = "<!-- DO NOT DELETE ANY TEXT -->\nWhy it changed. " + "detail " * 400
    pulls = [{**p, "body": body, "files": [{"filename": "src/checkout.py"}]} for p in SNAPSHOT["pulls"]]
    with Memory(tmp_path / "long.lbug", embed=embed) as m:
        m.load("acme/shop", {**SNAPSHOT, "pulls": pulls})
        text = str(m.recall("what is PR #7 about?"))
    asked, linked = (text.split(f"[PR #{n}]")[1].split("\n\n")[0] for n in (7, 8))
    assert "DO NOT DELETE" not in text
    assert "Why it changed." in asked and len(asked) > 1000
    assert "Docs for refunds" in linked and len(linked) < 250


def test_a_promotion_is_not_the_last_change_to_a_file(mem):
    promo = {"number": 9, "title": "Promote dev", "merged_at": "2026-11-03T10:00:00Z", "user": {"login": "erin"},
             "files": [{"filename": "src/checkout.py"}]}
    touched = lambda: [f.text for f in mem.recall("who changed src/checkout.py?").facts if "TOUCHES src/" in f.text]  # noqa: E731
    mem.load("acme/shop", {"pulls": [promo]})  # as an older version stored it
    assert "PR #9 TOUCHES src/checkout.py" in touched()
    mem.load("acme/shop", {"pulls": [{**promo, "promotes": "dev", "merged_into": "prod"}]})
    assert touched() == ["PR #7 TOUCHES src/checkout.py"]
    assert "Moved dev into prod" in mem.recall("PR #9").text


def test_a_reload_writes_without_the_index_and_always_puts_it_back(mem, monkeypatch):
    def search():
        return mem.db.vector_search(embed("PR #7: Speed up the checkout path"), k=1)

    def failing_write(*_):
        with pytest.raises(Exception, match="index"):
            search()
        raise RuntimeError("disk full")

    before = search()
    monkeypatch.setattr(mem.db, "write_batch", failing_write)
    with pytest.raises(RuntimeError, match="disk full"):
        mem.load("acme/shop", SNAPSHOT)
    assert before and search() == before


def test_a_reload_embeds_only_what_is_new(tmp_path):
    texts = []
    with Memory(tmp_path / "count.lbug", embed=lambda t: texts.append(t) or embed(t)) as m:
        m.load("acme/shop", SNAPSHOT)
        assert texts
        texts.clear()
        m.load("acme/shop", SNAPSHOT)
        assert texts == []

        # only the new PR is embedded, and a stored PR still moves to a newer date
        new = {"number": 9, "title": "Retry refunds", "body": "", "merged_at": "2026-11-05T10:00:00Z",
               "user": {"login": "alice"}, "files": [{"filename": "src/checkout.py"}], "reviews": []}
        later = {**SNAPSHOT["pulls"][0], "merged_at": "2026-11-04T10:00:00Z"}
        m.load("acme/shop", {**SNAPSHOT, "pulls": [new, later, SNAPSHOT["pulls"][1]]})
        assert texts == ["PR #9: Retry refunds"]
        assert m.db.vector_search(embed("PR #9: Retry refunds"), k=1)[0]["label"] == "PR #9"
        assert "alice AUTHORED PR #9" in [f.text for f in m.recall("who authored PR #9?").facts]
        assert "PR #7: 2026-11-04" in str(m.recall("when was PR #7 merged?"))
