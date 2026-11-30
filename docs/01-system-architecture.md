# 01 — End-to-End System Architecture

## 1. High-Level Architecture

The system follows a modular **Orchestration-Centric Agent Architecture** with strict separation between:
1. **Voice & Companion UI (Frontend)** — Captures audio, renders live STT transcript, shortlist cards, neighborhood snapshots, citations, and booking confirmation.
2. **Orchestration & Agent Layer (Backend)** — Manages conversation state, intent classification, preference extraction, delta-only shortlist editing, tool calling, and grounded response synthesis.
3. **External Grounding & Data Layer** —
   - **Cleaned Listings Store** (JSON/SQLite, ≤15 verified listings from `bengaluru.rent`).
   - **OpenStreetMap MCP Client** (`open-streetmap-mcp` wired via stdio/SSE).
   - **Neighborhood RAG Store** (Vector/Hybrid index over ≤3 neighborhood guides with source metadata).
4. **Automation & Delivery Layer** — **n8n Webhook Workflow** that compiles the confirmed shortlist into a PDF and emails it to the user.
5. **Evaluation Harness** — Offline/online runnable checks for Feasibility, Edit Correctness, and Grounding/Hallucination.

```mermaid
flowchart LR
    U["User (Voice / UI)"] -->|"Audio / Mic"| STT["Speech-to-Text (STT)"]
    STT -->|"Transcript"| UI["Companion UI"]
    UI -->|"POST /api/turn"| ORCH["Agent Orchestrator (LLM + State Machine)"]

    ORCH -->|"Filter / Delta Edit"| DS["Cleaned Listings Store (<=15)"]
    ORCH -->|"MCP Tool Call"| OSM["OpenStreetMap MCP Server"]
    ORCH -->|"Retrieve + Cite"| RAG["Neighborhood RAG Index (<=3 areas)"]
    ORCH -->|"Book Slot"| BOOK["Booking Service"]
    ORCH -->|"Webhook POST"| N8N["n8n Workflow (PDF + Email)"]

    ORCH -->|"Structured Response + Citations"| UI
    UI -->|"Optional TTS"| U
    EVAL["AI Eval Suite"] -.->|"Trace & Output Checks"| ORCH
```

---

## 2. Technology Stack

| Layer | Recommended Choice | Alternatives | Rationale |
| :--- | :--- | :--- | :--- |
| **Frontend (Companion UI)** | Next.js (React + TypeScript) or Vite + React | Streamlit / Gradio | React gives full control over live transcript, delta-diff animations, and clean panel layout |
| **Speech-to-Text (STT)** | OpenAI Whisper API (`whisper-1`) or Deepgram Nova-2 | Web Speech API (fallback) | Server-side Whisper/Deepgram works reliably across browsers with consistent accuracy for Indian English accents |
| **Text-to-Speech (TTS)** | OpenAI `tts-1` or Browser `speechSynthesis` | ElevenLabs | Keeps latency low and cost minimal; UI always displays text + citations |
| **Backend & Orchestrator** | Python 3.11+ with FastAPI | Node.js / Express | Native Python MCP SDK (`mcp`), strong data/eval ecosystem, clean async support |
| **LLM API** | OpenAI (`gpt-4o` / `gpt-4o-mini`) or Anthropic (`claude-3-5-sonnet`) | Gemini 2.5 Flash | Reliable structured JSON outputs and parallel tool calling |
| **MCP Integration** | Official `mcp` Python SDK connecting to `open-streetmap-mcp` | TypeScript MCP SDK | Direct stdio/SSE subprocess wiring in orchestration layer |
| **RAG Store** | ChromaDB or FAISS + `sentence-transformers` / OpenAI embeddings | Qdrant / pgvector | Zero-infra local persistence for ≤3 neighborhood guides; deterministic chunk IDs for citations |
| **Workflow Automation** | n8n (Cloud or self-hosted Docker) | — | Required by spec for PDF compilation + email delivery |
| **Deployment** | Frontend: Vercel; Backend: Render / Railway / Fly.io; n8n: n8n Cloud / Railway | Single Docker Compose on Railway/Render | Public HTTPS URL required for mic access (`getUserMedia`) and demo |

