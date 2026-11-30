# The Property Scout — End-to-End Design Specification

> **Document Purpose**: Consolidated end-to-end specification for **The Property Scout** (Applied Generative AI Bootcamp Capstone), synthesizing [00-overview-and-scope.md](00-overview-and-scope.md), [01-system-architecture.md](01-system-architecture.md), [02-data-and-mcp-spec.md](02-data-and-mcp-spec.md), [03-rag-and-grounding-spec.md](03-rag-and-grounding-spec.md), [04-voice-and-agent-spec.md](04-voice-and-agent-spec.md), [05-companion-ui-and-n8n-spec.md](05-companion-ui-and-n8n-spec.md), [06-evals-and-testing-spec.md](06-evals-and-testing-spec.md), and [07-implementation-plan.md](07-implementation-plan.md).

---

## 1. Objective & Scope Constraints

Build a voice-first AI property scout for **Bengaluru** that collects spoken preferences, shortlists real available listings, explains shortlist decisions with grounded neighborhood data, supports delta-only voice refinements, books a site-visit slot, and emails a compiled PDF shortlist via n8n.

### Hard Scope Boundaries
- **One City**: Bengaluru only.
- **Dataset Cap**: Maximum **15 listings**, scraped and cleaned from `https://bengaluru.rent/`. Only pins marked as **currently available** are included; resident transparency-only pins marked `"Not for rent"` are excluded.
- **Neighborhood Cap**: Maximum **3 neighborhoods** with curated guide data (e.g., Koramangala, Indiranagar, HSR Layout).
- **Zero PII**: Owner/agent names, phone numbers, emails, and flat numbers are stripped before touching the dataset, UI, LLM prompts, or logs.
- **Non-Goals**: No multi-city support, no live crawling per query, no custom MCP server from scratch, no payment/legal lease workflows.

---

## 2. System Architecture

The system uses a **FastAPI Orchestration Backend** coordinating:
1. **Companion UI (React + TypeScript)**: Microphone capture (`MediaRecorder`), live STT transcript, Shortlist Cards, Neighborhood Snapshot panel, Sources/References panel, and Visit-Confirmation panel.
2. **Speech-to-Text**: `POST /api/transcribe` via Whisper API (`whisper-1`) or Deepgram Nova-2.
3. **Agent Orchestrator**: Explicit `SessionState` machine (`PREFERENCE_COLLECTION -> CONFIRMATION -> SHORTLIST_ACTIVE -> BOOKED`) with deterministic Python filtering/delta-editing and LLM-based slot extraction/synthesis.
4. **OpenStreetMap MCP Client**: Official `mcp` Python SDK wired to `github.com/jagan-shanmugam/open-streetmap-mcp` over `stdio`/SSE for nearby metro stations, bus stops, and daily-life POIs, with response caching and zero-PII call logging.
5. **Neighborhood RAG Store**: ChromaDB/FAISS index over ≤3 neighborhood guides (Wikipedia/open sources) with `chunk_id`, `source_title`, `section_heading`, and `source_url` metadata.
6. **n8n Automation**: Webhook (`POST /webhook/property-scout-shortlist`) compiling the shortlist + booking into a PDF and emailing it to the user.

### Graceful Degradation
- **OSM MCP failure**: Mark `osm_snapshot.status = "unavailable"`, notify user, never fabricate distances.
- **Missing RAG data**: Explicitly state `"I don't have verified source data on [topic]"` rather than using LLM general knowledge.
- **Zero matching listings**: Return empty shortlist with exact drop reasons and suggest relaxing the tightest constraint.
- **n8n failure**: Keep booking confirmed in UI and show retryable delivery warning.

---

## 3. Core Capabilities & Agent Behavior

1. **Voice-Based Preference Collection**:
   - Extracts `neighborhoods`, `bhk`, `max_rent_inr`, `commute_point`, `max_metro_walk_min`, `must_haves`, and `nice_to_haves`.
   - Asks clarifying questions only when required, capped at **max 5 questions**.
   - Confirms constraints with the user before generating the initial shortlist.
2. **Voice-Based Shortlist Refinement (Delta-Only Invariant)**:
   - Supports commands such as `"Drop anything above 40k"`, `"Only show me places within 15 minutes of a metro station"`, `"I need something pet-friendly"`, and `"Add one more option with a balcony"`.
   - **Only the affected subset of the shortlist changes**; unaffected listings retain their `listing_id`, `osm_snapshot`, and `rag_citations`.
