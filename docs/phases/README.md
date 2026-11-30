# Development & Productionizing Phases — The Property Scout

Each phase file in `docs/phases/` is a self-contained, zero-decision execution guide for one dev cycle. Complete each phase's **Verification & Exit Criteria** before moving to the next phase.

---

## Locked Technology Stack (Zero-Decision Baseline)

| Layer | Locked Choice | Notes |
| :--- | :--- | :--- |
| **Language & Runtime** | Python 3.11+ (Backend), Node.js 20+ (Frontend) | — |
| **Backend Framework** | FastAPI + Uvicorn | Async API + `BackgroundTasks` |
| **LLM** | OpenAI `gpt-4o-mini` | Structured JSON outputs + intent/slot parsing + grounded synthesis |
| **Speech-to-Text (STT)** | OpenAI Whisper API (`whisper-1`) | Server-side via `POST /api/transcribe` (max 5 MB / 60s) |
| **Neighborhood RAG** | In-memory pre-chunked JSON + `rank_bm25` | Loaded at startup for ≤3 guides; zero vector DB / ephemeral disk issues |
| **MCP Integration** | `mcp` Python SDK -> `open-streetmap-mcp` (`stdio` subprocess) | Guarded by `asyncio.Lock`, 5s timeout, startup pre-warm + SQLite cache |
| **State & Cache Store** | SQLite (`data/app_state.db`) | Stores `SessionState` (24h TTL) and OSM MCP cache |
| **Frontend** | Vite + React + TypeScript + Tailwind CSS | 5-panel Companion UI (`VITE_API_URL` env var) |
| **Workflow Automation** | n8n (Webhook -> HTML-escaped Code Node -> PDF -> SMTP) | Dispatched asynchronously via FastAPI `BackgroundTasks` |
| **Testing & Evals** | `pytest` | Single runner for unit, integration, and all 3 AI evals (`pytest evals/`) |
| **Deployment** | Backend + `open-streetmap-mcp` Docker container on **Render**; Frontend on **Vercel** | HTTPS required for browser microphone (`getUserMedia`) |

---

## Phase Index

| Phase | Guide | Primary Deliverable |
| :---: | :--- | :--- |
| **1** | [phase-1-data-and-rag.md](phase-1-data-and-rag.md) | Cleaned ≤15 listings JSON, PII scrubber, ≤3 pre-chunked neighborhood guides |
| **2** | [phase-2-backend-mcp-orchestrator.md](phase-2-backend-mcp-orchestrator.md) | FastAPI app, SQLite state/cache, OSM MCP client, BM25 RAG, deterministic orchestrator |
| **3** | [phase-3-companion-ui-and-voice.md](phase-3-companion-ui-and-voice.md) | 5-panel Vite+React Companion UI + Whisper voice capture |
| **4** | [phase-4-n8n-automation.md](phase-4-n8n-automation.md) | n8n PDF+Email workflow JSON + authenticated async webhook client |
| **5** | [phase-5-ai-evals.md](phase-5-ai-evals.md) | `pytest evals/` suite (Feasibility, Edit Correctness, Grounding) + 5 sample transcripts |
| **6** | [phase-6-productionizing-and-demo.md](phase-6-productionizing-and-demo.md) | Docker, Render/Vercel deploy, security/quota hardening, `README.md`, 5-min demo |

---

## Shared Environment Variables (`.env.example`)

```env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
OPENAI_STT_MODEL=whisper-1
SQLITE_DB_PATH=data/app_state.db
OSM_MCP_COMMAND=npx
OSM_MCP_ARGS=-y @jagan-shanmugam/open-streetmap-mcp
N8N_WEBHOOK_URL=https://your-n8n-instance/webhook/property-scout-shortlist
N8N_WEBHOOK_SECRET=replace-with-32-char-random-secret
CORS_ORIGINS=http://localhost:5173,https://your-app.vercel.app
```
