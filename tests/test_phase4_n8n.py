"""Phase 4 verification tests: n8n webhook client, auth headers, HTML escaping, and non-blocking booking."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.models import SessionState
from backend.n8n_client import build_n8n_payload, send_shortlist_email
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage
from tests.test_phase2_backend import StubMCP

WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "n8n" / "shortlist_pdf_email_workflow.json"


def test_workflow_json_has_auth_and_escaped_html() -> None:
    wf = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    node_names = {n["name"] for n in wf["nodes"]}
    assert {"Webhook", "Verify Secret", "HTML Builder (Escaped)", "HTML to PDF (Gotenberg)", "Send Email (SMTP)"} <= node_names
    code_node = next(n for n in wf["nodes"] if n["name"] == "HTML Builder (Escaped)")
    assert "escape" in code_node["parameters"]["jsCode"].lower() or "esc" in code_node["parameters"]["jsCode"]


@pytest.mark.anyio
async def test_n8n_client_handles_unreachable_webhook_and_no_email_in_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("N8N_WEBHOOK_URL", "http://127.0.0.1:59999/webhook/does-not-exist")
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "super-secret")
    state = SessionState(session_id="s-123")
    with caplog.at_level(logging.INFO):
        ok = await send_shortlist_email(state, "private.user@example.com", [])
    assert ok is False
    assert "private.user@example.com" not in caplog.text


def test_booking_succeeds_even_when_n8n_is_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("N8N_WEBHOOK_URL", "http://127.0.0.1:59999/webhook/fail")
    store = SQLiteStorage(tmp_path / "p4.db")
    app = create_app(storage=store, mcp_client=StubMCP(store), rag=NeighborhoodRAG())
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        client.post("/api/chat", json={"session_id": sid, "message": "2BHK in HSR Layout budget 45k"})
        r = client.post("/api/chat", json={"session_id": sid, "message": "Yes"}).json()
        lid = r["state"]["shortlist"][0]["listing_id"]
        b = client.post(
            "/api/book",
            json={
                "session_id": sid,
                "listing_id": lid,
                "slot_iso": (datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=1)).isoformat(),
                "recipient_email": "renter@example.com",
            },
        )
        assert b.status_code == 200
        assert b.json()["confirmation_code"].startswith("PS-2026-")
        payload = build_n8n_payload(store.load_session(sid), "renter@example.com", [])
        assert payload["booking"]["confirmation_code"] == b.json()["confirmation_code"]
