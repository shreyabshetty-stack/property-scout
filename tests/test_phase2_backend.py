"""Phase 2 verification tests: FastAPI endpoints, SQLite state, OSM fallback, BM25 RAG, and orchestrator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.mcp_client import OpenStreetMapMCPClient
from backend.models import MetroInfo, OSMSnapshot, SessionPhase
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage


class StubMCP(OpenStreetMapMCPClient):
    """Deterministic stub MCP client for unit/integration tests."""

    def __init__(self, storage: SQLiteStorage, fail: bool = False) -> None:
        super().__init__(storage)
        self.fail = fail
        self.available_tools = [] if fail else ["find_nearby_places"]

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def get_snapshot(self, listing, commute_point=None, radius_m=3000):
        from backend.models import MCPTrace

        if self.fail:
            return (
                OSMSnapshot(status="unavailable", error="Timeout"),
                MCPTrace(tool_name="find_nearby_places", listing_id=listing.listing_id, status="error"),
            )
        snap = OSMSnapshot(
            status="ok",
            nearest_metro=MetroInfo(name="Indiranagar Metro", distance_m=900, walk_min=11),
            amenities_within_500m=["supermarket", "pharmacy"],
        )
        return snap, MCPTrace(tool_name="find_nearby_places", listing_id=listing.listing_id, status="ok")


def _make_client(tmp_path: Path, fail_mcp: bool = False) -> tuple[TestClient, SQLiteStorage]:
    store = SQLiteStorage(tmp_path / "test_state.db")
    mcp = StubMCP(store, fail=fail_mcp)
    rag = NeighborhoodRAG()
    app = create_app(storage=store, mcp_client=mcp, rag=rag)
    return TestClient(app), store


def test_health_and_session_lifecycle(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    with client:
        h = client.get("/api/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert 1 <= body["listings_loaded"] <= 15
        assert body["rag_chunks_loaded"] > 0

        s = client.post("/api/session")
        assert s.status_code == 200
        assert s.json()["state"]["phase"] == "PREFERENCE_COLLECTION"


def test_delta_edit_preserves_kept_and_booked_transition(tmp_path: Path) -> None:
    client, store = _make_client(tmp_path)
    with client:
        sid = client.post("/api/session").json()["session_id"]

        # Turn 1: preferences -> confirmation gate
        r1 = client.post(
            "/api/chat",
            json={"session_id": sid, "message": "I'm looking for a 2BHK in HSR Layout, budget 45k."},
        ).json()
        assert r1["state"]["phase"] == "CONFIRMATION"

        # Turn 2: confirm -> shortlist active
        r2 = client.post("/api/chat", json={"session_id": sid, "message": "Yes, go ahead"}).json()
        assert r2["state"]["phase"] == "SHORTLIST_ACTIVE"
        initial_ids = [i["listing_id"] for i in r2["state"]["shortlist"]]
        assert len(initial_ids) >= 1

        # Turn 3: delta edit (drop above 20k) -> only affected items removed, kept preserved
        r3 = client.post("/api/chat", json={"session_id": sid, "message": "Drop anything above 20k."}).json()
        for item in r3["state"]["shortlist"]:
            assert item["listing"]["rent_inr"] <= 20000
        assert set(r3["diff"]["kept"]).issubset(set(initial_ids))

        # Book first item -> verify recipient_email is NOT persisted in SessionState
        first_id = r3["state"]["shortlist"][0]["listing_id"]
        b = client.post(
            "/api/book",
            json={
                "session_id": sid,
                "listing_id": first_id,
                "slot_iso": (datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=1)).isoformat(),
                "recipient_email": "renter@example.com",
            },
        )
        assert b.status_code == 200
        assert b.json()["confirmation_code"].startswith("PS-2026-")
        assert b.json()["email_dispatched"] is True

        saved = store.load_session(sid)
        assert saved is not None
        assert saved.phase == SessionPhase.BOOKED
        assert "renter@example.com" not in saved.model_dump_json()

        # Post-booking refinement transitions BOOKED -> SHORTLIST_ACTIVE
        r4 = client.post("/api/chat", json={"session_id": sid, "message": "I need something pet-friendly."}).json()
        assert r4["state"]["phase"] == "SHORTLIST_ACTIVE"


def test_zero_match_relaxation_and_empty_stt_non_mutation(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    with client:
        sid = client.post("/api/session").json()["session_id"]

        # Empty audio upload returns empty transcript without error
        tr = client.post("/api/transcribe", files={"file": ("empty.webm", b"", "audio/webm")})
        assert tr.status_code == 200
        assert tr.json()["transcript"] == ""

        # Empty chat message does not mutate turn_history
        empty_chat = client.post("/api/chat", json={"session_id": sid, "message": "   "}).json()
        assert empty_chat["state"]["turn_history"] == []

        # Overly strict 5k budget -> zero match -> tightest constraint suggestion
        client.post(
            "/api/chat",
            json={"session_id": sid, "message": "2BHK in Koramangala budget 5k"},
        )
        r = client.post("/api/chat", json={"session_id": sid, "message": "Yes"}).json()
        assert r["state"]["shortlist"] == []
        assert "tightest constraint" in r["reply_text"].lower()


def test_osm_unavailable_and_missing_rag_uncertainty(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path, fail_mcp=True)
    with client:
        sid = client.post("/api/session").json()["session_id"]
        client.post(
            "/api/chat",
            json={"session_id": sid, "message": "2BHK in HSR Layout budget 40k"},
        )
        r = client.post("/api/chat", json={"session_id": sid, "message": "Yes"}).json()
        assert len(r["state"]["shortlist"]) >= 1
        assert r["state"]["shortlist"][0]["osm_snapshot"]["status"] == "unavailable"

        # Probe missing RAG topic -> explicit uncertainty
        probe = client.post(
            "/api/chat",
            json={"session_id": sid, "message": "What's this area like for groundwater levels?"},
        ).json()
        assert "don't have verified source data" in probe["reply_text"].lower()
