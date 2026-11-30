"""Edit Correctness Eval: verifies delta-only shortlist refinements preserve unaffected items."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def test_delta_edits_only_modify_affected_items(
    eval_client: TestClient, sample_transcripts: list[dict[str, Any]]
) -> None:
    """Refinement turns must preserve unaffected listing_ids, osm_snapshots, and rag_citations."""
    delta_case = next(c for c in sample_transcripts if c["id"] == "transcript-02-delta-edits")
    with eval_client as client:
        sid = client.post("/api/session").json()["session_id"]
        prev_items_by_id: dict[str, dict[str, Any]] = {}

        for turn in delta_case["turns"]:
            res = client.post("/api/chat", json={"session_id": sid, "message": turn["user"]}).json()
            shortlist = res["state"]["shortlist"]
            curr_by_id = {item["listing_id"]: item for item in shortlist}

            if "assert_diff" in turn:
                spec = turn["assert_diff"]
                diff = res["diff"]
                if "removed_above_rent" in spec:
                    cap = spec["removed_above_rent"]
                    expected_kept = {
                        lid for lid, item in prev_items_by_id.items() if item["listing"]["rent_inr"] <= cap
                    }
                    expected_removed = set(prev_items_by_id.keys()) - expected_kept
                    assert set(diff["kept"]) == expected_kept
                    assert set(diff["removed"]) == expected_removed
                    assert set(curr_by_id.keys()) == expected_kept

                if spec.get("preserve_kept"):
                    for lid in diff["kept"]:
                        assert curr_by_id[lid]["osm_snapshot"] == prev_items_by_id[lid]["osm_snapshot"]
                        assert curr_by_id[lid]["rag_citations"] == prev_items_by_id[lid]["rag_citations"]

            prev_items_by_id = curr_by_id
