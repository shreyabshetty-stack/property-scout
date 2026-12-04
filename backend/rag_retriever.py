"""Hybrid (semantic + BM25) retriever over pre-chunked neighborhood guides with citation metadata.

Semantic search uses NVIDIA's hosted embedding model (OpenAI-compatible /v1/embeddings with
input_type query/passage). Each chunk is embedded once and cached on disk by content hash;
query embeddings are cached in memory. If embeddings are unavailable the retriever falls back
to BM25 keyword ranking, so citations keep working.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from rank_bm25 import BM25Okapi

from backend.models import Citation

logger = logging.getLogger("property_scout.rag")

DEFAULT_GUIDES_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "neighborhood_guides" / "guides_chunks.json"
)
EMBED_MODEL = os.getenv("RAG_EMBED_MODEL", "nvidia/nemotron-3.5-embed-1b")
EMBED_URL = os.getenv("RAG_EMBED_URL", "https://integrate.api.nvidia.com/v1/embeddings")
EMBED_CACHE_DIR = Path(os.getenv("RAG_CACHE_DIR", str(Path.home() / ".cache" / "property-scout" / "rag")))
# Weight of semantic similarity vs keyword match in the hybrid score.
SEMANTIC_WEIGHT = float(os.getenv("RAG_SEMANTIC_WEIGHT", "0.75"))
# Recall-oriented cut-off: chunks below it are dropped as unrelated; the agent reads the full
# text of the rest and states only what it supports. Calibrated for nemotron-3.5-embed-1b with
# sentence windows: relevant ~0.10-0.45, unrelated topics (groundwater, crime, schools where
# none are described) ~0.04-0.07.
MIN_SIMILARITY = float(os.getenv("RAG_MIN_SIMILARITY", "0.09"))
QUERY_CACHE_SIZE = 256


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _chunk_text(chunk: dict[str, Any]) -> str:
    return f"{chunk['neighborhood']} - {chunk['section_heading']}: {chunk['text']}"


def _windows(chunk: dict[str, Any], size: int = 2) -> list[str]:
    """The whole chunk plus overlapping sentence windows ("small-to-big" retrieval).

    A long paragraph's embedding is diluted by its main topic; one sentence about pubs in a
    paragraph about theatres would never match "places to eat and drink". Windows let that
    sentence match on its own while the citation still points at the whole chunk.
    """
    prefix = f"{chunk['neighborhood']} - {chunk['section_heading']}: "
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", chunk["text"]) if s.strip()]
    windows = [_chunk_text(chunk)]
    if len(sentences) > size:
        windows += [prefix + " ".join(sentences[i : i + size]) for i in range(len(sentences) - size + 1)]
    return windows


class NvidiaEmbedder:
    """Minimal client for NVIDIA's OpenAI-compatible embeddings endpoint."""

    def __init__(self, api_key: str, model: str = EMBED_MODEL, url: str = EMBED_URL) -> None:
        self.api_key = api_key
        self.model = model
        self.url = url
        self._client = httpx.Client(timeout=20.0)

    @classmethod
    def from_env(cls) -> "NvidiaEmbedder | None":
        if os.getenv("RAG_EMBEDDINGS", "on").strip().lower() in ("0", "off", "false", "no"):
            return None
        key = os.getenv("NVIDIA_API_KEY", "").strip()
        return cls(key) if key else None

    def embed(self, texts: list[str], input_type: str) -> np.ndarray:
        resp = self._client.post(
            self.url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "input": texts,
                "input_type": input_type,
                "encoding_format": "float",
                "truncate": "END",
            },
        )
        resp.raise_for_status()
        rows = sorted(resp.json()["data"], key=lambda d: d["index"])
        vectors = np.asarray([r["embedding"] for r in rows], dtype=np.float32)
        return vectors / np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9, None)


