# Property Scout — Voice-First AI Rental Assistant (Bengaluru)

A voice-first AI property scout for Bengaluru rentals that collects preferences conversationally, shortlists real cleaned listings from `bengaluru.rent`, grounds every transit, amenity, and neighborhood claim in **OpenStreetMap MCP** and **BM25 RAG** sources with citations, supports delta voice refinements, books site visits, and triggers an **n8n** workflow to compile and email a PDF shortlist.

---

## 1. Architecture & Tech Stack

```
Browser (React + Vite + @assistant-ui/react)
  ├── Renter Scout: Single-Mic VAD (120Hz High-Pass + 1.2s Pause Auto-Send)
  ├── Voice orb UI: idle/listening/thinking/speaking states driven by live mic and reply audio levels
  │
  ▼  /api/* (Vite proxy in dev, VITE_API_URL in prod)
FastAPI Backend (backend/app.py)
  ├── STT (/api/transcribe): NVIDIA Parakeet tdt-0.6b (word-boosted area names) → Deepgram nova-2 → Groq whisper-large-v3 → local faster-whisper
  ├── TTS (/api/tts): edge-tts en-IN-NeerjaNeural (default) → NVIDIA Magpie multilingual → Smallest AI Waves → Web Speech; TTS_PROVIDER=magpie puts Magpie first
  ├── Agent (backend/agent.py): tool-calling LLM loop (reasoning on) over app tools + OpenStreetMap MCP tools; backend/orchestrator.py holds the data rules the tools enforce
  ├── MCP Client (backend/mcp_client.py): OpenStreetMap MCP (osm-mcp-server) over stdio (parallel asyncio.gather)
  ├── RAG Retriever (backend/rag_retriever.py): hybrid semantic (NVIDIA nemotron-3.5-embed-1b, sentence windows) + BM25 over Bengaluru guide chunks
  ├── Storage (backend/storage.py): SQLite (sessions, osm_cache, bookings, owner_listings)
  └── Automation (backend/n8n_client.py): Async webhook dispatch to n8n PDF + Email workflow
```

### Scope Constraints
- **City:** Bengaluru (1 city)
- **Active Listings:** Max **15** listings (`data/listings_cleaned.json`)
- **Neighborhoods:** **3** covered areas (`Koramangala`, `Indiranagar`, `HSR Layout`) with verified guide chunks
- **Zero PII:** Enforced at scrape/clean time and on generated guide content (`assert_no_pii`)

---

### Agent
Each turn the LLM reasons and calls tools until it can answer (up to `AGENT_MAX_STEPS`, default 6).
- **App tools:** `list_neighborhoods`, `update_preferences`, `search_listings`, `create_shortlist` (OSM snapshots +
  guide citations), `refine_shortlist` (delta-only edits), `get_listing_details`, `search_neighborhood_guide`,
  `book_site_visit`.
