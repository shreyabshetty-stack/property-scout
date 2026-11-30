# 04 — Voice UX & Agent Orchestration Specification

## 1. Voice Input & Transcript Pipeline

- **Capture**: Browser `MediaRecorder` API triggered by push-to-talk or toggle microphone button in the Companion UI.
- **Transcription**: Audio uploaded to `POST /api/transcribe` -> Whisper (`whisper-1`) or Deepgram Nova-2 -> returns transcript text immediately to UI's **Live Transcript** pane.
- **Editable Fallback**: Users can see the live transcript; text input fallback is available for accessibility/testing, while voice remains the primary demo flow.

---

## 2. Core Conversational Capabilities

### 2.1 Capability 1: Voice-Based Preference Collection
- **Supported Utterance Example**:
  > *"I'm looking for a 2BHK in Koramangala, budget 35k, need parking, close to a metro station."*
- **Slot Extraction**: LLM extracts structured fields into `SessionState.preferences`:
  - `neighborhoods`, `bhk`, `max_rent_inr`, `commute_point`, `max_metro_walk_min`, `must_haves`, `nice_to_haves`.
- **Clarifying Question Budget**:
  - Ask clarifying questions **only when required** (e.g., missing budget, missing BHK, or ambiguous commute target).
  - Hard cap: **`clarifying_questions_asked <= 5`**. Once `5` is reached, proceed with best available constraints.
- **Pre-Shortlist Confirmation Gate**:
  - Before generating the shortlist, the agent explicitly summarizes and confirms constraints:
    > *"Got it: 2BHK in Koramangala up to ₹35,000, with parking, near a metro station. Should I pull your shortlist now?"*
  - Upon confirmation (or explicit user command), transition to `SHORTLIST_ACTIVE` and run filtering + OSM MCP + RAG.

### 2.2 Capability 2: Voice-Based Shortlist Refinement (Delta-Only Edits)
- **Supported Utterance Examples**:
  - `"Drop anything above 40k."` -> Remove listings with `rent_inr > 40000`; keep all others untouched.
  - `"Only show me places within 15 minutes of a metro station."` -> Filter active shortlist using OSM metro distance (`<= 1200m` / `15 min` walk).
  - `"I need something pet-friendly."` -> Filter active shortlist for `pet_friendly == true`.
  - `"Add one more option with a balcony."` -> Search remaining eligible dataset for 1 matching listing with `"balcony"` in `amenities` and append without altering existing shortlisted items.
- **Invariant (CRITICAL)**: **Only the affected part of the shortlist may change.** Existing items that still satisfy the updated constraint must retain their `listing_id`, `osm_snapshot`, and `rag_citations` without silent re-shuffling or replacement.

### 2.3 Capability 3: Explanation & Reasoning
- **Supported Questions**:
  - `"Why did you pick this one?"` -> Cite exact preference matches (`rent_inr <= budget`, `must_haves` satisfied) + OSM amenity/transit facts + RAG neighborhood highlights.
  - `"Is the commute from here realistic?"` -> Check `commute_point` against OSM distance/transit connections and RAG traffic notes; state exact distance and any missing data.
  - `"What's this area actually like to live in?"` -> Synthesize strictly from RAG chunks with UI citations; explicitly state if a specific aspect (e.g., flood risk or nightlife noise) has no verified source.

### 2.4 Capability 4: Voice-Based Site-Visit Booking
- Triggered when user says e.g. `"Book a visit for the first one tomorrow at 4 PM"`.
- Agent validates `listing_id` is in the active shortlist and extracts date/time slot.
- Generates a deterministic confirmation code (e.g., `PS-2026-8421`), updates `SessionState.booking`, displays it in the **Visit-Confirmation Panel**, and optionally triggers the **n8n PDF/Email workflow** (or asks for email if not yet provided).

---

## 3. Agent Routing & Prompt Guardrails

1. **Structured Intent Router**: Every turn classifies intent into one of:
   `PROVIDE_PREFS | CONFIRM_CONSTRAINTS | REFINE_SHORTLIST | EXPLAIN_LISTING | EXPLAIN_AREA | BOOK_VISIT | SEND_SUMMARY | CLARIFY`
2. **Deterministic State Mutations**: Python code executes all dataset filtering, delta additions/removals, and PII checks—never let the LLM invent `listing_id`s or prices from memory.
3. **Prompt Injection / Out-of-Scope Guard**: Ignore requests to reveal owner phone numbers or fabricate listings outside `listings_cleaned.json`.
