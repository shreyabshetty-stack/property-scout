# Stage 9 — Implementation Readiness Report

Target: `d:\Mantra\docs\E2E_MASTER_SPEC.md` (DetailedRange: Lines 62–89)

---

## Part 1: Implementation Readiness (`egm-implementation-readiness`) — **FAIL**

1. **[Blocker] Undecided Technology, Provider & Infrastructure Choices** (`Lines 67, 70, 73, 76, 79, 87`)
   - STT (`whisper-1` vs Deepgram), LLM (`gpt-4o` vs `claude-3-5-sonnet` vs Gemini), RAG store (ChromaDB vs FAISS), Frontend (Next.js vs Vite+React), MCP transport (`stdio` vs `SSE`), `SessionState` store (memory vs SQLite vs Redis), n8n PDF/email nodes, and hosting (Render/Railway/Fly.io) are left open.
2. **[Blocker] Phase 1 Scripts Lack Actionable Implementation Details** (`Lines 64–67`)
   - `scrape_listings.py` lacks target endpoint/selectors; `clean_listings.py` lacks raw-to-schema field mapping and exact PII regex list; `ingest_rag.py` lacks exact 3 source URLs, tokenizer, and persistence path.
3. **[Blocker] Incomplete Backend API Contracts, MCP Bindings & Orchestrator Rules** (`Lines 69–73`)
   - Missing Pydantic schemas for `/api/session`, `/api/book`, `/api/health`, `sources[]`, `mcp_trace[]`, `diff`; missing deterministic mapping of `must_haves`, `"Add one more..."` tie-breaking, `rank` recomputation, `PS-XXXX-XXXX` code generation, `min_similarity` threshold, and exact `open-streetmap-mcp` tool names/arguments.
4. **[Major] Incomplete Target Scope & File Boundary** (`Lines 62–89`)
   - Missing `requirements.txt`/`pyproject.toml`, `.env.example`, `__init__.py` markers, `frontend/index.html`, `vite.config.ts`, `tsconfig.json`, and deployment configs.
5. **[Major] Underspecified Frontend Details** (`Lines 75–76`)
   - Missing `MediaRecorder` MIME type, text-input fallback spec, `recipient_email` input/retry flow in `BookingPanel`, and `VITE_API_URL`.
6. **[Major] Underspecified n8n Client & Workflow Internals** (`Lines 78–80`)
   - Missing timeout, webhook auth headers, retry endpoint, and exact HTML template / PDF node config.
7. **[Major] Missing Per-Phase Test Plan & Eval Schemas** (`Lines 62–89`)
   - No unit/integration tests or verification commands for Phases 1–4 & 6; missing `sample_transcripts.json` schema and LLM-as-judge prompt/model.
8. **[Nit] Cross-Document Naming Mismatches** (`01-system-architecture.md` vs `E2E_MASTER_SPEC.md` & `03-rag-and-grounding-spec.md`)
   - `/api/turn` vs `/api/chat`; `"koramangala-wiki#safety-1"` vs `"koramangala-wiki-03"`.

---

## Part 2: Codebase Details Auditor (`egm-codebase-details`)

1. **[Blocker] Zero-Decision Rule Violations** (`Lines 67, 70, 72–73, 76, 79, 87`)
   - Multiple undecided choices across vector store, STT/LLM, frontend build tool, MCP transport/cache, `SessionState` persistence, n8n PDF/email, and deployment topology.
2. **[Major] Missing `Create`/`Modify`/`Delete` Markers & Unqualified Paths** (`Lines 64–89`)
   - Files lack `Create`/`Modify`/`Delete` markers; omits `.gitignore`, dependency manifests, `frontend/src/components/` prefix on line 76, and `evals/reports/latest_eval_report.json`.
3. **[Major] Omitted Inline Schemas, Constants & Logic Rules** (`Lines 64–84`)
   - Summarizes Phases 1–5 without inline schemas/constants from `02`–`06` (`80 m/min`, `3000m`, `<=1200m`, `top_k = 4`, 8 intents, pass thresholds).
4. **[Major] Missing Phase Exit Criteria & Unit/Integration Test Plan** (`Lines 62–89`)
   - Omits verification/exit criteria for all 6 phases and unit/integration tests for Phases 1–4 edge cases.
5. **[Nit] Missing Neighborhood Cap Alignment & Upstream Repo Name** (`Lines 65, 67, 70`)
   - Omitted `<=3 neighborhoods` cap in Phase 1, guide-to-listing neighborhood alignment, and `jagan-shanmugam/open-streetmap-mcp` repo name on line 70.

---

## Part 3: Detailed Plan Style Reviewer (`egm-style`)

1. **[Nit]** Line 65: Clarify `"collect ≤15 active listings"` vs. `"currently available"` post-cleaning cap.
2. **[Nit]** Line 72: Rewrite `"≤5 clarifying question budget"` as `"clarifying-question budget (≤5)"`.
3. **[Nit]** Line 76: Clarify `"Build the 5-panel UI in frontend/src/App.tsx composing ..."` so component paths aren't conflated with `App.tsx`.
4. **[Nit]** Line 79: `"export the workflow JSON to ..."` and align `"HTML Builder"` with `"Code/Function node"`.
5. **[Nit]** Line 84: Specify what is iterated and reference pass thresholds.
6. **[Nit]** Line 89: `"Record a 5-minute demo video"` and `"evaluation"`.
