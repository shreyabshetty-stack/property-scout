# Stage 5 — Initial Zoom Out Review Report

Target: `d:\Mantra\docs\E2E_MASTER_SPEC.md`

---

## Part 1: Zoom-Out Reviewer (`egm-zoom-out`)

**Overall Assessment**: The specification aligns well with the project's bounded scope (1 city, ≤15 listings, ≤3 neighborhoods) and makes strong reuse choices by wiring an existing OpenStreetMap MCP server and delegating PDF/email generation to n8n. However, it introduces unnecessary infrastructure complexity (vector DBs and scraping pipelines for tiny static datasets), leaves key stack decisions unresolved, and drops into file-level implementation weeds while omitting critical architectural interfaces.

### Findings

1. **[Major] Vector Database & Embedding Pipeline for ≤3 Documents (YAGNI / Premature Complexity)** (`## 2. System Architecture` Line 27, `### Phase 1` Line 67, `### Phase 2` Line 71)
   - Proposing ChromaDB or FAISS plus `scripts/ingest_rag.py` for at most 3 neighborhood guides is over-engineered and introduces deployment fragility.
   - **Simpler Alternative**: Store the ≤3 guides as pre-chunked JSON/Markdown with citation metadata, load into memory at startup, and retrieve via lightweight keyword/BM25 matching (or direct neighborhood context injection).
2. **[Major] Custom Web Scraper for ≤15 Manually Audited Listings (YAGNI)** (`### Phase 1` Lines 65–66)
   - Engineering `scripts/scrape_listings.py` for a one-time dataset capped at 15 listings that already requires manual PII auditing risks wasted effort on map rendering or anti-scraping protections.
   - **Simpler Alternative**: Treat raw collection as a lightweight one-off export/capture into `data/raw/` and focus code effort on `scripts/clean_listings.py` (schema validation, `"Not for rent"` exclusion, regex PII assertions).
3. **[Major] Unresolved Technology Choices in a Consolidated Master Spec** (`## 2. System Architecture` Lines 24, 26, 27, `### Phase 6` Line 87)
   - Leaves core runtime decisions open (`Whisper API or Deepgram Nova-2`, `stdio/SSE`, `ChromaDB/FAISS`, `Render/Railway/Fly.io`), encouraging speculative abstraction layers.
   - **Simpler Alternative**: Lock in a single concrete choice per layer.
4. **[Major] Altitude Drop into File-Level Weeds While Omitting Key Architectural Interfaces** (`## Detailed Implementation Plan` Lines 62–85, `## 2. System Architecture` Line 25, `## 3. Core Capabilities` Lines 44–50)
   - Enumerates 15+ concrete filenames while omitting: (1) how natural-language refinements translate into deterministic Python `DeltaOperation` mutations, (2) where `SessionState` is persisted across requests, and (3) how `recipient_email` is collected under the Zero-PII constraint.
5. **[Nit] Custom Evaluation Runner (`evals/run_all.py`) Instead of Standard `pytest`** (`## 4. AI Evaluations` Lines 54–58, `### Phase 5` Line 84)
   - Structure the 3 eval suites as standard `pytest` modules so `pytest evals/` is the single runnable CLI command.
6. **[Nit] Missing Problem Statement / "Why" Context in Master Spec** (`## 1. Objective & Scope Constraints` Lines 7–16)
   - Include the 2-sentence problem statement explaining *why* renters need grounded verification beyond static filters.

---

## Part 2: Inventive Catalyst (`egm-inventive-catalyst`, Mode: REVIEW)

1. **[Major] Zero-PII Boundary vs. `recipient_email` Collection Contradiction** (`## 1. Objective & Scope Constraints` & `## 3. Core Capabilities`)
   - **False Compromise**: Blanket `"Zero PII"` boundary conflicts with collecting `recipient_email` for n8n PDF delivery.
   - **Proposed Resolution**: **Extraction / Taking Out** + **Segmentation**. Separate *listing/owner PII* (stripped permanently at ingestion) from *ephemeral user delivery PII* (`recipient_email`), capturing `recipient_email` only in a dedicated UI delivery field / `POST /api/book` parameter and forwarding directly to `n8n_client.py` without persisting in `SessionState`, LLM prompts, or logs.
2. **[Major] Synchronous Cold-Cache Overpass/OSM MCP Queries on Voice Turn Critical Path** (`## 2. System Architecture`)
   - **False Compromise**: Couples real-time voice turn responsiveness to synchronous external Overpass/OSM queries even though the ≤15 listing coordinates are static.
   - **Proposed Resolution**: **Preliminary Action** + **Beforehand Cushioning**. Pre-warm static per-listing OSM snapshots at startup/async background warm-up; reserve live on-demand MCP calls during `POST /api/chat` for dynamic user-supplied `commute_point` routing.
3. **[Nit] Synchronous n8n PDF+SMTP Execution Blocking Booking Confirmation** (`## 2. System Architecture` & `Phase 4`)
   - **False Compromise**: `POST /api/book` blocks booking confirmation on slow PDF rendering and SMTP handshakes.
   - **Proposed Resolution**: Commit `SessionState.booking` and return confirmation code immediately, dispatching n8n PDF+Email asynchronously (`202 Accepted`).
