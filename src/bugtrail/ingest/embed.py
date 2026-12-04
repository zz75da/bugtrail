"""Local CPU embeddings (fastembed, BAAI/bge-small-en-v1.5, 384 dims) with an on-disk cache.

The cache is a SQLite table keyed by sha1(model + text): re-indexing the same repo at another
commit only embeds the functions whose text changed.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import sqlite3
from array import array
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol

from bugtrail.ingest.ast_parser import FunctionInfo, split_identifier
from bugtrail.paths import default_cache_dir

MODEL = "BAAI/bge-small-en-v1.5"
DIM = 384
# BGE v1.5 retrieval instruction, prepended to queries only (documents are embedded as-is)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
DEFAULT_CACHE_DIR = default_cache_dir()  # `cache/` in a clone, a per-user folder elsewhere


class Embedder(Protocol):
    model: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


# ~150 tokens. CPU cost grows fast with length: 4.5 texts/s at 2,000 chars, ~15/s at 600
# (measured, bge-small ONNX, 12 threads). Name, signature, docstring and first lines carry
# most of the meaning anyway.
EMBED_MAX_CHARS = 600
BATCH_SIZE = 16


def function_text(fn: FunctionInfo) -> str:
    """What gets embedded for a function: where it lives, its signature, doc and code."""
    return f"{fn.qname}\n{fn.signature}\n{fn.doc}\n{fn.code}".strip()[:EMBED_MAX_CHARS]


class _Cache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS emb (key TEXT PRIMARY KEY, vec BLOB)")

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha1(f"{model}\0{text}".encode()).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for k, blob in self.db.execute(
                f"SELECT key, vec FROM emb WHERE key IN ({marks})", chunk
            ):
                out[k] = array("f", blob).tolist()
        return out

    def put_many(self, items: Iterable[tuple[str, list[float]]]) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO emb VALUES (?, ?)",
            ((k, array("f", v).tobytes()) for k, v in items),
        )
        self.db.commit()


class FastEmbedder:
    """fastembed ONNX model on CPU. The model is downloaded once into `cache/fastembed`."""

    def __init__(self, model: str = MODEL, cache_dir: Path = DEFAULT_CACHE_DIR) -> None:
        self.model = model
        self.dim = DIM
        self.cache_dir = cache_dir
        self._cache = _Cache(cache_dir / "embeddings.sqlite")
        self._model = None
        self.computed = 0  # embeddings computed (not served from the cache) by this instance

    def _encoder(self):  # lazy: importing/loading the ONNX model takes a few seconds
        if self._model is None:
            # Windows without developer mode: HF cache falls back to copies, warns loudly
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            from fastembed import TextEmbedding

            self._model = TextEmbedding(
                model_name=self.model, cache_dir=str(self.cache_dir / "fastembed")
            )
        return self._model

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        keys = [_Cache.key(self.model, t) for t in texts]
        found = self._cache.get_many(list(set(keys)))
        todo = {k: t for k, t in zip(keys, texts, strict=True) if k not in found}
        # sorted by length: texts in a batch are padded to the longest, so similar lengths
        # waste less compute
        missing = sorted(todo.items(), key=lambda kv: (len(kv[1]), kv[0]))
        if missing:
            vecs = self._encoder().embed([t for _, t in missing], batch_size=BATCH_SIZE)
            new = [(k, [float(x) for x in v]) for (k, _), v in zip(missing, vecs, strict=True)]
            self._cache.put_many(new)
            found.update(new)
            self.computed += len(new)
        return [found[k] for k in keys]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([QUERY_PREFIX + text])[0]


class HashEmbedder:
    """Deterministic bag-of-words embedder for tests: shared words -> higher cosine."""

    model = "hash-bow"
    dim = DIM

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[A-Za-z0-9_]+", text):
            for w in split_identifier(tok):
                h = int(hashlib.md5(w.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0
        if not any(v):
            v[0] = 1.0  # never a zero vector: cosine would be undefined
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)
