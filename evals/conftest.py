"""Shared pytest fixtures and JSON report writer for evals/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.mcp_client import OpenStreetMapMCPClient
from backend.models import MCPTrace, MetroInfo, OSMSnapshot
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage

FIXTURES_PATH = Path(__file__).resolve().parent / "fixtures" / "sample_transcripts.json"
REPORT_PATH = Path(__file__).resolve().parent / "reports" / "latest_eval_report.json"

_EVAL_RESULTS: list[dict[str, Any]] = []


class EvalMCPClient(OpenStreetMapMCPClient):
    """Deterministic MCP client for offline-reproducible AI evaluations."""

    def __init__(self, storage: SQLiteStorage) -> None:
        super().__init__(storage)
        self.available_tools = ["find_nearby_places"]

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def get_snapshot(self, listing, commute_point=None, radius_m=3000):
        snap = OSMSnapshot(
            status="ok",
            nearest_metro=MetroInfo(name="Indiranagar Metro", distance_m=950, walk_min=12),
            amenities_within_500m=["supermarket", "pharmacy", "park"],
            commute_note=f"Checked relative to {commute_point}." if commute_point else None,
        )
        return snap, MCPTrace(tool_name="find_nearby_places", listing_id=listing.listing_id, status="ok")


@pytest.fixture
def eval_client(tmp_path: Path) -> TestClient:
    store = SQLiteStorage(tmp_path / "eval_state.db")
    app = create_app(storage=store, mcp_client=EvalMCPClient(store), rag=NeighborhoodRAG())
    return TestClient(app)


@pytest.fixture
def sample_transcripts() -> list[dict[str, Any]]:
    return json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "call":
        _EVAL_RESULTS.append(
            {
                "nodeid": report.nodeid,
                "outcome": report.outcome,
                "duration_sec": round(report.duration, 4),
            }
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if not _EVAL_RESULTS:
        return
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    passed = sum(1 for r in _EVAL_RESULTS if r["outcome"] == "passed")
    failed = sum(1 for r in _EVAL_RESULTS if r["outcome"] != "passed")
    payload = {
        "exit_status": exitstatus,
        "total": len(_EVAL_RESULTS),
        "passed": passed,
        "failed": failed,
        "cases": _EVAL_RESULTS,
    }
    REPORT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
