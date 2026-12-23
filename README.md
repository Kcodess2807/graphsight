<p align="center">
  <a href="https://graphsight.vercel.app"><img src="docs/media/banner.jpg" alt="Graphsight: project memory for coding agents. Behind it, Home Assistant's pull requests, issues and files drawn as one graph." width="100%"></a>
</p>

# Graphsight

**Project memory for coding agents.** Your agent can read the code. Graphsight tells it who changed
it, in which PR, to fix which issue, and what your team said about it.

[![CI](https://github.com/Kcodess2807/graphsight/actions/workflows/ci.yml/badge.svg)](https://github.com/Kcodess2807/graphsight/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/graphsight-memory.svg?label=graphsight-memory)](https://pypi.org/project/graphsight-memory/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://pypi.org/project/graphsight-memory/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

- **Read from GitHub's records, not guessed.** Authors, reviews, touched files and "Fixes #12"
  become typed links in a graph. No LLM builds it.
- **A source on every fact.** What your team told the agent stays marked as remembered, with where
  it came from. It can't overwrite what GitHub says.
- **Takes more than GitHub.** Add Jira tickets, Slack threads or anything else as JSON, and they join
  the same graph.
- **Local.** One file on your disk. No account, no API key, no telemetry.

![Asked who authored the PR that touches the file the payments team owns, the answer names PR #14299 and its author, and lists each fact with where it came from](docs/media/memory-answer.png)

*A recorded answer over pydantic's history. Who owns the file was told to the agent, and made up for
the demo. The rest was read from GitHub.*

[See it in the browser](https://graphsight.vercel.app/demo) ·
[Use it in your agent](#use-it-in-claude-code-cursor-or-any-mcp-client) ·
[Add Jira or Slack](#bring-in-jira-slack-linear-or-anything-else) ·
[From Python](#use-it-from-python) ·
[See what your agent retrieved](#see-what-your-agent-retrieved-and-what-it-used) ·
[Does it work?](#does-it-work)

## Use it in Claude Code, Cursor or any MCP client

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). In Claude Code, install the plugin:

```bash
claude plugin marketplace add Kcodess2807/graphsight
claude plugin install graphsight@graphsight
```

For everything else, install the server once:

```bash
uv tool install --python 3.12 graphsight-memory
```

Then add it to the MCP config in Cursor or your client:

```json
{ "mcpServers": { "graphsight": { "command": "graphsight-mcp", "args": ["owner/name"] } } }
```

Then ask your agent something like *"who changed `src/checkout.py` lately, and who reviewed it?"*
Or *"what changed recently?"*

Without `owner/name`, it uses the GitHub `origin` of the folder it starts in. The first run
downloads a 90 MB embedding model and reads the newest 20 PRs and issues, so the first answer comes
within a minute or so. The rest load in the background, which can take a few minutes on a busy repo,
and answers say so until it's done.

**Log in to GitHub if you can.** If you use the [GitHub CLI](https://cli.github.com) (`gh auth login`),
that login is picked up on its own, or set `GITHUB_TOKEN`. It reads your last 200 PRs and issues,
private repos included, and `--limit` changes that. Without a login, GitHub's limits allow about 20.

| Tool | What the agent gets |
|---|---|
| `recall` | The facts and evidence for a question, each with its source |
| `remember` | Stores a fact GitHub doesn't hold, such as who owns a service |
| `retract` | Ends a fact that is no longer true, and keeps it as history |
| `add_records` | Brings in tickets, messages or docs from another system |

Memory lives in `~/.graphsight/`, one file per repo. One process can open a file at a time. To share
it between clients, start one server and point each client at it:

```bash
graphsight-mcp owner/name --port 4631
claude mcp add --transport http graphsight http://127.0.0.1:4631/mcp
```

The port accepts connections from your own machine only, and has no login.
If you installed the plugin, turn it off first with `claude plugin disable graphsight@graphsight`, or
both will try to open the same file.

## Bring in Jira, Slack, Linear or anything else

**Ask your agent.** If it already has a Jira or Slack tool, say *"add my open Jira tickets to
graphsight"*. It reads them with that tool and hands them over. There is nothing to configure.

**Or send JSON from any script**, webhook or cron job, with the server running on a port:

```bash
curl http://127.0.0.1:4631/ingest -H "Content-Type: application/json" -d '{
  "source": "jira",
  "records": [{
    "id": "SHOP-77", "type": "Ticket", "title": "Refunds fail", "text": "Broke after PR #412",
    "url": "https://example.atlassian.net/browse/SHOP-77", "date": "2026-11-05",
    "links": [{"relation": "ASSIGNED_TO", "to": "erin"}]
  }]
}'
```

**Or from Python:** `mem.ingest(records, source="jira")`.

Only `id` is required. A mention of `PR #412` or `Issue #9` in the text becomes a link, so *"who wrote
the change that broke SHOP-77?"* reaches the author:

```
- SHOP-77 MENTIONS PR #412 (source: jira)
- SHOP-77 ASSIGNED_TO erin (source: jira)
- alice AUTHORED PR #412
```

Sending a record again updates it. The PR has to be one Graphsight has read, so raise `--limit` for
older ones.

## Use it from Python

```bash
pip install graphsight-memory
```

```python
from graphsight_memory import Memory

mem = Memory("team.lbug")
mem.sync_github("org/repo")
mem.remember("src/checkout.py", "OWNED_BY", "payments team", source="standup")

print(mem.recall("Who wrote the last change to the file payments owns?"))
```

Needs Python 3.12 or newer. [Full API](graphsight-memory/README.md).

## See what your agent retrieved, and what it used

Your agent retrieved twelve documents and answered from three. This shows you which three.
It works with any LangGraph agent, and doesn't need the memory engine.

![Graphsight's viewer: the agent's answer cites PR #4102, while PR #4977 is marked as having no trace in the answer](docs/media/trace-viewer.png)

*The [bundled example](graphsight-langgraph/example/failure_demo.py). The agent
blamed `PR #4102`, its top match at **0.91**, merged 8 months ago. The real cause, `PR #4977`, was
retrieved too, at **0.34**, and never used.*

```bash
pip install graphsight graphsight-langgraph
```

```python
from graphsight_langgraph import LangGraphTracer, capture

tracer = LangGraphTracer()
result = graph.invoke(inputs, config={"callbacks": [tracer]})
capture(tracer, query="why is checkout failing?", answer=result["answer"])
```

```bash
graphsight .graphsight/        # every run you captured, in your browser
```

"Used" means the item's words overlap the answer. No LLM judges it, so a paraphrase can be missed.
[Your first trace](docs/FIRST_TRACE.md) is a 10-minute walkthrough.
[Without LangGraph](graphsight-langgraph/README.md#without-langgraph), you can build the trace yourself.

## Does it work?

Tested on frozen snapshots of real repos, with tasks written before the runs and graded by exact
match. [Method and every result](backend/eval/README.md).

| Question type | Graphsight | Compared with |
|---|---|---|
| A fact your team stated, joined to a GitHub fact (pydantic, 28 tasks) | **27** | 10 replaying past statements |
| Lookups in GitHub history (click and pytest, 175 tasks) | **153** | 157 keyword search (BM25), 88 vector search |
| Finding the right records in a big repo (ruff and home-assistant, 243 questions) | **243** | 208 keyword search (BM25) |

It also keeps prompts small. On pytest, 94 questions averaged **10,637** tokens each with Graphsight,
against 82,713 for pasting in the whole history. Pasting got 91 right and Graphsight got 85.

The last row checks retrieval only: the answer was in the text Graphsight returned. No model has
answered those questions yet, and both sides searched the same snapshot, which was missing some PRs. [How that was tested](backend/eval/README.md#large-repos-does-retrieval-still-find-the-answer).

**Against an agent using `gh` and git**, on one busy private repo and one small model (Claude Haiku 5.5),
Graphsight read 58% fewer tokens with similar accuracy:

| 56 questions about GitHub history | Graphsight | `gh` and git |
|---|---|---|
| Correct | 51 | **53** |
| Tokens read per question, average | **7,553** | 17,869 |

It is one repo, so don't expect the same saving on yours. [How it was tested, and its flaws](backend/eval/README.md#against-an-agent-using-gh-and-git).

Where it doesn't help yet:

- **Simple lookups cost about the same as `gh`.** The saving is in questions about a file's history.
  An earlier, unfinished test on home-assistant had Graphsight using more tokens.
- **It only knows the PRs it has read**, the newest 200 by default. Older ones are missed.
- **On plain lookups it ties keyword search.** The gain is in questions that join two facts.
- **On a small repo you don't need it.** Putting the whole snapshot in the prompt did as well or
  better, 170 of 175.
- **Big repos are slow to load.** 200 PRs from a repo with about 5,000 changed files took 2 minutes
  19 seconds on a laptop.
- **It doesn't read source code.** It covers history and team facts, and works beside tools that
  index code.

## Contributing

Bug reports, fixes and adapters are welcome. Please wait for an issue to be marked `accepted` before
you start, and keep to 3 open pull requests. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest, and
these are [good first issues](https://github.com/Kcodess2807/graphsight/labels/good%20first%20issue).

## What's in this repo

| Folder | What | Status |
|---|---|---|
| [`graphsight-memory`](graphsight-memory/README.md) | The memory engine and MCP server | Alpha, on PyPI |
| [`graphsight`](graphsight/README.md) | The trace viewer, no dependencies | On PyPI |
| [`graphsight-langgraph`](graphsight-langgraph/README.md) | The tracer for LangGraph | On PyPI |
| `backend`, `frontend` | The web API, the Studio and the website | Runs from a clone, on Python 3.12 |

[How it works](docs/ARCHITECTURE.md) covers the design, the ranking, the web API and running the
Studio locally.

## Contributing

Issues and PRs are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the setup, the tests and good
places to start, and there is a [code of conduct](CODE_OF_CONDUCT.md). Report security problems through [SECURITY.md](SECURITY.md).

MIT, see [LICENSE](LICENSE).
