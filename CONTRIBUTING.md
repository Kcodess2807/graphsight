# Contributing

Bug reports, fixes and adapters are all welcome. For anything large, open an issue first so we can
agree on the shape before you spend time on it.

## Set up and test

You need Python 3.12 or newer for the engine. The viewer and tracer support 3.10. No API keys and no
model downloads: the tests replace the embedder.

```bash
git clone https://github.com/Kcodess2807/graphsight && cd graphsight
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -e ./graphsight -e ./graphsight-langgraph -e ./graphsight-memory
pip install pytest langgraph tqdm fastapi slowapi httpx openai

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

## Good places to start

- **An adapter for another framework.** LangGraph is the only one today. An adapter emits the
  `AgentTrace` in [schema.py](graphsight-langgraph/graphsight_langgraph/schema.py), and the viewer
  needs no change.
- **A repo it gets wrong.** Monorepos, non-English repos, unusual PR habits. Send the repo, the
  question, and what it should have said.
- **The used/unused check.** It is word overlap with a 0.2 threshold, so paraphrases fool it.

## Pull requests

- Add a test that fails without your change.
- Keep comments short, and say why rather than what.
- Changing retrieval? `python eval/run_retrieval.py pallets_click pytest_dev_pytest` in `backend/` is
  free and needs no API key. For the full check, rerun the [evaluation](backend/eval/README.md) and report the result, ties and
  losses included.
