# The Graphsight API as one container (this is what the Hugging Face Space runs).
# Build from the repo root:  docker build -f backend/Dockerfile .
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# HF Spaces convention: run as uid 1000 with a writable home.
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/home/user/.cache/fastembed \
    GRAPHSIGHT_DB_PATH=/home/user/app/graphs/pydantic__pydantic.lbug
WORKDIR /home/user/app

COPY --chown=user graphsight-memory /home/user/graphsight-memory
COPY --chown=user graphsight-langgraph /home/user/graphsight-langgraph
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir /home/user/graphsight-memory "/home/user/graphsight-langgraph[example]" \
      fastapi "uvicorn[standard]" slowapi \
      "mcp>=1.2.0,<2" openai python-dotenv tqdm

COPY --chown=user backend/ .

# Bake in the embedding model, the vector extension and three graphs built from
# frozen snapshots, so a cold start needs no downloads.
RUN for r in pallets/click:pallets_click pytest-dev/pytest:pytest_dev_pytest pydantic/pydantic:pydantic_pydantic; do \
      python scripts/ingest_github.py --repo "${r%%:*}" --snapshot "eval/corpus/${r##*:}.json" --no-text --reset || exit 1; \
    done && ls -la graphs

EXPOSE 7860
# One worker: the in-memory rate limiter and single-file LadybugDB require it.
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "7860", "--workers", "1"]
