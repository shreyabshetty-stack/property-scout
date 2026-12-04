"""Tests for voice booking slots, dropped-listing questions, and OSM snapshot parsing."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from backend.mcp_client import OpenStreetMapMCPClient
from backend.models import Listing, SessionPhase, ShortlistItem
from backend.orchestrator import IST, _asks_about_dropped, _parse_visit_slot, _pick_shortlist_item

NOW = datetime(2026, 12, 3, 20, 30, tzinfo=IST)  # Thursday evening


def test_visit_slot_parsing_is_future_and_honours_time() -> None:
    assert _parse_visit_slot("Book a visit tomorrow at 4 PM", NOW).isoformat() == "2026-12-04T16:00:00+05:30"
    assert _parse_visit_slot("book saturday 11am", NOW).isoformat() == "2026-12-05T11:00:00+05:30"
    assert _parse_visit_slot("book thursday morning", NOW).isoformat() == "2026-12-10T11:00:00+05:30"
    assert _parse_visit_slot("book it", NOW) > NOW
    # A time already past today rolls forward instead of booking in the past.
    assert _parse_visit_slot("today at 6:30 pm", NOW) > NOW


def test_dropped_question_detection_ignores_refinements() -> None:
    assert _asks_about_dropped("why did you drop blr-009")
    assert _asks_about_dropped("which ones were dropped")
    assert _asks_about_dropped("why was blr-013 removed")
    assert not _asks_about_dropped("drop anything above 35k")
    assert not _asks_about_dropped("i dropped my budget, show more")
    assert not _asks_about_dropped("what happens if i drop the pet requirement")


def _listing(lid: str, name: str) -> Listing:
    return Listing(
        listing_id=lid,
        source_pin_id=lid,
        source_url="https://example.invalid",
        availability_status="available",
        neighborhood="Koramangala",
        sub_locality="Koramangala",
        latitude=12.9352,
        longitude=77.6245,
        rent_inr=30000,
        deposit_inr=60000,
        bedrooms_bhk=2,
        furnishing="Semi-Furnished",
        society_name=name,
        scraped_at="2026-12-01T00:00:00+00:00",
    )


def test_pick_shortlist_item_by_ordinal_id_or_default() -> None:
    items = [
        ShortlistItem(listing_id=lid, rank=i, listing=_listing(lid, f"Residence {i}"))
        for i, lid in enumerate(["blr-012", "blr-013"], start=1)
    ]
    assert _pick_shortlist_item(items, "book the second one").listing_id == "blr-013"
    assert _pick_shortlist_item(items, "book blr-013 tomorrow").listing_id == "blr-013"
    assert _pick_shortlist_item(items, "book a visit").listing_id == "blr-012"


def _tool_result(payload: dict) -> SimpleNamespace:
    return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(payload))])


def test_snapshot_built_from_find_nearby_places_output() -> None:
    metro = OpenStreetMapMCPClient._result_json(
        _tool_result(
            {
                "categories": {
                    "railway": {
                        "station": [
                            {"name": "Mainline Halt", "latitude": 12.936, "longitude": 77.625, "tags": {"railway": "station"}},
                            {"name": "BTM Layout", "latitude": 12.9166, "longitude": 77.6101,
                             "tags": {"station": "subway", "network": "Namma Metro"}},
                            {"name": "Central Silk Board", "latitude": 12.9177, "longitude": 77.6233,
                             "tags": {"station": "subway", "network": "Namma Metro"}},
                        ]
                    }
                }
            }
        )
    )
    amenities = {"categories": {"amenity": {"pharmacy": [{}], "restaurant": [{}]}, "shop": {"supermarket": [{}]}}}

    snap = OpenStreetMapMCPClient._build_snapshot(12.9352, 77.6245, metro, amenities)

    assert snap.status == "ok"
    # Non-metro railway stations are ignored; nearest metro is chosen by computed distance.
    assert snap.nearest_metro is not None
    assert snap.nearest_metro.name == "Central Silk Board Metro"
    assert 1900 < snap.nearest_metro.distance_m < 2000
    assert snap.nearest_metro.walk_min == round(snap.nearest_metro.distance_m / 80)
    assert snap.amenities_within_500m == ["supermarket", "pharmacy", "restaurant"]


def test_snapshot_without_metro_states_absence() -> None:
    snap = OpenStreetMapMCPClient._build_snapshot(12.9, 77.6, {"categories": {}}, {"categories": {}})
    assert snap.nearest_metro is None
    assert "No metro station found" in (snap.commute_note or "")


# --- LLM required (no keyword-rule fallback) -------------------------------------------------

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openai import RateLimitError  # noqa: E402

from backend.app import create_app  # noqa: E402
from backend.rag_retriever import NeighborhoodRAG  # noqa: E402
from backend.storage import SQLiteStorage  # noqa: E402
from tests.test_phase2_backend import StubMCP  # noqa: E402


def _rate_limit(retry_after: str) -> RateLimitError:
    resp = httpx.Response(
        429,
        headers={"retry-after": retry_after},
        request=httpx.Request("POST", "https://llm.invalid/v1/chat/completions"),
    )
    return RateLimitError("Rate limit reached", response=resp, body=None)


class _FakeLLM:
    """Stand-in for AsyncOpenAI. Outcomes: Exception (raised), str (final text), or
    {"tool_calls": [(name, args_dict), ...]} (an assistant message that calls tools)."""

    def __init__(self, outcomes: list) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **_kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, dict):
            calls = [
                SimpleNamespace(
                    id=f"call_{self.calls}_{k}",
                    function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                )
                for k, (name, args) in enumerate(outcome["tool_calls"])
            ]
            message = SimpleNamespace(content=None, tool_calls=calls, model_extra={})
        else:
            message = SimpleNamespace(content=outcome, tool_calls=None, model_extra={})
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def required_app(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_REQUIRED", "true")
    store = SQLiteStorage(tmp_path / "required.db")
    app = create_app(storage=store, mcp_client=StubMCP(store), rag=NeighborhoodRAG())
    return app, store


def test_required_llm_not_configured_returns_503(required_app) -> None:
    app, store = required_app
    app.state.orchestrator.openai = None
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "2BHK in Koramangala under 40k"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "not_configured"
    assert store.load_session(sid).turn_history == []  # turn not applied


def test_required_llm_rate_limited_reports_busy_without_rules(required_app) -> None:
    app, store = required_app
    app.state.orchestrator.openai = _FakeLLM([_rate_limit("30")])  # longer than LLM_MAX_WAIT_SEC
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "2BHK in Koramangala under 40k"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "rate_limited"
    assert r.headers["retry-after"] == "30"
    state = store.load_session(sid)
    assert state.turn_history == [] and state.preferences.bhk is None  # no regex extraction happened


def test_required_llm_waits_out_short_rate_limit(required_app) -> None:
    app, _ = required_app
    fake = _FakeLLM(
        [
            _rate_limit("0.01"),
            {"tool_calls": [("update_preferences", {"neighborhoods": ["Koramangala"], "bhk": 2, "max_rent_inr": 40000})]},
            "A 2BHK in Koramangala up to 40,000 rupees a month. Shall I show you homes?",
        ]
    )
    app.state.orchestrator.openai = fake
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "2BHK in Koramangala under 40k"})
    assert r.status_code == 200
    assert fake.calls == 3  # rate-limited call, tool call, final answer
    tools = [t["tool_name"] for t in r.json()["mcp_trace"]]
    assert "tool:update_preferences" in tools and any(t.startswith("llm:") for t in tools)
    assert r.json()["reply_text"].startswith("A 2BHK in Koramangala")
    assert r.json()["state"]["preferences"]["bhk"] == 2


def test_agent_saves_short_answer_via_tool(required_app) -> None:
    """'4' after the bedrooms question: the agent records it with update_preferences."""
    app, store = required_app
    app.state.orchestrator.openai = _FakeLLM(
        [{"tool_calls": [("update_preferences", {"bhk": 4})]}, "Four bedrooms, got it. What's your monthly budget?"]
    )
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "4"})
    assert r.status_code == 200
    assert store.load_session(sid).preferences.bhk == 4


def test_agent_builds_shortlist_and_strips_invented_citations(required_app) -> None:
    app, store = required_app
    app.state.orchestrator.openai = _FakeLLM(
        [
            {
                "tool_calls": [
                    ("update_preferences", {"neighborhoods": ["Koramangala"], "bhk": 2, "max_rent_inr": 40000}),
                    ("create_shortlist", {}),
                ]
            },
            "I found two homes in Koramangala [made-up-source].",
        ]
    )
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "show me 2BHKs in Koramangala under 40k"})
    body = r.json()
    assert r.status_code == 200
    assert [i["listing_id"] for i in body["state"]["shortlist"]] == ["blr-012", "blr-013"]
    assert body["state"]["phase"] == "SHORTLIST_ACTIVE"
    assert set(body["diff"]["added"]) == {"blr-012", "blr-013"}
    assert "[made-up-source]" not in body["reply_text"]
    assert all(i["listing"]["rent_inr"] <= 40000 for i in body["state"]["shortlist"])


def test_phrasing_that_drops_a_fact_uses_exact_draft(required_app) -> None:
    app, _ = required_app
    orch = app.state.orchestrator
    orch.openai = _FakeLLM(["Your visit is booked!", "Booked, see you then."])  # both drop the code
    import asyncio

    draft = "Booked site visit for Monalisa Apartments (blr-012). Confirmation code: PS-2026-AB12."
    reply, _ = asyncio.run(orch._phrase_reply("book it", draft))
    assert reply == draft


def test_required_llm_empty_answer_reports_bad_output(required_app) -> None:
    app, store = required_app
    app.state.orchestrator.openai = _FakeLLM([""])
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        r = client.post("/api/chat", json={"session_id": sid, "message": "hello"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "bad_output"
    assert store.load_session(sid).turn_history == []


def test_unknown_citations_are_removed() -> None:
    from backend.orchestrator import _drop_unknown_citations

    valid = {"koramangala-wiki-01", "koramangala-wiki-03"}
    text = "Rent fits your budget [chunk_id:match_reasons]. Tree-lined roads [koramangala-wiki-01]. Far from airport [koramangala-wiki-01, koramangala-wiki-03]."
    assert _drop_unknown_citations(text, valid) == (
        "Rent fits your budget. Tree-lined roads [koramangala-wiki-01]. "
        "Far from airport [koramangala-wiki-01, koramangala-wiki-03]."
    )


def test_rent_normalization() -> None:
    from backend.orchestrator import _normalize_rent

    assert _normalize_rent(25) == 25000  # "25k" read as 25
    assert _normalize_rent("40,000") == 40000
    assert _normalize_rent(1) is None  # not a real budget
    assert _normalize_rent(None) is None


def test_magpie_language_from_voice_name() -> None:
    from backend.nvidia_speech import _tts_language

    assert _tts_language("Magpie-Multilingual.EN-US.Aria") == "en-US"
    assert _tts_language("Magpie-Multilingual.HI-IN.Sofia") == "hi-IN"
    assert _tts_language("custom") == "en-US"


def test_speech_text_is_natural_to_say() -> None:
    from backend.speech_text import to_speech_text as say

    assert say("Monalisa Apartments (blr-012) at ₹35,000/mo [koramangala-wiki-01].") == (
        "Monalisa Apartments at 35,000 rupees a month."
    )
    assert say("Got it: 2BHK in HSR Layout, up to ₹25,000, pet friendly.") == (
        "Got it: 2 B H K in H S R Layout, up to 25,000 rupees, pet friendly."
    )
    assert say("Saturday at 11:00 AM, code PS-2026-F009.") == "Saturday at 11 A M, code P S 2026, F 0 0 9."
    assert say("Metro is 446m away (~6 min walk) per OSM.") == (
        "Metro is 446 metres away (about 6 minutes walk) per OpenStreetMap."
    )


def test_fact_check_ignores_trailing_comma_after_amount() -> None:
    from backend.orchestrator import _facts_to_keep

    assert _facts_to_keep("up to ₹25,000, pet friendly") == ["₹25,000"]


def test_small_talk_after_shortlist_does_not_restart_search(required_app) -> None:
    app, store = required_app
    with TestClient(app) as client:
        sid = client.post("/api/session").json()["session_id"]
        state = store.load_session(sid)
        state.preferences.neighborhoods = ["Koramangala"]
        state.preferences.bhk = 2
        state.preferences.max_rent_inr = 40000
        state.phase = SessionPhase.SHORTLIST_ACTIVE
        state.shortlist = [ShortlistItem(listing_id="blr-012", rank=1, listing=_listing("blr-012", "Monalisa"))]
        store.save_session(state)
        app.state.orchestrator.openai = _FakeLLM(["You're welcome! Want me to book a visit to Monalisa?"])
        r = client.post("/api/chat", json={"session_id": sid, "message": "Thank you."})
    assert r.status_code == 200
    assert r.json()["state"]["phase"] == "SHORTLIST_ACTIVE"
    assert [i["listing_id"] for i in r.json()["state"]["shortlist"]] == ["blr-012"]

class _FakeEmbedder:
    """Deterministic embedder: one dimension per topic keyword."""

    TOPICS = ("metro", "pub", "school", "park")

    def embed(self, texts, input_type):
        import numpy as np

        rows = []
        for t in texts:
            low = t.lower()
            v = np.array([1.0 if k in low else 0.0 for k in self.TOPICS] + [0.05], dtype=np.float32)
            rows.append(v / np.linalg.norm(v))
        return np.stack(rows)


def test_hybrid_retrieval_ranks_by_meaning_and_returns_nothing_when_unrelated(tmp_path, monkeypatch) -> None:
    import backend.rag_retriever as R

    monkeypatch.setattr(R, "EMBED_CACHE_DIR", tmp_path)
    guides = tmp_path / "guides.json"
    base = {"neighborhood": "Testpur", "topic": "t", "source_title": "s", "source_url": "u"}
    guides.write_text(
        json.dumps(
            [
                {**base, "chunk_id": "t-1", "section_heading": "Transport", "text": "The metro line runs nearby."},
                {**base, "chunk_id": "t-2", "section_heading": "Community", "text": "Many pubs and bars."},
            ]
        )
    )
    rag = R.NeighborhoodRAG(guides, embedder=_FakeEmbedder())
    assert rag.mode == "hybrid"
    assert [c.chunk_id for c in rag.retrieve("Testpur", "how good is metro access?")][0] == "t-1"
    assert rag.retrieve("Testpur", "groundwater quality?") == []  # unrelated: no citation
    assert list(tmp_path.glob("guides-*.npz"))  # chunk embeddings cached on disk


def test_bracketed_words_are_kept_but_fake_citations_dropped() -> None:
    from backend.orchestrator import _drop_unknown_citations

    out = _drop_unknown_citations(
        "The [100 Foot Road] has pubs [indiranagar-voyage-03] and cafes [made-up-source].",
        {"indiranagar-voyage-03"},
    )
    assert out == "The 100 Foot Road has pubs [indiranagar-voyage-03] and cafes."


def test_booking_rejects_past_far_future_bad_email_and_unknown_listing(tmp_path) -> None:
    from datetime import datetime, timedelta, timezone

    from tests.test_phase2_backend import _make_client

    client, store = _make_client(tmp_path)
    ist = timezone(timedelta(hours=5, minutes=30))
    with client:
        sid = client.post("/api/session").json()["session_id"]
        state = store.load_session(sid)
        state.shortlist = [ShortlistItem(listing_id="blr-012", rank=1, listing=_listing("blr-012", "Monalisa"))]
        store.save_session(state)

        def book(slot: datetime, email: str | None = None, listing: str = "blr-012"):
            return client.post(
                "/api/book",
                json={"session_id": sid, "listing_id": listing, "slot_iso": slot.isoformat(), "recipient_email": email},
            )

        now = datetime.now(ist)
        past = book(now - timedelta(days=1))
        assert past.status_code == 400 and "already passed" in past.json()["detail"]
        assert book(now + timedelta(days=120)).status_code == 400
        assert "email" in book(now + timedelta(days=1), email="not-an-email").json()["detail"]
        assert book(now + timedelta(days=1), listing="blr-999").status_code == 400
        ok = book(now + timedelta(days=1), email="renter@example.com")
        assert ok.status_code == 200 and ok.json()["confirmation_code"].startswith("PS-")
        too_long = client.post("/api/chat", json={"session_id": sid, "message": "x" * 1001})
        assert too_long.status_code == 422
