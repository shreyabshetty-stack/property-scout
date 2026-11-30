# Phase 2 — Backend Orchestrator, SQLite State, OSM MCP & BM25 RAG

**Goal**: Build the FastAPI backend with SQLite-backed `SessionState`, `open-streetmap-mcp` (`stdio`) client with startup pre-warming, in-memory BM25 RAG retriever, and deterministic orchestrator.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `backend/__init__.py` | Python package marker |
| `Create` | `backend/models.py` | Pydantic models for `SessionState`, `Preferences`, `DeltaOperation`, `Listing`, `OSMSnapshot`, `Citation`, `Booking`, and all 5 API endpoints |
| `Create` | `backend/storage.py` | SQLite (`data/app_state.db`) CRUD for `SessionState` (24h TTL) and `osm_cache` |
| `Create` | `backend/mcp_client.py` | Managed `stdio` `open-streetmap-mcp` client (`asyncio.Lock`, 5s timeout, startup pre-warm, commute cache keyed by `(listing_id, query_type, radius_m, commute_point)`) |
| `Create` | `backend/rag_retriever.py` | Loads `guides_chunks.json` at startup; neighborhood-filtered `rank_bm25` retrieval (`top_k=4`, `min_score=0.5`) |
| `Create` | `backend/orchestrator.py` | Intent router (8 intents), ≤5 clarifying question budget, confirmation gate, deterministic `DeltaOperation` engine, grounded synthesis, booking code generator |
| `Create` | `backend/app.py` | FastAPI app with `/api/session`, `/api/transcribe`, `/api/chat`, `/api/book`, `/api/health` + lifespan startup |
| `Create` | `tests/test_phase2_backend.py` | Unit/integration tests for delta edits, zero-match relaxation, OSM timeout fallback, empty STT, and missing RAG uncertainty |

---

## Key Architectural Contracts

### 1. API Endpoints (`backend/app.py` & `backend/models.py`)
- `POST /api/session` -> `{ "session_id": "uuid", "state": SessionState }`
- `POST /api/transcribe` (multipart `file`, max **5 MB**, max **60s**) -> `{ "transcript": str }` (calls OpenAI `whisper-1`; empty transcript returns `{ "transcript": "" }` without mutating `SessionState`).
- `POST /api/chat` (`{ "session_id": str, "message": str }`) -> `{ "state": SessionState, "reply_text": str, "sources": list[Citation], "mcp_trace": list[MCPTrace], "diff": { "added": list[str], "removed": list[str], "kept": list[str] } }`
- `POST /api/book` (`{ "session_id": str, "listing_id": str, "slot_iso": str, "recipient_email": EmailStr | None }`) -> Commits `Booking` (`PS-YYYY-XXXX` deterministic hash/random code) immediately; if `recipient_email` is provided, dispatches n8n via FastAPI `BackgroundTasks` **without storing `recipient_email` in `SessionState` or logs**.
- `GET /api/health` -> `{ "status": "ok", "listings_loaded": int, "rag_chunks_loaded": int, "mcp_tools": list[str] }`

### 2. OpenStreetMap MCP (`backend/mcp_client.py`)
- Launches `open-streetmap-mcp` (`jagan-shanmugam/open-streetmap-mcp`) via `mcp.client.stdio`.
- Discovers tools on startup via `session.list_tools()` and pre-warms static POIs (`nearest_metro`, `amenities_within_500m`) for all ≤15 listings into SQLite `osm_cache`.
- Serializes `stdio` calls with `asyncio.Lock` and `asyncio.wait_for(..., timeout=5.0)`.
- On timeout/error: returns `OSMSnapshot(status="unavailable")`—never fabricates distances.
- Walking time formula: `round(distance_m / 80)` minutes (`80 m/min`). Metro cap: `3000m`; `"within 15 min of metro"` = `<= 1200m`.

### 3. Deterministic Orchestrator Rules (`backend/orchestrator.py`)
- **Intents**: `PROVIDE_PREFS | CONFIRM_CONSTRAINTS | REFINE_SHORTLIST | EXPLAIN_LISTING | EXPLAIN_AREA | BOOK_VISIT | SEND_SUMMARY | CLARIFY`.
- **State Transitions**: `PREFERENCE_COLLECTION -> CONFIRMATION -> SHORTLIST_ACTIVE -> BOOKED`. Any `REFINE_SHORTLIST` while in `BOOKED` transitions back to `SHORTLIST_ACTIVE`.
- **Must-Haves Mapping**: `"parking"` -> `"covered_parking" in amenities`; `"pet-friendly"` / `"pets"` -> `pet_friendly == True`; `"balcony"` -> `"balcony" in amenities`; `"lift"` -> `"lift" in amenities`.
- **Delta-Only Edits**: LLM outputs a typed `DeltaOperation` (`DROP_ABOVE_RENT`, `MAX_METRO_MIN`, `REQUIRE_AMENITY`, `REQUIRE_PET_FRIENDLY`, `ADD_ONE_WITH_AMENITY`). Python executes the set operation on `SessionState.shortlist`:
  - `ADD_ONE_WITH_AMENITY` selects from remaining `available` listings matching current `bhk` & `max_rent_inr`, sorted by `(rent_inr ASC, listing_id ASC)`, taking the first match.
  - Existing kept items preserve `listing_id`, `osm_snapshot`, and `rag_citations`; `rank` is re-indexed `1..N`.
- **Zero-Match Relaxation**: Compute how many listings each active constraint eliminates; identify the constraint eliminating the most listings as the `"tightest constraint"` and suggest relaxing it.
- **Note on `source_url`**: Retained in `listings_cleaned.json` strictly for internal audit/evals; never exposed in end-user `sources[]` (only RAG `Citation` URLs appear in UI `sources[]`).

---

## Verification & Exit Criteria

Run:
```bash
pytest tests/test_phase2_backend.py -v
uvicorn backend.app:app --reload --port 8000
curl http://localhost:8000/api/health
```
**Exit Criteria**:
1. `/api/health` reports `listings_loaded <= 15`, `rag_chunks_loaded > 0`, and non-empty `mcp_tools`.
2. All unit/integration tests pass: delta-only preservation, `BOOKED -> SHORTLIST_ACTIVE`, OSM timeout degradation, empty STT non-mutation, and zero-PII in `SessionState` / logs.
