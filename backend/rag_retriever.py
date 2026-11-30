"""In-memory BM25 retriever over pre-chunked neighborhood guides with citation metadata."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from rank_bm25 import BM25Okapi

from backend.models import Citation

DEFAULT_GUIDES_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "neighborhood_guides" / "guides_chunks.json"
)


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class NeighborhoodRAG:
    """Loads <=3 neighborhood guides at startup and retrieves cited chunks via BM25."""

    def __init__(self, guides_path: str | Path | None = None) -> None:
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

        bm25 = self._bm25_by_area[area_key]
        tokens = _tokenize(query)
        if not tokens:
            selected = area_chunks[:top_k]
        else:
            scores = bm25.get_scores(tokens)
            ranked = sorted(
                zip(scores, area_chunks),
                key=lambda pair: pair[0],
                reverse=True,
            )
            selected = [chunk for score, chunk in ranked[:top_k] if score >= min_score]
            if not selected and ranked and ranked[0][0] > 0:
                selected = [ranked[0][1]]

        return [
            Citation(
                chunk_id=c["chunk_id"],
                neighborhood=c["neighborhood"],
                topic=c["topic"],
                source_title=c["source_title"],
                source_url=c["source_url"],
                section_heading=c["section_heading"],
                excerpt=c["text"][:280] + ("..." if len(c["text"]) > 280 else ""),
            )
            for c in selected
        ]

    def get_by_ids(self, chunk_ids: list[str]) -> list[Citation]:
        """Resolve citation IDs to Citation objects."""
        out: list[Citation] = []
        for cid in chunk_ids:
            c = self.by_id.get(cid)
            if c:
                out.append(
                    Citation(
                        chunk_id=c["chunk_id"],
                        neighborhood=c["neighborhood"],
                        topic=c["topic"],
                        source_title=c["source_title"],
                        source_url=c["source_url"],
                        section_heading=c["section_heading"],
                        excerpt=c["text"][:280] + ("..." if len(c["text"]) > 280 else ""),
                    )
                )
        return out