---

## 3. Core Request Lifecycle (Per Voice Turn)

```mermaid
sequenceDiagram
    participant User
    participant UI as Companion UI
    participant API as FastAPI Backend
    participant STT as Whisper STT
    participant Orch as Agent Orchestrator
    participant MCP as OpenStreetMap MCP
    participant RAG as Neighborhood RAG

    User->>UI: Holds Mic & Speaks
    UI->>API: POST /api/transcribe (audio blob)
    API->>STT: Transcribe audio
    STT-->>API: Transcript text
    API-->>UI: Return live transcript

    UI->>API: POST /api/chat (session_id, transcript)
    API->>Orch: Load SessionState & route intent
    alt Intent = COLLECT_PREFS
        Orch-->>API: Clarifying question (<=5 total) OR Constraint confirmation
    else Intent = GENERATE_SHORTLIST
        Orch->>MCP: Query nearby metro/amenities per candidate
        Orch->>RAG: Retrieve neighborhood notes + citations
        Orch-->>API: Shortlist + Snapshots + Sources
    else Intent = REFINE_SHORTLIST
        Orch->>Orch: Apply surgical delta on active shortlist
        Orch->>MCP: Query OSM only for newly added/filtered items
        Orch-->>API: Updated Shortlist (unchanged items preserved)
    else Intent = EXPLAIN
        Orch->>RAG: Fetch cited neighborhood evidence
        Orch->>MCP: Fetch exact transit/POI distances
        Orch-->>API: Grounded explanation + citation IDs
    else Intent = BOOK_VISIT
        Orch-->>API: Booking slot + confirmation code + optional n8n trigger
    end
    API-->>UI: JSON State Update + Spoken Summary
```

---

## 4. Session State Contract

Every conversation maintains an explicit, serializable `SessionState` object so edits, explanations, and evaluations are deterministic and auditable:

```json
{
  "session_id": "uuid-v4",
  "phase": "PREFERENCE_COLLECTION | CONFIRMATION | SHORTLIST_ACTIVE | BOOKED",
  "clarifying_questions_asked": 0,
  "preferences": {
    "neighborhoods": ["Koramangala"],
    "bhk": 2,
    "max_rent_inr": 35000,
    "commute_point": "Indiranagar Metro Station",
    "max_metro_walk_min": 15,
    "must_haves": ["parking"],
    "nice_to_haves": []
  },
  "shortlist": [
    {
      "listing_id": "blr-004",
      "rank": 1,
      "match_reasons": ["Within 35k budget (34,000)", "Covered parking included"],
      "osm_snapshot": {
        "nearest_metro": { "name": "Indiranagar Metro", "distance_m": 1800 },
        "amenities_within_500m": ["supermarket", "pharmacy", "park"]
      },
      "rag_citations": ["koramangala-wiki#safety-1", "koramangala-guide#transit-2"]
    }
  ],
  "dropped_listings": [
    { "listing_id": "blr-009", "reason": "Rent 42,000 exceeds 35,000 budget" }
  ],
  "booking": {
    "listing_id": null,
    "slot_iso": null,
    "confirmation_code": null
  },
  "turn_history": []
}
```

---

## 5. Failure Modes & Graceful Degradation

| Failure Scenario | System Behavior |
| :--- | :--- |
| **OpenStreetMap MCP timeout / error** | Do NOT fabricate distances. Mark `osm_snapshot.status = "unavailable"`, inform the user `"Live OpenStreetMap amenity data is temporarily unavailable for this listing"`, and rely only on verified dataset fields. |
| **RAG returns no relevant chunks** | Explicitly state `"I don't have verified neighborhood guide data on that topic"` rather than using LLM general knowledge. |
| **Zero listings match strict filters** | Return an empty shortlist with exact `dropped_listings` reasons and suggest relaxing the tightest constraint (e.g., budget +5k or commute +10 min). |
| **STT transcription unclear / empty** | Prompt user in UI and voice: `"I didn't catch that clearly—could you repeat your preference?"` without mutating `SessionState`. |
| **n8n webhook fails** | Keep booking confirmed in UI, display non-blocking warning `"PDF email delivery is queued/failed—retry available"`, and log webhook status. |
