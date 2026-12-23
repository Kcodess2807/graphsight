# Contributing

Bug reports, fixes and adapters are all welcome, and so are first-time contributors.

## Before you start

1. **Find or open an issue.** Check that nobody has reported it already.
2. **Wait for the `accepted` label.** It means we agree the change is wanted. A pull request without
   an accepted issue may be closed, however good the code is. Typos and broken links don't need one.
3. **Say you're taking it** in a comment and wait to be assigned, so two people don't do the same
   work. Take one issue at a time until your first pull request is merged. If you go quiet for about
   a week we'll check in, and may then pass the issue on.
4. **Keep to 3 open pull requests**, drafts included. GitHub blocks a fourth until one of yours is
   merged or closed. This keeps reviews quick for everyone.
5. **One change per pull request**, linked to its issue with `Fixes #12`.

Using an AI assistant is fine. Read, run and understand the result before you send it, because you'll
be asked about it. Bulk or untested pull requests are closed.

[Issues ready to pick up](https://github.com/Kcodess2807/graphsight/issues?q=is%3Aopen+label%3Aaccepted+no%3Aassignee)
· [Good first issues](https://github.com/Kcodess2807/graphsight/labels/good%20first%20issue)
· [Asking a question](SUPPORT.md)

## Set up and test

You need Python 3.12 or newer for the engine. The viewer and tracer support 3.10. No API keys and no
model downloads: the tests replace the embedder.

```bash
git clone https://github.com/Kcodess2807/graphsight && cd graphsight
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -e ./graphsight -e ./graphsight-langgraph -e ./graphsight-memory
pip install pytest langgraph tqdm fastapi slowapi httpx openai ruff==0.17.8

ruff check .          # likely mistakes only; add --fix to let it repair the simple ones

pytest -q graphsight/tests graphsight-langgraph/tests
pytest -q graphsight-memory/tests
cd backend && pytest -q tests/test_recency.py tests/test_router_scoring.py tests/test_github_graph.py \
  tests/test_eval_grading.py tests/test_db_integration.py tests/test_memory.py tests/test_ingest_github_wiring.py \
  tests/test_api.py
```

For the website and Studio: `cd frontend && npm ci && npm run dev`. `npm run build` also typechecks.
The Studio needs the backend running too, on Python 3.12:
[Running the engine locally](docs/ARCHITECTURE.md#running-the-engine-locally).

CI runs the same commands on every pull request.

## My check failed, what now?

On your first pull request, the checks start once a maintainer approves them. If one turns red:

1. Click **Details** next to it, and read the first error in the log.
2. Run that command on your machine:

   | Check | Run it yourself |
   |---|---|
   | `lint` | `ruff check .` |
   | `python-tests` | `pytest -q graphsight/tests graphsight-langgraph/tests` |
   | `engine-tests` | the `graphsight-memory` and `backend` commands above |
   | `frontend-build` | `cd frontend && npm ci && npm run build` |

3. Fix it and push to the same branch. The checks run again, and you don't need a new pull request.

`Vercel` is only a website preview. It may ask for permission on a fork, and you can ignore it.
Stuck? Paste the error in a comment on your pull request and we'll help.

## Good places to start

- **An adapter for another framework.** LangGraph is the only one today. An adapter emits the
  `AgentTrace` in [schema.py](graphsight-langgraph/graphsight_langgraph/schema.py), and the viewer
  needs no change.
- **A repo it gets wrong.** Monorepos, non-English repos, unusual PR habits. Send the repo, the
  question, and what it should have said.
- **The used/unused check.** It is word overlap with a 0.2 threshold, so paraphrases fool it.

## Show what you mean

This applies to issues, feature ideas and pull requests. Skip it for typos and one-line fixes.

**Changing how something works? Add a small diagram.** GitHub draws
[Mermaid](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams)
for you. Paste this and change it:

````markdown
```mermaid
flowchart LR
  A[Server starts] --> B{--refresh given?}
  B -- yes --> D[Read GitHub]
  B -- no --> C{Last read over 24h ago?}
  C -- yes --> D
  C -- no --> E[Use saved data]
```
````

It looks like this:

```mermaid
flowchart LR
  A[Server starts] --> B{--refresh given?}
  B -- yes --> D[Read GitHub]
  B -- no --> C{Last read over 24h ago?}
  C -- yes --> D
  C -- no --> E[Use saved data]
```

**Making something faster, smaller or more accurate? Show before and after.** Measure both the same
way, and say how. In an issue, give the "before" number and what you're aiming for.

```markdown
| | Before | After |
|---|---|---|
| Time to load 200 PRs | | |

Measured with: the command, the repo and your machine
```

**Changing how something looks?** Add a screenshot of before and after.

## Pull requests

- Fork the repo and work on a new branch, not on your fork's `main`. Otherwise your next pull request
  will include this one's changes too.
- Name the branch `username/feature-issue`: your GitHub username, a few words on the change, and the
  issue number. For example, `octocat/zoom-reduced-motion-61`:
  `git switch -c octocat/zoom-reduced-motion-61`
- All checks have to pass before a merge.
- Add a test that fails without your change.
- Keep comments short, and say why rather than what.
- Changing retrieval? `python eval/run_retrieval.py pallets_click pytest_dev_pytest` in `backend/` is
  free and needs no API key. For the full check, rerun the [evaluation](backend/eval/README.md) and report the result, ties and
  losses included.
