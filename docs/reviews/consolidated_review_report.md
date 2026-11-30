# Consolidated EGM Review Report — The Property Scout

**Target Document**: [E2E_MASTER_SPEC.md](file:///d:/Mantra/docs/E2E_MASTER_SPEC.md)  
**Baseline Context**: `docs/00-overview-and-scope.md` through `docs/07-implementation-plan.md`  
**Stages Executed**: Stage 5 (Initial Zoom Out) -> Stage 6 (Comprehension) -> Stage 7 (Critic Review) -> Stage 8 (Intermediate Zoom Out) -> Stage 9 (Implementation Readiness)

---

## Executive Summary

The specification establishes a coherent, well-scoped product concept (1 city, ≤15 listings, ≤3 neighborhoods) with strong reuse of `open-streetmap-mcp` and `n8n`. However, `E2E_MASTER_SPEC.md` **fails Stage 7 (`feature-spec-standard`) and Stage 9 (`implementation-readiness-standard`)** due to:
1. Unresolved technology choices across nearly every layer (violating the Zero-Decision Rule).
2. Over-engineered infrastructure for tiny static datasets (ChromaDB/FAISS for ≤3 guides; custom scraper for ≤15 listings).
3. Missing mandatory sections (`Alternatives Considered`, `Problem Statement`, `Risks & Mitigations`) and missing architectural contracts (`Zero-PII` vs. `recipient_email` boundary, `SessionState` persistence, OSM MCP pre-warming/concurrency/cache key, deterministic delta-edit rules, and full Pydantic/API schemas).

---

## Prioritized Action Items

### 🔴 Blockers (Must Fix Before Implementation)

- **B1 — Lock Down All Technology, Provider & Deployment Decisions (Zero-Decision Rule)**
  - Choose one concrete option per layer: STT (`whisper-1`), LLM (`gpt-4o-mini` / `gpt-4o`), Frontend (`Vite + React + TypeScript`), MCP transport (`stdio` subprocess), `SessionState` store (`SQLite`), n8n PDF/email (`Gotenberg` or `Puppeteer` + `SMTP`), and hosting (`Render` / `Railway`).
- **B2 — Add `Alternatives Considered` Section (`feature-spec-standard` Gate)**
  - Document concrete trade-offs and rejection rationales for at least 3 key decisions (e.g., `open-streetmap-mcp` vs. direct Overpass REST; in-memory BM25/JSON vs. ChromaDB/FAISS for ≤3 guides; Whisper API vs. browser Web Speech API; SQLite vs. in-memory `SessionState`).
- **B3 — Specify Actionable Phase 1 Data & Guide Ingestion Contracts**
  - Replace speculative scraper complexity with a lightweight raw-capture step into gitignored `data/raw/`, and specify exact raw-to-schema field mappings, PII regex assertions, and exact 3 neighborhood guide sources/chunking parameters in `clean_listings.py` / guide loading.
- **B4 — Define Complete Backend API Schemas, MCP Tool Bindings & Deterministic Orchestrator Logic**
  - Add exact Pydantic request/response schemas for all 5 endpoints (`/api/session`, `/api/transcribe`, `/api/chat`, `/api/book`, `/api/health`), exact `open-streetmap-mcp` tool names/parameters, `must_haves` attribute mapping, `"Add one more..."` tie-breaking, `rank` recomputation, and `PS-XXXX-XXXX` confirmation code generation.

### 🟡 Majors (High-Impact Architecture, Simplicity & Completeness Fixes)

- **M1 — Simplify RAG Infrastructure for ≤3 Neighborhood Guides (YAGNI)**
  - Replace ChromaDB/FAISS + `scripts/ingest_rag.py` with pre-chunked JSON/Markdown loaded into memory at startup and retrieved via neighborhood-filtered keyword/BM25 matching.
- **M2 — Resolve Zero-PII vs. `recipient_email` Contradiction**
  - Separate permanent listing/owner PII scrubbing (at ingestion) from ephemeral `recipient_email` (captured in a dedicated UI delivery field / `POST /api/book` parameter and forwarded directly to `n8n_client.py` without entering `SessionState`, LLM prompts, or logs).
- **M3 — Fix OSM MCP Rate-Limits, Concurrency & Cache-Key Flaw**
  - Pre-warm static per-listing POIs/metro distances for the ≤15 listings at startup into SQLite/JSON; include `commute_point` in commute cache keys; guard the `stdio` MCP subprocess with `asyncio.Lock` and 3–5s timeouts.
- **M4 — Specify `SessionState` Persistence, State Transitions & Constraint Relaxation**
  - Persist `SessionState` in SQLite; define `BOOKED -> SHORTLIST_ACTIVE` transitions on post-booking refinement; define how `"tightest constraint"` is calculated on zero matches; clarify additive delta-edit behavior.
- **M5 — Add `Problem Statement` and `Risks & Mitigations` Sections**
  - Include the 2-sentence Problem Statement in `E2E_MASTER_SPEC.md`, plus a Risks & Mitigations section covering n8n webhook auth (shared secret/HMAC), HTML escaping in the PDF template, `/api/transcribe` max audio size/duration (e.g., ≤5 MB / ≤60s), and per-session LLM rate/turn limits.
- **M6 — Complete File Allowlist, `Create`/`Modify` Markers, Phase Exit Criteria & Test Plan**
  - Add `Create`/`Modify` markers, `.gitignore`, `requirements.txt`/`pyproject.toml`, `.env.example`, `__init__.py` markers, Vite/TS config files, full `frontend/src/components/` paths, per-phase exit criteria, unit/integration tests for Phases 1–4 edge cases, and `sample_transcripts.json` schema + eval thresholds.
- **M7 — Decouple Booking Confirmation from n8n PDF/SMTP Latency & Specify Frontend/n8n Details**
  - Return booking confirmation immediately and dispatch n8n via FastAPI `BackgroundTasks`; specify `MediaRecorder` MIME type, text-input fallback, `BookingPanel` email/retry flow, `n8n_client.py` timeout/auth, and exact n8n HTML template.
- **M8 — Separate Eval Verification Targets from Pass Thresholds**
  - Rewrite Section 4 to state what each eval checks separately from its numeric pass threshold (`100%` / `≥95%`).

### 🟢 Nits (Clarity, Naming & Minor Polish)

- **N1 — Use `pytest evals/` Instead of Custom `evals/run_all.py`**
- **N2 — Fix Cross-Doc Inconsistencies**: Align `POST /api/turn` -> `POST /api/chat` and `koramangala-wiki#safety-1` -> `koramangala-wiki-03` in `01-system-architecture.md`.
- **N3 — Clarify Indirect PII Policy for `source_url`**: Keep `source_url` strictly for internal audit/eval traceability, not rendered in end-user UI/PDF if upstream pin has contact info.
- **N4 — Expand Acronyms & Polish Terminology**: Expand `BHK` and `MCP` on first use; align `"currently available listings"`, `"stripped during cleaning"`, `"capped at 5 questions"`, `"displays the booking in..."`, `delta badges` behavior for removed items, and `Goals & Non-Goals` symmetry.

---

## Traceability Matrix

| Action ID | Priority | Source Stage(s) & Raw Findings |
| :--- | :---: | :--- |
| **B1** | 🔴 Blocker | Stage 5 (ZO-3), Stage 6 (C-4), Stage 8 (IZO-3), Stage 9 (IR-1, CD-1) |
| **B2** | 🔴 Blocker | Stage 7 (DC-1, SV-1), Stage 8 (IZO-6) |
| **B3** | 🔴 Blocker | Stage 5 (ZO-2), Stage 8 (IZO-2), Stage 9 (IR-2, CD-3) |
| **B4** | 🔴 Blocker | Stage 5 (ZO-4), Stage 6 (C-2), Stage 8 (IZO-4), Stage 9 (IR-3, CD-3) |
| **M1** | 🟡 Major | Stage 5 (ZO-1), Stage 8 (IZO-1) |
| **M2** | 🟡 Major | Stage 5 (IC-1, ZO-4), Stage 6 (C-1), Stage 8 (IZO-4) |
| **M3** | 🟡 Major | Stage 5 (IC-2), Stage 7 (DC-2), Stage 8 (IZO-5) |
| **M4** | 🟡 Major | Stage 5 (ZO-4), Stage 6 (C-3, C-7), Stage 7 (DC-3), Stage 8 (IZO-4) |
| **M5** | 🟡 Major | Stage 5 (ZO-6), Stage 7 (DC-4, SV-2, SV-3), Stage 8 (IZO-6) |
| **M6** | 🟡 Major | Stage 9 (IR-4, IR-7, CD-2, CD-4) |
| **M7** | 🟡 Major | Stage 5 (IC-3), Stage 8 (IZO-7), Stage 9 (IR-5, IR-6) |
| **M8** | 🟡 Major | Stage 6 (C-6), Stage 7 (ST-1), Stage 9 (ST-5) |
| **N1** | 🟢 Nit | Stage 5 (ZO-5), Stage 8 (IZO-7) |
| **N2** | 🟢 Nit | Stage 9 (IR-8) |
| **N3** | 🟢 Nit | Stage 7 (DC-5) |
| **N4** | 🟢 Nit | Stage 6 (C-5, C-6), Stage 7 (SV-4, ST-2..5), Stage 9 (CD-5, ST-1..6) |

---

## Individual Stage Reports
- [zoom_out_report.md](file:///d:/Mantra/docs/reviews/zoom_out_report.md)
- [comprehension_report.md](file:///d:/Mantra/docs/reviews/comprehension_report.md)
- [critic_report.md](file:///d:/Mantra/docs/reviews/critic_report.md)
- [intermediate_zoom_out_report.md](file:///d:/Mantra/docs/reviews/intermediate_zoom_out_report.md)
- [implementation_readiness_report.md](file:///d:/Mantra/docs/reviews/implementation_readiness_report.md)
