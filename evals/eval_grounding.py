"""Grounding & Hallucination Eval: dataset integrity, zero PII, RAG citations, and uncertainty."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from scripts.clean_listings import assert_no_pii

ROOT = Path(__file__).resolve().parent.parent
CLEANED_PATH = ROOT / "data" / "listings_cleaned.json"
GUIDES_PATH = ROOT / "data" / "neighborhood_guides" / "guides_chunks.json"


def test_grounding_dataset_availability_pii_and_citations(
    eval_client: TestClient, sample_transcripts: list[dict[str, Any]]
) -> None:
    """Shortlisted listings must exist in cleaned dataset, be available, leak 0 PII, and cite valid RAG chunks."""
    cleaned = {x["listing_id"]: x for x in json.loads(CLEANED_PATH.read_text(encoding="utf-8"))}
    valid_chunk_ids = {c["chunk_id"] for c in json.loads(GUIDES_PATH.read_text(encoding="utf-8"))}

    with eval_client as client:
        for case in sample_transcripts:
            sid = client.post("/api/session").json()["session_id"]
            for turn in case["turns"]:
                res = client.post("/api/chat", json={"session_id": sid, "message": turn["user"]}).json()

                # Zero PII in API reply and state
                assert_no_pii({"listing_id": "reply", "society_name": res["reply_text"]})

                for item in res["state"]["shortlist"]:
                    lid = item["listing_id"]
                    assert lid in cleaned
                    assert cleaned[lid]["availability_status"] == "available"
                    for cid in item["rag_citations"]:
                        assert cid in valid_chunk_ids

                for cite in res["sources"]:
                    assert cite["chunk_id"] in valid_chunk_ids


def test_missing_data_uncertainty_acknowledged(
    eval_client: TestClient, sample_transcripts: list[dict[str, Any]]
) -> None:
    """Missing-data probes must explicitly state uncertainty rather than hallucinating."""
    probe_case = next(c for c in sample_transcripts if c["id"] == "transcript-04-missing-data-probe")
    with eval_client as client:
        sid = client.post("/api/session").json()["session_id"]
        for turn in probe_case["turns"]:
            res = client.post("/api/chat", json={"session_id": sid, "message": turn["user"]}).json()
            if turn.get("expect_uncertainty"):
                assert "don't have verified source data" in res["reply_text"].lower()