3. **Grounded Explanation & Reasoning**:
   - Answers `"Why did you pick this one?"`, `"Is the commute from here realistic?"`, and `"What's this area actually like to live in?"` using only dataset attributes, OSM MCP distances, and RAG chunks with UI citations.
4. **Voice-Based Site-Visit Booking & n8n Email**:
   - Validates `listing_id` in active shortlist, records slot, generates confirmation code (`PS-XXXX-XXXX`), displays in Visit-Confirmation panel, and triggers n8n PDF+Email webhook.

---

## 4. AI Evaluations (Runnable Checks)

1. **Feasibility Eval**: Verifies 100% adherence to `max_rent_inr`, `bhk`, `must_haves`, and internal consistency between spoken commute claims and `osm_snapshot`.
2. **Edit Correctness Eval**: Verifies exact set-difference invariants (`kept`, `removed`, `added`) across multi-turn delta-edit transcripts.
3. **Grounding & Hallucination Eval**: Verifies 100% dataset existence & `"available"` status, 0 PII leaks, ≥95% RAG citation faithfulness, and 100% explicit uncertainty on missing-data probes.

---

## Detailed Implementation Plan

### Phase 1: Data Collection, Cleaning & RAG Ingestion
- Implement `scripts/scrape_listings.py` to collect ≤15 active listings from `bengaluru.rent` into gitignored `data/raw/`.
- Implement `scripts/clean_listings.py` to exclude `"Not for rent"` pins, strip all PII, run regex PII assertions, and output `data/listings_cleaned.json`.
- Curate ≤3 neighborhood guides into `data/neighborhood_guides/` and run `scripts/ingest_rag.py` to populate the vector index with citation metadata.

### Phase 2: Backend Orchestrator & OpenStreetMap MCP Wiring
- Implement `backend/mcp_client.py` connecting to `open-streetmap-mcp` via `mcp` Python SDK (`list_tools()`, cached POI/metro queries, call logging).
- Implement `backend/rag_retriever.py` for neighborhood-filtered retrieval + citation mapping.
- Implement `backend/models.py` (`SessionState`, `Listing`, `Booking`, `Diff`) and `backend/orchestrator.py` (intent router, ≤5 clarifying question budget, confirmation gate, deterministic delta-edit engine, grounded explanation synthesizer, booking handler).
- Expose FastAPI endpoints (`/api/session`, `/api/transcribe`, `/api/chat`, `/api/book`, `/api/health`) in `backend/app.py`.

### Phase 3: Companion UI (5 Mandatory Panels)
- Build `frontend/src/App.tsx` with `VoiceRecorder.tsx` (mic + live transcript), `ShortlistCards.tsx` (with delta badges), `NeighborhoodPanel.tsx` (OSM + RAG snapshot), `SourcesPanel.tsx` (clickable citations + MCP indicator), and `BookingPanel.tsx` (slot + confirmation code + PDF email status).

### Phase 4: n8n Workflow Automation
- Configure n8n Webhook -> HTML Builder -> HTML-to-PDF -> Email (SMTP/Gmail) -> Respond to Webhook; export to `n8n/shortlist_pdf_email_workflow.json`.
- Wire `backend/n8n_client.py` to invoke the webhook on booking confirmation or explicit email request.

### Phase 5: Runnable AI Evaluation Suite
- Author `evals/fixtures/sample_transcripts.json` (≥5 multi-turn transcripts including delta edits, commute probes, missing-data probes, and zero-match relaxation).
- Implement `evals/eval_feasibility.py`, `evals/eval_edit_correctness.py`, `evals/eval_grounding.py`, and `evals/run_all.py`; run and iterate until all pass thresholds are met.

### Phase 6: Deployment, Documentation & Demo
- Deploy backend + MCP + RAG (Render/Railway/Fly.io) and frontend (Vercel) over HTTPS.
- Complete `README.md` with architecture diagram, setup, MCP integration steps, dataset cleaning process, and eval commands.
- Record 5-minute demo video covering voice preference collection, delta shortlist edit, `"Why this one?"` explanation, Sources view, live OSM MCP call, runnable eval, and n8n PDF email.
