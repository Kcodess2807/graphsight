"""Retrieved versus used, on a two-node LangGraph agent. Offline, no API key.
The retriever ranks PR #101 highest; the answer is built from PR #412.

    pip install graphsight "graphsight-langgraph[example]"
    python demo/first_trace.py
    graphsight .graphsight/
"""

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langgraph.graph import END, StateGraph
from typing_extensions import TypedDict

from graphsight_langgraph import LangGraphTracer, save_trace

QUESTION = "what broke the session flow?"


class State(TypedDict):
    question: str
    docs: list
    answer: str


class MyRetriever(BaseRetriever):
    def _get_relevant_documents(self, query, *, run_manager=None):
        return [
            Document(
                page_content="PR #412 'fix: refresh the expired token on 401' merged yesterday.",
                metadata={"id": "pr_412", "label": "PR #412",
                          "kind": "pull_request", "score": 0.34},
            ),
            Document(
                page_content="PR #101 'refactor: session helpers' merged 8 months ago.",
                metadata={"id": "pr_101", "label": "PR #101",
                          "kind": "pull_request", "score": 0.91},
            ),
        ]


retriever = MyRetriever()


def retrieve(state: State, config):
    return {"docs": retriever.invoke(state["question"], config=config)}


def answer(state: State, config):
    return {"answer": "PR #412 fixed it, the token refresh now retries once on a 401."}


graph = StateGraph(State)
graph.add_node("retrieve", retrieve)
graph.add_node("answer", answer)
graph.set_entry_point("retrieve")
graph.add_edge("retrieve", "answer")
graph.add_edge("answer", END)
app = graph.compile()

tracer = LangGraphTracer()                       # the one line added to the agent
result = app.invoke({"question": QUESTION}, config={"callbacks": [tracer]})
trace = tracer.finish(query=QUESTION, answer=result["answer"])
path = save_trace(trace)

print(f"answer: {result['answer']}\n")
print(f"{'retrieved':<10}{'score':>7}{'overlap':>9}   verdict (used when overlap >= 0.2)")
for item in (i for r in trace.retrievals for i in r.items):
    verdict = "used in the answer" if (item.answer_overlap or 0) >= 0.2 else "retrieved, unused"
    print(f"{item.label:<10}{item.score:>7.2f}{item.answer_overlap:>9.3f}   {verdict}")
print(f"\nsaved {path}\nopen it: graphsight .graphsight/")