class NeighborhoodRAG:
    """Loads the neighborhood guides at startup and retrieves cited chunks (hybrid or BM25)."""

    def __init__(self, guides_path: str | Path | None = None, embedder: NvidiaEmbedder | None = None) -> None:
        path = Path(guides_path or DEFAULT_GUIDES_PATH)
        self.chunks: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
        self.by_id: dict[str, dict[str, Any]] = {c["chunk_id"]: c for c in self.chunks}
        self._by_area: dict[str, list[dict[str, Any]]] = {}
        self._bm25_by_area: dict[str, BM25Okapi] = {}

        for chunk in self.chunks:
            area_key = chunk["neighborhood"].strip().lower()
            self._by_area.setdefault(area_key, []).append(chunk)

        for area_key, area_chunks in self._by_area.items():
            corpus = [_tokenize(f"{c['section_heading']} {c['text']}") for c in area_chunks]
            self._bm25_by_area[area_key] = BM25Okapi(corpus)

        self.embedder = embedder if embedder is not None else NvidiaEmbedder.from_env()
        # chunk_id -> matrix of unit vectors (whole chunk + sentence windows)
        self._vectors: dict[str, np.ndarray] | None = None
        self._query_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._embeddings_failed = False

    @property
    def mode(self) -> str:
        return "hybrid" if self.embedder is not None and not self._embeddings_failed else "bm25"

    # ---- embeddings -----------------------------------------------------------------------

    def _cache_path(self) -> Path:
        digest = hashlib.sha256(
            (EMBED_MODEL + "\nwindows-v1\n" + "\n".join(_chunk_text(c) for c in self.chunks)).encode("utf-8")
        ).hexdigest()[:16]
        return EMBED_CACHE_DIR / f"guides-{EMBED_MODEL.replace('/', '_')}-{digest}.npz"

    def warm(self) -> bool:
        """Embed (or load cached embeddings for) every chunk. Returns True when semantic search is ready."""
        if self._vectors is not None:
            return True
        if self.embedder is None or self._embeddings_failed:
            return False
        cache = self._cache_path()
        try:
            if cache.exists():
                data = np.load(cache)
                self._vectors = {cid: data[cid] for cid in data.files}
                return True
            windows = [(c["chunk_id"], w) for c in self.chunks for w in _windows(c)]
            vectors = np.concatenate(
                [
                    self.embedder.embed([w for _, w in windows[i : i + 64]], "passage")
                    for i in range(0, len(windows), 64)
                ]
            )
            grouped: dict[str, list[np.ndarray]] = {}
            for (cid, _), vec in zip(windows, vectors):
                grouped.setdefault(cid, []).append(vec)
            self._vectors = {cid: np.stack(vs) for cid, vs in grouped.items()}
            cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez(cache, **self._vectors)
            logger.info("Embedded %d guide chunks (%d windows) with %s", len(self.chunks), len(windows), EMBED_MODEL)
            return True
        except Exception as exc:
            logger.warning("Semantic search unavailable, using BM25 only: %s", type(exc).__name__)
            self._embeddings_failed = True
            return False

    def _query_vector(self, query: str) -> np.ndarray | None:
        key = query.strip().lower()
        if key in self._query_cache:
            self._query_cache.move_to_end(key)
            return self._query_cache[key]
        try:
            vec = self.embedder.embed([query], "query")[0]  # type: ignore[union-attr]
        except Exception as exc:
            logger.warning("Query embedding failed, using BM25 for this query: %s", type(exc).__name__)
            return None
        self._query_cache[key] = vec
        if len(self._query_cache) > QUERY_CACHE_SIZE:
            self._query_cache.popitem(last=False)
        return vec

    # ---- retrieval ------------------------------------------------------------------------

    def retrieve(
        self,
        neighborhood: str,
        query: str,
        top_k: int = 4,
        min_score: float = 0.2,
    ) -> list[Citation]:
        """Return top-k cited chunks filtered strictly to the requested neighborhood."""
        area_key = neighborhood.strip().lower()
        area_chunks = self._by_area.get(area_key)
        if not area_chunks:
            return []

        tokens = _tokenize(query)
        bm25 = np.asarray(self._bm25_by_area[area_key].get_scores(tokens), dtype=np.float32) if tokens else np.zeros(
            len(area_chunks), dtype=np.float32
        )
        qvec = self._query_vector(query) if tokens and self.warm() else None

        if qvec is None:
            # Keyword-only ranking.
            if not tokens:
                return [self._citation(c) for c in area_chunks[:top_k]]
            ranked = sorted(zip(bm25.tolist(), area_chunks), key=lambda p: p[0], reverse=True)
            selected = [(c, s) for s, c in ranked[:top_k] if s >= min_score]
            if not selected and ranked and ranked[0][0] > 0:
                selected = [(ranked[0][1], ranked[0][0])]
            return [self._citation(c, s) for c, s in selected]

        # A chunk is as relevant as its best-matching window.
        sims = np.asarray([float(np.max(self._vectors[c["chunk_id"]] @ qvec)) for c in area_chunks], dtype=np.float32)  # type: ignore[index]
        bm25_norm = bm25 / bm25.max() if bm25.max() > 0 else bm25
        hybrid = SEMANTIC_WEIGHT * sims + (1 - SEMANTIC_WEIGHT) * bm25_norm
        order = np.argsort(-hybrid)
        selected = [
            (area_chunks[i], float(hybrid[i]))
            for i in order[:top_k]
            if sims[i] >= MIN_SIMILARITY  # keyword overlap alone is not evidence of relevance
        ]
        return [self._citation(c, s) for c, s in selected]

    @staticmethod
    def _citation(c: dict[str, Any], score: float | None = None) -> Citation:
        return Citation(
            chunk_id=c["chunk_id"],
            neighborhood=c["neighborhood"],
            topic=c["topic"],
            source_title=c["source_title"],
            source_url=c["source_url"],
            section_heading=c["section_heading"],
            excerpt=c["text"][:280] + ("..." if len(c["text"]) > 280 else ""),
            score=round(score, 3) if score is not None else None,
        )

    def get_by_ids(self, chunk_ids: list[str]) -> list[Citation]:
        """Resolve citation IDs to Citation objects."""
        return [self._citation(self.by_id[cid]) for cid in chunk_ids if cid in self.by_id]
