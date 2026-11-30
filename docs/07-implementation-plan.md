# 07 — Detailed Implementation Plan & Delivery Checklist

## 1. Repository Structure

```text
property-scout/
├── README.md                         # Architecture, setup, MCP wiring, evals guide
├── .gitignore                        # Excludes data/raw/, .env, __pycache__, node_modules
├── data/
│   ├── listings_cleaned.json         # <=15 available, PII-free listings (3 neighborhoods)
│   └── neighborhood_guides/          # Curated Wikipedia / open-source markdown/txt guides (<=3)
├── scripts/
│   ├── scrape_listings.py            # Scrapes bengaluru.rent -> data/raw/ (gitignored)
│   ├── clean_listings.py             # Filters "Not for rent", strips PII, validates schema
│   └── ingest_rag.py                 # Chunks guides + builds ChromaDB/FAISS index
├── backend/
│   ├── app.py                        # FastAPI entrypoint (/session, /transcribe, /chat, /book, /health)
│   ├── models.py                     # Pydantic schemas (SessionState, Listing, Booking, Diff)
│   ├── orchestrator.py               # Intent router, delta shortlist engine, explanation synthesis
│   ├── mcp_client.py                 # OpenStreetMap MCP client (stdio/SSE + response cache)
│   ├── rag_retriever.py              # Filtered vector retrieval + citation mapper
│   └── n8n_client.py                 # Webhook client for PDF + email workflow
├── frontend/
│   ├── package.json
│   └── src/
│       ├── App.tsx                   # 5-panel Companion UI layout
│       ├── components/
│       │   ├── VoiceRecorder.tsx     # Mic button + live transcript
│       │   ├── ShortlistCards.tsx    # Cards + delta badges
│       │   ├── NeighborhoodPanel.tsx # OSM snapshot + RAG notes
│       │   ├── SourcesPanel.tsx      # Citations + MCP call indicator
│       │   └── BookingPanel.tsx      # Slot + confirmation code + email status
├── n8n/
│   └── shortlist_pdf_email_workflow.json
└── evals/
    ├── fixtures/sample_transcripts.json
    ├── eval_feasibility.py
    ├── eval_edit_correctness.py
    ├── eval_grounding.py
    └── run_all.py
```

---

## 2. Phased Implementation Plan

### Phase 1: Data Collection, Cleaning & RAG Ingestion
- Scrape up to 15 currently available listings across 3 Bengaluru neighborhoods from `bengaluru.rent`.
- Run `clean_listings.py` to exclude `"Not for rent"` pins, strip all PII, and assert regex PII checks pass.
- Curate 3 neighborhood guides from Wikipedia/open sources and run `ingest_rag.py` to build the local vector index with `chunk_id` and `source_url` metadata.
- **Exit Criteria**: `listings_cleaned.json` has `<=15` records, `0` PII matches, `100%` `availability_status == "available"`; RAG query returns chunks with valid `source_url`.

### Phase 2: OpenStreetMap MCP & Backend Orchestrator
- Install and wire `jagan-shanmugam/open-streetmap-mcp` in `backend/mcp_client.py` using the `mcp` Python SDK; verify `list_tools()` and live POI/metro queries for all 15 listing coordinates.
- Implement `orchestrator.py` with `SessionState`, clarifying question cap (`<=5`), pre-shortlist confirmation gate, deterministic delta-only shortlist refinement, grounded explanation synthesis, and voice booking.
- **Exit Criteria**: Multi-turn API tests confirm delta edits preserve unaffected listings and MCP calls populate `osm_snapshot` with real distances.

### Phase 3: Companion UI & Voice Integration
- Build the 5-panel React Companion UI (`VoiceRecorder`, `ShortlistCards`, `NeighborhoodPanel`, `SourcesPanel`, `BookingPanel`).
- Wire `POST /api/transcribe` (Whisper/Deepgram) for live transcript display and optional TTS playback.
- **Exit Criteria**: End-to-end voice turn updates live transcript, shortlist cards, neighborhood snapshot, and citations in the browser.

### Phase 4: n8n Workflow Automation
- Build and test the n8n Webhook -> HTML -> PDF -> Email workflow; export JSON to `n8n/shortlist_pdf_email_workflow.json`.
- Wire `backend/n8n_client.py` to trigger on confirmed booking / email request.
- **Exit Criteria**: Confirming a booking in UI delivers a formatted, PII-free shortlist PDF to a test email address.

### Phase 5: AI Evaluation Suite & Iteration
- Implement `eval_feasibility.py`, `eval_edit_correctness.py`, `eval_grounding.py`, and `run_all.py` against `sample_transcripts.json`.
- Run evals, inspect failures, refine prompts/filters, and document iteration findings in `README.md`.
- **Exit Criteria**: All 3 evals pass thresholds (`100%` feasibility, `100%` edit correctness, `100%` dataset/PII/uncertainty, `≥95%` citation faithfulness).

### Phase 6: Deployment & Demo Recording
- Deploy backend + OSM MCP + RAG index (Render/Railway/Fly.io) and frontend (Vercel) with HTTPS enabled for microphone access.
- Record the 5-minute demo video covering: voice preference collection, voice shortlist edit, `"Why this one?"` explanation, Sources view, live OSM MCP call, runnable eval execution, and booking + n8n PDF email.
- **Exit Criteria**: Public URL live, Git repo complete, demo video recorded and verified.
