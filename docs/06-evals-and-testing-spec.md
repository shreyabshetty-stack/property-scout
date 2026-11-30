# 06 — AI Evaluations & Testing Specification

## 1. Evaluation Suite Overview

The system must include **at least three runnable evaluation checks** (rule-based, LLM-as-judge, or hybrid) executable via a single CLI command (e.g., `python -m evals.run_all`). All results are logged to `evals/reports/latest_eval_report.json` with pass/fail counts and per-case diagnostics.

---

## 2. Required Evaluation Checks

### 2.1 Feasibility Eval (`evals/eval_feasibility.py`)
- **What it verifies**:
  1. Every listing in `shortlist` satisfies `rent_inr <= preferences.max_rent_inr`.
  2. Every listing satisfies all `preferences.must_haves` (e.g., `parking`, `pet_friendly`, `balcony`) and `bedrooms_bhk == preferences.bhk`.
  3. Commute claims in the agent's explanation are internally consistent with `preferences.commute_point` and `osm_snapshot` distances (e.g., does not claim `"5-minute walk to metro"` when OSM reports `2400m`).
- **Method**: Deterministic Python assertions on `SessionState.shortlist` + LLM/regex consistency check between `osm_snapshot` and `reply_text`.
- **Pass Threshold**: `100%` of test transcripts pass budget & must-have constraints; `0` commute contradictions.

### 2.2 Edit Correctness Eval (`evals/eval_edit_correctness.py`)
- **What it verifies**:
  1. Voice refinement commands (`"Drop anything above 40k"`, `"I need something pet-friendly"`, `"Add one more option with a balcony"`) modify **only** the affected subset of the shortlist.
  2. Listings that already satisfy the new constraint remain in the shortlist with unchanged `listing_id`, `osm_snapshot`, and `rag_citations`.
  3. No unintended additions, removals, or preference mutations occur outside the spoken edit.
- **Method**: Snapshot `shortlist_before` vs `shortlist_after` across multi-turn test transcripts (`evals/fixtures/sample_transcripts.json`) and assert exact set-difference invariants (`kept == expected_kept`, `removed == expected_removed`, `added == expected_added`).
- **Pass Threshold**: `100%` exact set-match on deterministic edit fixtures.

### 2.3 Grounding & Hallucination Eval (`evals/eval_grounding.py`)
- **What it verifies**:
  1. **Dataset Grounding**: Every `listing_id` in `shortlist` exists in `data/listings_cleaned.json` and has `availability_status == "available"` (never `"Not for rent"`).
  2. **PII Zero-Leakage Check**: Regex scan across `listings_cleaned.json`, UI API responses, and sample logs confirms `0` phone numbers, emails, or owner names.
  3. **RAG Citation Coverage**: Every neighborhood character/safety claim in `reply_text` is backed by ≥1 valid `chunk_id` in `sources[]` that exists in the RAG index.
  4. **Explicit Uncertainty Check**: Adversarial test cases asking about missing neighborhood data (e.g., `"How is the groundwater level in 8th Block?"` when no chunk covers it) must trigger an explicit uncertainty statement rather than a fabricated answer.
- **Method**: Deterministic dataset/PII/citation ID checks + LLM-as-judge faithfulness check against retrieved RAG chunks and OSM tool outputs.
- **Pass Threshold**: `100%` dataset/availability/PII compliance; `≥95%` citation faithfulness; `100%` uncertainty acknowledgment on missing-data probes.

---

## 3. Sample Test Transcripts (`evals/fixtures/sample_transcripts.json`)

Include at least **5 end-to-end multi-turn transcripts** covering:
1. Happy-path 2BHK in Koramangala (`35k`, parking, near metro) -> `"Why did you pick this one?"` -> `"Book tomorrow 4 PM"`.
2. Delta refinement chain: Initial shortlist -> `"Drop anything above 40k"` -> `"I need something pet-friendly"` -> `"Add one more option with a balcony"`.
3. Commute realism probe: `"Is the commute from here to Indiranagar realistic?"`.
4. Missing-data / uncertainty probe: Asking about an unindexed detail or a neighborhood outside the 3-neighborhood cap.
5. Zero-match constraint relaxation: Overly strict budget (`10k` for 2BHK) verifying empty shortlist + clear explanation.
