"""One embedder for every write and every query, so they share one vector space.

fastembed runs MiniLM on ONNX in about 190 MB with no torch. Its vectors match
sentence-transformers' to five decimals, so graphs built either way still work.
"""

from __future__ import annotations

import logging
import threading
import time
from functools import lru_cache
from typing import Callable

logger = logging.getLogger(__name__)
_lock = threading.Lock()


def _normalize(vec) -> list[float]:
    norm = sum(float(x) * float(x) for x in vec) ** 0.5 or 1.0
    return [float(x) / norm for x in vec]


@lru_cache(maxsize=4)
def embedder(model: str) -> Callable[[str], list[float]]:
    """text -> unit vector, MiniLM on ONNX through fastembed. Its .many takes a list."""
    from fastembed import TextEmbedding

    name = model if "/" in model else f"sentence-transformers/{model}"
    logger.info("Loading embedder %s (onnx)", name)
    onnx = TextEmbedding(name)

    def encode(text: str) -> list[float]:
        # ponytail: one lock around ONNX; a session per thread if embeds ever queue
        with _lock:
            return _normalize(next(iter(onnx.embed([text]))))

    def many(texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        # the lock goes back between chunks, so a question isn't stuck behind a whole import
        for i in range(0, len(texts), 64):
            with _lock:
                out += map(_normalize, onnx.embed(texts[i:i + 64], batch_size=64))
            time.sleep(0.005)  # without a pause this thread takes the lock straight back
        return out
    encode.many = many
    return encode
