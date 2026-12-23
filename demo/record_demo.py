"""Record the /demo page: real answers over the frozen repos, saved as they come back.
Needs the API running with OPENROUTER_API_KEY set. Calls the model 12 times.

    python demo/record_demo.py [http://127.0.0.1:8000]
"""

import json
import sys
import time
import uuid
from datetime import date
from pathlib import Path

import requests

API = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "data" / "recordedDemo.json"
TEAM = "payments team"
QUESTIONS = {
    "pallets/click": ["Who reviewed PR #3905?", "Explain the changes to CliRunner"],
    "pydantic/pydantic": ["Who reviewed PR #14261?", "Explain the changes to ByteSize"],
    "pytest-dev/pytest": ["Who reviewed PR #15285?", "Explain the pytest.approx fix"],
}


def main() -> None:
    http = requests.Session()
    http.headers["X-Graph-Visitor"] = str(uuid.uuid4())

    def post(path: str, body: dict) -> dict:
        r = http.post(API + path, json=body, timeout=120)
        if r.status_code == 429:  # the API allows 10 answers a minute
            time.sleep(61)
            r = http.post(API + path, json=body, timeout=120)
        r.raise_for_status()
        return r.json()

    def ask(q: str) -> dict:
        t0 = time.perf_counter()
        t = post("/api/trace", {"query": q})
        ms = round((time.perf_counter() - t0) * 1000)
        answer = post("/api/answer", {"query": q, "context": t["context"]})["answer"]
        print(f"  {q}\n    {answer}")
        keep = ("id", "label", "score_total", "score_vector", "score_graph", "recency")
        log = t["trace_log"]
        return {
            "question": q, "answer": answer, "ms": ms,
            "trace": {"query": q, "facts": t["facts"],
                      "results": [{k: r.get(k) for k in keep} for r in t["results"][:6]],
                      "trace_log": {"intent": log["intent"]}},
        }

    repos = []
    for repo, questions in QUESTIONS.items():
        print(repo)
        graph = post("/api/demo/ingest", {"repo": repo, "snapshot": True})
        asked = [ask(q) for q in questions]
        file = graph["example"]["file"]
        post("/api/demo/remember", {"subject": file, "relation": "OWNED_BY", "object": TEAM, "source": "standup"})
        told = [ask(f"Who authored the PR that touches the file the {TEAM} owns?"), ask(f"Which team owns {file}?")]
        repos.append({"graph": graph, "asked": asked, "fact": f"{file} OWNED_BY {TEAM}", "told": told})
    OUT.write_text(json.dumps({"recorded": date.today().isoformat(), "repos": repos}, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")


if __name__ == "__main__":
    main()
