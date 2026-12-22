"""Records from other systems, busy nodes, and questions that name nothing."""

import pytest
from test_memory_api import embed, mem  # noqa: F401  (mem is a fixture)

from graphsight_memory import Memory
from graphsight_memory import github as gh

TICKET = {"id": "SHOP-77", "type": "Ticket", "title": "Refunds fail", "text": "Broke after PR #7",
          "url": "https://jira/SHOP-77", "date": "2026-11-05",
          "links": [{"relation": "assigned to", "to": "erin"}, {"relation": "REPORTED", "from": "bob"}]}


def texts(recall):
    return [f.text for f in recall.facts]


def test_a_ticket_joins_the_github_history(mem):  # noqa: F811
    assert mem.ingest([TICKET], source="jira") == {"records": 1, "links": 3}
    r = mem.recall("who wrote the change that broke SHOP-77?")
    assert {"SHOP-77 MENTIONS PR #7", "SHOP-77 ASSIGNED_TO erin", "bob REPORTED SHOP-77",
            "alice AUTHORED PR #7"} <= set(texts(r))
    fact = next(f for f in r.facts if "ASSIGNED_TO" in f.text)
    assert (fact.remembered, fact.source) == (False, "jira")
    assert "Broke after PR #7" in r.text


def test_sending_a_record_again_replaces_its_links(mem):  # noqa: F811
    mem.ingest([TICKET], source="jira")
    mem.ingest([{**TICKET, "links": [{"relation": "ASSIGNED_TO", "to": "frank"}]}], source="jira")
    facts = texts(mem.recall("who has SHOP-77?"))
    assert "SHOP-77 ASSIGNED_TO frank" in facts and "SHOP-77 ASSIGNED_TO erin" not in facts
    assert "PR #7 RESOLVES Issue #3" in texts(mem.recall("PR #7"))  # GitHub's facts are untouched


@pytest.mark.parametrize("bad", [{}, {"id": ""}, "x", {"id": "a", "links": [{"relation": "X"}]},
                                 {"id": "a", "links": [{"to": "b"}]}])
def test_one_bad_record_writes_nothing(mem, bad):  # noqa: F811
    with pytest.raises(ValueError, match="record 1"):
        mem.ingest([TICKET, bad], source="jira")
    assert not mem.db.find_nodes_by_label("SHOP-77")


def test_ingest_works_without_github(tmp_path):
    with Memory(tmp_path / "x.lbug", embed=embed) as m:
        m.ingest([TICKET], source="jira")
        assert "SHOP-77 ASSIGNED_TO erin" in texts(m.recall("SHOP-77"))


@pytest.fixture
def busy(tmp_path):
    """One person, one file, 30 PRs."""
    pulls = [{"number": n, "title": f"Change {n}", "body": "", "merged_at": f"2026-10-{n:02d}T00:00:00Z",
              "user": {"login": "alice"}, "files": [{"filename": "src/core.py"}], "reviews": []}
             for n in range(1, 31)]
    with Memory(tmp_path / "b.lbug", embed=embed) as m:
        m.load("acme/shop", {"pulls": pulls})
        yield m


@pytest.mark.parametrize("q", ["who last changed src/core.py?", "who last changed core.py?",
                               "what did alice merge last?", "what changed recently?"])
def test_the_newest_change_is_found_and_dated(busy, q):
    r = busy.recall(q)
    assert "alice AUTHORED PR #30" in texts(r)
    assert "DATES, NEWEST FIRST:\n- PR #30: 2026-10-30" in r.text


def test_batched_details(monkeypatch):
    def post(url, json, **_kw):
        assert "p1: pullRequest(number: 1)" in json["query"]
        link = lambda n, repo: {"number": n, "repository": {"nameWithOwner": repo}}  # noqa: E731
        got = {"files": {"totalCount": 1, "nodes": [{"path": "a.py"}]},
               "reviews": {"nodes": [{"author": {"login": "bob"}}, {"author": None}]},
               "closingIssuesReferences": {"nodes": [link(5, "Acme/api"), link(6, "other/repo")]}}
        data = {"repository": {"p1": got, "p2": None}}
        return type("R", (), {"status_code": 200, "json": lambda self: {"data": data}})()
    monkeypatch.setattr("requests.post", post)
    monkeypatch.setattr(gh, "_get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("403")))
    prs = [{"number": 1}, {"number": 2}]
    assert gh.attach_pr_details("acme/api", prs, "t", files=True, reviews=True) == 1
    assert prs[0]["files"] == [{"filename": "a.py"}] and prs[0]["closes"] == [5]
    assert gh.prune(prs[:1], [], [])["pulls"][0]["closes"] == [5]
