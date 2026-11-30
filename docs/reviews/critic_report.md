# Stage 7 — Critic Review Report

Target: `d:\Mantra\docs\E2E_MASTER_SPEC.md` (FeatureRange: Lines 1–61)

---

## Part 1: Design Critic (`egm-design`)

1. **[Blocker] Standard Compliance Gap — Missing Alternatives Considered** (`Lines 1–61` vs. `feature-spec-standard.md`)
   - `E2E_MASTER_SPEC.md` presents a single chosen architecture with zero discussion of rejected alternatives or trade-off rationales. Add an **Alternatives Considered** section (e.g., subprocess `open-streetmap-mcp` vs. direct Overpass REST; ChromaDB/FAISS vs. BM25/in-memory for ≤3 guides; Whisper/Deepgram vs. browser Web Speech API; in-memory vs. SQLite `SessionState`).
2. **[Major] OpenStreetMap MCP Concurrency, Rate-Limit, & Cache-Key Flaw** (`Lines 26, 31` & `02-data-and-mcp-spec.md`)
   - Generating a shortlist across 15 listings risks 30–45 Overpass API calls in one turn (429s + 10–30s latency); shared `stdio` subprocess needs concurrency control + timeouts; cache key `(listing_id, query_type, radius_m)` omits `commute_point`. Pre-warm static per-listing POIs at startup, include `commute_point` in commute cache keys, and add async lock + 3–5s timeouts.
3. **[Major] Unspecified `SessionState` Persistence & Incomplete State Machine** (`Lines 25, 44–50` & `01-system-architecture.md`)
   - Does not specify where `SessionState` is persisted (worker restarts on PaaS wipe in-memory state); omits `BOOKED -> SHORTLIST_ACTIVE` transitions on refinement; lacks deterministic tie-breaking for `"Add one more..."`.
4. **[Major] Unmitigated Security & Cost/Quota Risks** (`Lines 28, 34, 50` & `05-companion-ui-and-n8n-spec.md`)
   - Missing n8n webhook auth (shared secret/HMAC), HTML escaping in n8n PDF template, `/api/transcribe` max audio size/duration cap, and per-session LLM rate/turn limits.
5. **[Nit] Indirect PII Exposure via `source_url`** (`Line 15` & `02-data-and-mcp-spec.md`)
   - Clarify `source_url` is strictly for internal eval/audit traceability and not rendered as a clickable link in UI/PDF if upstream pin contains contact info.

---

## Part 2: Structural Validator (`egm-structural`)

1. **[Blocker] Missing Mandatory Section — Alternatives Considered** (`Lines 1–61`)
   - `feature-spec-standard.md` fails specs without an Alternatives Considered evaluation and rejection rationales.
2. **[Major] Missing Required Section — Problem Statement** (`Lines 7–16`)
   - `E2E_MASTER_SPEC.md` states only a one-sentence objective and omits the Problem Statement present in `00-overview-and-scope.md`.
3. **[Major] Incomplete Risks & Mitigations Structure** (`Lines 30–34` & Document-wide)
   - `### Graceful Degradation` covers 4 operational failures, but there is no dedicated **Risks & Mitigations** section covering security, scalability/latency, and voice/STT accuracy risks.
4. **[Nit] Asymmetric Placement of Non-Goals** (`Line 16`)
   - `Non-Goals` is embedded as a single bullet inside `### Hard Scope Boundaries` rather than paired symmetrically in a `Goals & Non-Goals` section.

---

## Part 3: Technical Copy Editor (`egm-style`)

1. **[Major] Conflated Verification Target and Pass Threshold** (`Lines 56–58`)
   - Separate what each eval checks from its pass threshold; expand compressed `"100% explicit uncertainty"`.
2. **[Nit] Imprecise Filler (`"real available listings"`)** (`Line 9`) -> Use `"currently available listings"`.
3. **[Nit] Informal Metaphor (`"before touching"`)** (`Line 15`) -> Use `"stripped during cleaning and excluded from the dataset, UI, LLM prompts, and logs."`
4. **[Nit] Synonym Redundancy (`"capped at max 5 questions"`)** (`Line 42`) -> Use `"capped at 5 questions"`.
5. **[Nit] Missing Direct Object (`"displays in Visit-Confirmation panel"`)** (`Line 50`) -> Use `"displays the booking in the Visit-Confirmation panel"`.
