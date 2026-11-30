# Stage 8 — Intermediate Zoom Out Review Report

Target: `d:\Mantra\docs\E2E_MASTER_SPEC.md` (cross-checked against `00`–`07` baseline specs and Stage 5–7 review reports)

## Summary
`E2E_MASTER_SPEC.md` has not yet been updated to address the Stage 5–7 findings. From a high-altitude simplicity and architectural-fit perspective, the spec still carries unnecessary infrastructure complexity for its tiny static dataset (vector DB + embedding pipeline for ≤3 guides; custom scraper for ≤15 manually audited listings), leaves core technology choices unbound, and drops into file-level UI/script weeds while omitting essential architectural contracts. At the same time, remediations surfaced in Stages 5–7 must be kept minimal (in-process/SQLite/FastAPI `BackgroundTasks`) rather than introducing queues or distributed caching.

---

## Findings

1. **[Major] Vector DB & Embedding Pipeline for ≤3 Documents** (`## 2. System Architecture` Line 27, `### Phase 1` Line 67, `### Phase 2` Line 71; `03-rag-and-grounding-spec.md`)
   - Replace ChromaDB/FAISS + `scripts/ingest_rag.py` with pre-chunked JSON/Markdown loaded into memory at startup + keyword/BM25 retrieval.
2. **[Major] Custom Web Scraper for ≤15 Manually Audited Listings** (`### Phase 1` Lines 65–66; `02-data-and-mcp-spec.md`)
   - Treat raw collection as a one-off capture into gitignored `data/raw/` and focus code on `scripts/clean_listings.py`.
3. **[Major] Unbound Technology Choices in Master Spec** (`## 2. System Architecture` Lines 24, 26, 27, `### Phase 4` Line 79, `### Phase 6` Line 87)
   - Lock in one concrete choice per layer (e.g., `whisper-1`, `stdio` subprocess, in-memory BM25/JSON, SMTP/Gmail in n8n, single backend host).
4. **[Major] File-Level Weeds vs. Missing Architectural Contracts** (`## 1`, `## 2`, `## 3`, `## Detailed Implementation Plan`)
   - Specify: Zero-PII vs. `recipient_email` boundary, `SessionState` persistence (SQLite) & `BOOKED -> SHORTLIST_ACTIVE` transition, and deterministic `DeltaOperation` + `"tightest constraint"` relaxation rules.
5. **[Major] OSM MCP Rate-Limits, Concurrency & Cache Key** (`## 2` Line 26, `### Graceful Degradation` Line 31; `02-data-and-mcp-spec.md`)
   - Pre-warm static per-listing POIs into local SQLite/JSON at startup, include `commute_point` in commute cache keys, and guard `stdio` MCP subprocess with `asyncio.Lock` and 3–5s timeout.
6. **[Major] Missing High-Altitude Spec Sections** (`## 1` & Document-wide)
   - Add concise Problem Statement, Alternatives Considered, and Risks & Mitigations sections.
7. **[Nit] Minimal Remediation Implementations** (`## 2` Line 28, `### Phase 4`, `### Phase 5`)
   - Use FastAPI `BackgroundTasks` for async n8n dispatch (no message broker) and `pytest evals/` instead of custom `evals/run_all.py`.
