# Property Scout — Voice-First AI Rental Assistant (Bengaluru)

A voice-first AI property scout for Bengaluru rentals that collects preferences conversationally, shortlists real cleaned listings from `bengaluru.rent`, grounds every transit, amenity, and neighborhood claim in **OpenStreetMap MCP** and **BM25 RAG** sources with citations, supports delta voice refinements, books site visits (with **Owner Portal** management), and triggers an **n8n** workflow to compile and email a PDF shortlist.

---

## 1. Architecture & Tech Stack

```
Browser (React + Vite + @assistant-ui/react)
  ├── Renter Scout: Single-Mic VAD (120Hz High-Pass + 1.2s Pause Auto-Send)
  ├── Owner Portal: Live Inventory Toggle, Zero-PII Add Listing, Booking Queue
  │
  ▼  /api/* (Vite proxy in dev, VITE_API_URL in prod)
FastAPI Backend (backend/app.py)
  ├── STT (/api/transcribe): Deepgram nova-2 → Groq whisper-large-v3 → local faster-whisper
  ├── TTS (/api/tts): Smallest AI Waves lightning_v3.1_pro (meher) → edge-tts (en-IN-NeerjaNeural) → Web Speech
  ├── Orchestrator (backend/orchestrator.py): Groq LLM (qwen/qwen3.8-27b) + deterministic state machine
  ├── MCP Client (backend/mcp_client.py): OpenStreetMap MCP (osm-mcp-server) over stdio (parallel asyncio.gather)
  ├── RAG Retriever (backend/rag_retriever.py): BM25 over curated Bengaluru guide chunks
  ├── Storage (backend/storage.py): SQLite (sessions, osm_cache, bookings, owner_listings)
  └── Automation (backend/n8n_client.py): Async webhook dispatch to n8n PDF + Email workflow
```

### Scope Constraints
- **City:** Bengaluru (1 city)
- **Active Listings:** Max **15** listings (`data/listings_cleaned.json` + Owner Portal additions)
- **Neighborhoods:** **3** covered areas (`Koramangala`, `Indiranagar`, `HSR Layout`) with verified guide chunks
- **Zero PII:** Enforced at scrape/clean time and on Owner Portal submissions (`assert_no_pii`)

---

## 2. OpenStreetMap MCP Integration

The system integrates [`osm-mcp-server`](https://github.com/jagan-shanmugam/open-streetmap-mcp) directly in the orchestration layer via [backend/mcp_client.py](backend/mcp_client.py):

- **Transport:** Launches `osm-mcp-server` as a `stdio` MCP subprocess (`OSM_MCP_COMMAND` / `OSM_MCP_ARGS`).
- **Queries:** For each shortlisted listing's `(latitude, longitude)`, queries nearby transit stops (nearest Namma Metro station, distance in meters, estimated walk minutes) and amenities within 500m.
- **Concurrency & Caching:** Shortlist snapshots are fetched concurrently with `asyncio.gather` and cached in SQLite (`osm_cache`) to minimize latency.
- **Graceful Degradation:** If the MCP server times out or is unavailable, `OSMSnapshot.status` is marked `"unavailable"` and the assistant explicitly states uncertainty rather than guessing.

---

## 3. Dataset Collection & Cleaning

Listings in [data/listings_cleaned.json](data/listings_cleaned.json) were sourced from `https://bengaluru.rent/` and cleaned with [scripts/clean_listings.py](scripts/clean_listings.py):

1. **Active Availability Filter:** Transparency-only pins marked `"Not for rent"` are excluded; only currently available pins enter the working set.
2. **Zero-PII Enforcement:** `assert_no_pii()` strips and asserts against owner/agent names, phone numbers, email addresses, and flat/door numbers before data touches the dataset, UI, or logs.
3. **RAG Grounding:** Neighborhood safety, transit, and livability notes are stored in [data/neighborhood_guides/guides_chunks.json](data/neighborhood_guides/guides_chunks.json) and retrieved via BM25 with `[chunk_id]` citations.

---

## 4. Local Setup

### Prerequisites
- Python 3.11+
- Node.js 18+

### Backend
```bash
pip install -r requirements.txt
cp .env.example .env
# Add your GROQ_API_KEY (and optional DEEPGRAM_API_KEY / SMALLEST_AI_API_KEY / N8N_WEBHOOK_URL)
uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

Open `http://localhost:5173` in Chrome/Edge.

---

## 5. Running Tests & AI Evaluations

The evaluation suite implements all three required checks:
1. **Feasibility Eval** ([evals/eval_feasibility.py](evals/eval_feasibility.py)) — budget, BHK, must-haves, and OSM commute consistency.
2. **Edit Correctness Eval** ([evals/eval_edit_correctness.py](evals/eval_edit_correctness.py)) — delta voice edits only modify intended items.
3. **Grounding & Hallucination Eval** ([evals/eval_grounding.py](evals/eval_grounding.py)) — listings map to available records, zero PII, RAG citations present, and uncertainty stated when data is missing.

Run all unit tests and AI evaluations:
```bash
pytest tests/ evals/ -v
```

Sample conversation transcripts used by the evals are in [evals/fixtures/sample_transcripts.json](evals/fixtures/sample_transcripts.json).

---

## 6. n8n Shortlist PDF & Email Workflow

Import [n8n/shortlist_pdf_email_workflow.json](n8n/shortlist_pdf_email_workflow.json) into your n8n instance and set `N8N_WEBHOOK_URL` and `N8N_WEBHOOK_SECRET` in `.env`. When a user confirms a site-visit booking with an optional email address, `backend/app.py` dispatches the shortlist, OSM transit notes, and RAG citations asynchronously without persisting the email in `SessionState` or logs.