- **MCP tools (passed through with the OSM server's own schemas):** `osm_geocode_address`,
  `osm_get_route_directions`, `osm_find_nearby_places` (`AGENT_MCP_TOOLS`). `analyze_commute` is excluded because
  its Nominatim reverse-geocoding often returns 503.
- **Grounding:** tools are the only source of facts; the reply's `[chunk_id]` citations must be chunks retrieved
  this turn or on the shortlist, others are removed.
- **Thinking:** `AGENT_THINKING=true` (default) sends `enable_thinking` to the model; turn off for lower latency.
- `mcp_trace` lists every LLM step (`llm:<model>`), app tool (`tool:<name>`) and MCP call (`mcp:<name>`).
- The rule-based path in `orchestrator.handle_turn` is used only when no LLM is configured and
  `LLM_REQUIRED=false` (offline tests).

### Semantic RAG
- **Embeddings:** `RAG_EMBED_MODEL` (default `nvidia/nemotron-3.5-embed-1b`) via NVIDIA's `/v1/embeddings` with
  `input_type` passage/query, using `NVIDIA_API_KEY`.
- **Small-to-big:** every chunk is embedded whole and as overlapping two-sentence windows; a chunk's relevance is
  its best window, and citations still point at the whole chunk. One sentence about pubs in a paragraph about
  theatres can now match "places to eat and drink".
- **Hybrid score:** `RAG_SEMANTIC_WEIGHT` (0.75) × cosine + 0.25 × normalized BM25, filtered to the neighborhood.
  Chunks below `RAG_MIN_SIMILARITY` (0.09) are dropped so unrelated topics return nothing; the agent reads the
  full text of the rest and states only what it supports.
- **Cache:** chunk embeddings are cached by content hash in `RAG_CACHE_DIR` (default
  `~/.cache/property-scout/rag`) and warmed at startup; query embeddings are cached in memory.
- **Fallback:** BM25 only if embeddings are unavailable (`/api/health` reports `rag_mode`). Tests run BM25-only
  (`RAG_EMBEDDINGS=off` in `conftest.py`).

### Neighborhood guide content
`data/neighborhood_guides/guides_chunks.json` holds 49 chunks: 19 hand-curated Wikipedia chunks plus chunks built by
[scripts/build_guides.py](scripts/build_guides.py) from openly licensed sources:
- **Wikivoyage** Bangalore district guides (CC BY-SA 4.0): paragraphs mentioning each area or its landmarks,
  grouped by section (Eat, Drink, Get around, See, Do, Buy, Learn); phone numbers, emails and links removed.
- **OpenStreetMap** via the app's MCP server (ODbL): counts and example names of schools, hospitals, food places,
  parks, gyms and police stations within 1.5 km of each area's centre, and metro stations within 3 km.

Each generated chunk records `source_url`, `license`, `retrieved_at` and `generated_by`; re-running replaces only
generated chunks. Run `python -m scripts.build_guides` (add `--no-osm` to skip the slow OpenStreetMap queries).
Embeddings are rebuilt automatically on the next backend start.

### LLM is required (no keyword-rule fallback)
Every chat turn is understood by the LLM. If it is rate-limited, the backend waits for the provider's
`Retry-After` up to `LLM_MAX_WAIT_SEC` (default 20 s); after that `/api/chat` returns **503** with
`detail.code` = `rate_limited` | `unreachable` | `bad_output` | `not_configured` and a `Retry-After`
header, and the turn is not applied. The UI shows "Model busy, retrying…" and retries once automatically.
Each response's `mcp_trace` contains `llm:<model>` (and `llm:<model>:explain`) entries for the LLM calls
made. `GET /api/health` reports `llm_model` and `llm_required`. Test suites set `LLM_REQUIRED=false`
(root `conftest.py`) so they can run offline.

---

### Voice (NVIDIA build.nvidia.com)
Uses `NVIDIA_API_KEY` over Riva gRPC (`nvidia-riva-client`, `grpc.nvcf.nvidia.com:443`).
- **STT:** `parakeet-tdt-0.6b`, `NVIDIA_ASR_LANGUAGE=en-GB` (the hosted model rejects en-US), boosted words
  `NVIDIA_ASR_BOOST_WORDS` (default Koramangala, Indiranagar, HSR, HSR Layout, BHK) at `NVIDIA_ASR_BOOST_SCORE=3`.
  Scores of 8+ made the model invent repeated words in testing.
- **TTS:** `magpie-tts-multilingual`, `NVIDIA_TTS_VOICE` (default `Magpie-Multilingual.EN-US.Aria`; `HI-IN.*`
  voices also exist). Neerja (edge-tts, Indian English) is the default voice; set `TTS_PROVIDER=magpie` to
  use Magpie first. Users can switch voices in the app's voice picker (stored in the browser).
- Function IDs default to the public build.nvidia.com endpoints (`NVIDIA_ASR_FUNCTION_ID`, `NVIDIA_TTS_FUNCTION_ID`).
- `/api/transcribe` returns `provider`; `/api/tts` sets an `X-TTS-Provider` header.

---

## 2. OpenStreetMap MCP Integration

The system integrates [`osm-mcp-server`](https://github.com/jagan-shanmugam/open-streetmap-mcp) directly in the orchestration layer via [backend/mcp_client.py](backend/mcp_client.py):

- **Transport:** Launches `osm-mcp-server` as a `stdio` MCP subprocess via [backend/osm_mcp_launcher.py](backend/osm_mcp_launcher.py) (`OSM_MCP_COMMAND=<venv python>`, `OSM_MCP_ARGS=-m backend.osm_mcp_launcher`). The launcher gives Overpass requests a `User-Agent` (overpass-api.de rejects aiohttp's default with HTTP 406) and retries on 429/502/503/504.
- **Queries:** For each listing, two `find_nearby_places` calls: `railway` stations within 2.5 km (filtered to Namma Metro; distance computed from the OSM coordinates, walk time at 80 m/min straight-line) and `amenity`/`shop`/`leisure` within 500 m.
- **Caching:** The public Overpass API often takes 20–40 s per query, so snapshots are cached per listing in SQLite (`osm_cache`, 7-day TTL, `OSM_CACHE_TTL_SECONDS`) and pre-warmed in the background at startup and when an owner adds a listing. At most `OSM_MAX_CONCURRENT` (default 2) Overpass queries run at once.
- **Graceful Degradation:** A cache miss during a conversation waits at most `OSM_LIVE_TIMEOUT_SEC` (default 6 s); the fetch keeps running and fills the cache. Until then `OSMSnapshot.status` is `"unavailable"` and the assistant states uncertainty rather than guessing.

---

## 3. Dataset Collection & Cleaning

Listings in [data/listings_cleaned.json](data/listings_cleaned.json) were sourced from `https://bengaluru.rent/` and cleaned with [scripts/clean_listings.py](scripts/clean_listings.py):

1. **Active Availability Filter:** Transparency-only pins marked `"Not for rent"` are excluded; only currently available pins enter the working set.
2. **Zero-PII Enforcement:** `assert_no_pii()` strips and asserts against owner/agent names, phone numbers, email addresses, and flat/door numbers before data touches the dataset, UI, or logs.
3. **RAG Grounding:** Neighborhood notes are stored in [data/neighborhood_guides/guides_chunks.json](data/neighborhood_guides/guides_chunks.json) and retrieved by hybrid search (semantic embeddings + BM25) with `[chunk_id]` citations.

---

## 4. Local Setup

### Prerequisites
- Python 3.13+ (required by `osm-mcp-server`)
- Node.js 18+

### Backend
```bash
pip install -r requirements.txt
cp .env.example .env
# LLM (required): OPENAI_BASE_URL, OPENAI_MODEL and the provider key (NVIDIA_API_KEY, GROQ_API_KEY,
#   OPENAI_API_KEY, or LLM_API_KEY to override). Optional LLM_EXTRA_BODY (JSON), e.g. for NVIDIA:
#   LLM_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}
# Speech-to-text also uses GROQ_API_KEY (whisper-large-v3). Optional: DEEPGRAM_API_KEY / SMALLEST_AI_API_KEY / N8N_WEBHOOK_URL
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
