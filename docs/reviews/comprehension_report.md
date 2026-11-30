# Stage 6 — Comprehension Test Report

Target: `d:\Mantra\docs\E2E_MASTER_SPEC.md` (FeatureRange: 1–61, DetailedRange: 62–89)

### Paraphrase

**What this proposes**
- **FeatureRange (Lines 1–61)**: This document proposes building "The Property Scout," a voice-first AI rental assistant for Bengaluru, India, scoped to at most 15 available listings from `bengaluru.rent` and 3 neighborhood guides. A FastAPI backend orchestrates speech-to-text, a deterministic `SessionState` machine (`PREFERENCE_COLLECTION -> CONFIRMATION -> SHORTLIST_ACTIVE -> BOOKED`), an OpenStreetMap MCP client for transit/POI distances, a ChromaDB/FAISS RAG store for neighborhood context, and an n8n webhook that emails a compiled PDF shortlist. The agent collects user preferences (capped at 5 clarifying questions), supports delta-only voice refinements that preserve unaffected shortlist items, explains recommendations using only grounded dataset/MCP/RAG data, books site visits with `PS-XXXX-XXXX` confirmation codes, and is verified by three runnable AI evaluations (Feasibility, Edit Correctness, and Grounding & Hallucination).
- **DetailedRange (Lines 62–89)**: This section proposes a 6-phase implementation plan to build, evaluate, and deploy the system: (1) scraping, PII-stripping, and RAG-ingesting the Bengaluru dataset; (2) implementing the MCP client, RAG retriever, Pydantic/data models, orchestrator logic, and FastAPI endpoints; (3) building a 5-panel React/TypeScript Companion UI; (4) configuring and wiring the n8n HTML-to-PDF email workflow; (5) authoring multi-turn fixture transcripts and runnable evaluation scripts; and (6) deploying the backend/MCP/RAG and frontend over HTTPS with documentation and a 5-minute demo video.

**How the existing system works, per this document**
- **FeatureRange (Lines 1–61) & DetailedRange (Lines 62–89)**: This document describes a greenfield capstone project to be built from scratch rather than an existing internal system. The only pre-existing components referenced are external data sources and third-party services: `https://bengaluru.rent/` (which hosts rental pins as well as resident transparency-only `"Not for rent"` pins), Wikipedia/open sources for neighborhood guides, the third-party `open-streetmap-mcp` server (`github.com/jagan-shanmugam/open-streetmap-mcp`), Whisper/Deepgram for transcription, and n8n for PDF/email automation.

---

### Comprehension Findings

1. **[Major] User Email Collection vs. Zero PII & Booking Flow** (Lines 9, 15, 28, 41, 50, 73, 80)
   - `email` is not in extracted preference fields, `/api/book` has no input schema, and Zero PII leaves ambiguous whether user email is exempt and how it is kept out of logs/prompts.
2. **[Major] Undefined Data Models & FastAPI Endpoint Contracts** (Lines 31, 46, 56–58, 72, 73)
   - `SessionState`, `Listing`, `Booking`, `Diff`, `osm_snapshot`, `rag_citations`, and endpoint schemas are referenced without inline definitions.
3. **[Major] "Tightest Constraint" Relaxation & Additive Delta-Edit Semantics** (Lines 33, 45–46)
   - Undefined how "tightest" is calculated and how additive edits select from remaining listings or whether prior constraints still apply.
4. **[Major] Unbound Technology Choices** (Lines 24, 27, 79, 87)
   - Whisper vs Deepgram, ChromaDB vs FAISS, SMTP vs Gmail, Render vs Railway vs Fly.io remain open.
5. **[Nit] Unexpanded / Region-Specific Acronyms (`bhk`, `MCP`)** (Lines 16, 26, 41, 56)
   - `bhk` and `MCP` are not expanded on first use.
6. **[Nit] Vague Evaluation & UI Terms (`RAG citation faithfulness`, `internal consistency`, `delta badges`)** (Lines 56, 58, 76)
   - Method of evaluation and `delta badges` behavior for removed items are unstated.
7. **[Nit] Unstated Booking Slot & Email Trigger Details** (Lines 50, 80)
   - Unclear whether users provide arbitrary date/time or pick slots, where bookings persist, and "explicit email request" trigger is missing from Section 3.
