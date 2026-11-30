# Phase 5 — Runnable AI Evaluation Suite (`pytest evals/`)

**Goal**: Implement the 3 required runnable AI evaluations using `pytest`, backed by ≥5 multi-turn sample transcripts, and iterate on prompts/filters until all pass thresholds are met.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `evals/__init__.py` | Python package marker |
| `Create` | `evals/fixtures/sample_transcripts.json` | 5 end-to-end multi-turn test transcripts with expected `kept`/`removed`/`added` sets and probes |
| `Create` | `evals/eval_feasibility.py` | Checks `rent_inr <= max_rent_inr`, `bhk`, `must_haves`, and commute consistency vs `osm_snapshot` |
| `Create` | `evals/eval_edit_correctness.py` | Checks exact delta-edit set invariants (`kept`, `removed`, `added`) across refinement turns |
| `Create` | `evals/eval_grounding.py` | Checks dataset existence, `"available"` status, 0 PII leaks, ≥95% RAG citation faithfulness, and 100% missing-data uncertainty |
| `Create` | `evals/conftest.py` | Shared fixtures + writes `evals/reports/latest_eval_report.json` on session finish |

---

## Fixture Schema (`evals/fixtures/sample_transcripts.json`)

```json
[
  {
    "id": "transcript-02-delta-edits",
    "description": "Delta refinement chain preserving unaffected items",
    "turns": [
      { "user": "I'm looking for a 2BHK in Koramangala, budget 45k, need parking." },
      { "user": "Yes, go ahead and generate the shortlist." },
      {
        "user": "Drop anything above 40k.",
        "assert_diff": { "removed_above_rent": 40000, "preserve_kept": true }
      },
      {
        "user": "Add one more option with a balcony.",
        "assert_diff": { "added_count": 1, "require_amenity": "balcony", "preserve_kept": true }
      }
    ]
  }
]
```

Include 5 transcripts covering:
1. Happy-path 2BHK in Koramangala + `"Why did you pick this one?"` + booking.
2. Delta refinement chain (`"Drop anything above 40k"` -> `"I need something pet-friendly"` -> `"Add one more option with a balcony"`).
3. Commute realism probe (`"Is the commute from here to Indiranagar realistic?"`).
4. Missing-data uncertainty probe (unindexed topic / outside 3-neighborhood cap).
5. Zero-match constraint relaxation (overly strict `10k` budget).

---

## Pass Thresholds & Judge Configuration

| Eval Module | Method | Pass Threshold |
| :--- | :--- | :--- |
| `eval_feasibility.py` | Deterministic `SessionState` assertions + `gpt-4o-mini` commute consistency judge | `100%` constraint adherence; `0` commute contradictions |
| `eval_edit_correctness.py` | Deterministic set-difference assertions (`kept`, `removed`, `added`) | `100%` exact set-match |
| `eval_grounding.py` | Deterministic dataset/`"available"`/PII/citation-ID checks + `gpt-4o-mini` faithfulness judge | `100%` dataset/PII/uncertainty; `≥95%` citation faithfulness |

---

## Verification & Exit Criteria

Run:
```bash
pytest evals/ -v
```
**Exit Criteria**:
1. All 3 eval modules pass via `pytest evals/ -v` with zero skipped assertions.
2. `evals/reports/latest_eval_report.json` is generated and reflects passing thresholds.
