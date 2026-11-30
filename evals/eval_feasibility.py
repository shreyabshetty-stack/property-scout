"""Feasibility Eval: verifies 100% constraint adherence and commute consistency."""

from __future__ import annotations

import re
from typing import Any

from fastapi.testclient import TestClient


def _run_transcript(client: TestClient, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sid = client.post("/api/session").json()["session_id"]
    responses = []
    for turn in turns:
        res = client.post("/api/chat", json={"session_id": sid, "message": turn["user"]})
        assert res.status_code == 200
        responses.append(res.json())
    return responses


def test_feasibility_budget_bhk_and_must_haves(
    eval_client: TestClient, sample_transcripts: list[dict[str, Any]]
) -> None:
    """Every shortlisted listing must satisfy max_rent_inr, bhk, and must_haves (100% threshold)."""
    with eval_client as client:
        for case in sample_transcripts:
            responses = _run_transcript(client, case["turns"])
            final_state = responses[-1]["state"]
            prefs = final_state["preferences"]
            for item in final_state["shortlist"]:
                listing = item["listing"]
                if prefs["max_rent_inr"] is not None:
                    assert listing["rent_inr"] <= prefs["max_rent_inr"], case["id"]
                if prefs["bhk"] is not None:
                    assert listing["bedrooms_bhk"] == prefs["bhk"], case["id"]
                if prefs["neighborhoods"]:
                    assert listing["neighborhood"] in prefs["neighborhoods"], case["id"]
                for req in prefs["must_haves"]:
                    if req == "pet_friendly":
                        assert listing["pet_friendly"] is True, case["id"]
                    else:
                        assert req in listing["amenities"], case["id"]


def test_commute_claims_consistent_with_osm_snapshot(
    eval_client: TestClient, sample_transcripts: list[dict[str, Any]]
) -> None:
    """Spoken/text metro walk time in explanations must match osm_snapshot.nearest_metro.walk_min."""
    commute_case = next(c for c in sample_transcripts if c["id"] == "transcript-03-commute-probe")
    with eval_client as client:
        responses = _run_transcript(client, commute_case["turns"])
        final = responses[-1]
        shortlist = final["state"]["shortlist"]
        assert len(shortlist) >= 1
        metro = shortlist[0]["osm_snapshot"]["nearest_metro"]
        assert metro is not None
        walk_mentions = re.findall(r"~?(\d+)[\s-]*min(?:ute)?s?(?:\s*walk)?", final["reply_text"].lower())
        assert len(walk_mentions) >= 1
        assert int(walk_mentions[0]) == metro["walk_min"]
