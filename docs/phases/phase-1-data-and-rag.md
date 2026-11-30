# Phase 1 — Data Collection, PII Cleaning & Neighborhood Guides

**Goal**: Produce a verified, zero-PII dataset of ≤15 currently available Bengaluru listings across ≤3 neighborhoods and ≤3 pre-chunked neighborhood guides ready for in-memory BM25 retrieval.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `.gitignore` | Ignore `data/raw/`, `.env`, `data/app_state.db`, `__pycache__/`, `node_modules/`, `.pytest_cache/` |
| `Create` | `requirements.txt` | Python dependencies (`fastapi`, `uvicorn`, `pydantic`, `openai`, `mcp`, `rank-bm25`, `httpx`, `pytest`, `python-multipart`) |
| `Create` | `scripts/__init__.py` | Python package marker |
| `Create` | `scripts/clean_listings.py` | Filters `"Not for rent"`, normalizes schema, strips PII, runs regex PII assertions |
| `Create` | `data/listings_cleaned.json` | Output: ≤15 available, PII-free listings across ≤3 neighborhoods |
| `Create` | `data/neighborhood_guides/guides_chunks.json` | Pre-chunked guides (`300–500` tokens, `50`-token overlap) for the ≤3 neighborhoods |
| `Create` | `tests/test_phase1_data.py` | Unit tests for `"Not for rent"` exclusion, PII regex assertions, and guide chunk schema |

---

## Step-by-Step Execution

### 1. Capture Raw Listings (`data/raw/listings_raw.json`)
- Export/capture up to 25 raw pins from `https://bengaluru.rent/` across at most **3 neighborhoods** (e.g., `Koramangala`, `Indiranagar`, `HSR Layout`) into `data/raw/listings_raw.json` (gitignored).
- Ensure each raw record retains `source_pin_id`, `source_url`, `availability_status`, `neighborhood`, `sub_locality`, `latitude`, `longitude`, `rent_inr`, `deposit_inr`, `bedrooms_bhk`, `sqft`, `furnishing`, `society_name`, `amenities`, and `pet_friendly`.

### 2. Implement `scripts/clean_listings.py`
- **Availability Filter**: Drop any record where `availability_status.lower() != "available"` or text contains `"not for rent"` (case-insensitive).
- **Volume & Neighborhood Cap**: Assert `len(unique_neighborhoods) <= 3` and truncate/select up to **15** records deterministically (sorted by `neighborhood`, `rent_inr`, `source_pin_id`).
- **Amenity Normalization**: Map raw amenity strings to canonical lowercase tokens: `covered_parking`, `lift`, `power_backup`, `balcony`, `gym`, `security`.
- **PII Stripping & Regex Assertions**:
  - Drop keys: `owner_name`, `agent_name`, `phone`, `contact`, `email`, `flat_number`.
  - Run regex assertions on every remaining string field (`society_name`, `sub_locality`, `amenities`, etc.) and fail if any match:
    - Indian phone: `(?:\+91[\-\s]?)?[6-9]\d{9}`
    - Email: `[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}`
    - Flat/door pattern: `\b(?:flat|door|apt)\s*(?:no\.?|#)?\s*[A-Za-z0-9-]+\b`
- **Output Schema (`data/listings_cleaned.json`)**:
  Each record must validate against:
  ```json
  {
    "listing_id": "blr-001",
    "source_pin_id": "pin_8472",
    "source_url": "https://bengaluru.rent/...",
    "availability_status": "available",
    "neighborhood": "Koramangala",
    "sub_locality": "4th Block",
    "latitude": 12.9352,
    "longitude": 77.6245,
    "rent_inr": 34000,
    "deposit_inr": 150000,
    "bedrooms_bhk": 2,
    "sqft": 1150,
    "furnishing": "semi-furnished",
    "society_name": "Oakwood Residency",
    "amenities": ["covered_parking", "lift", "power_backup", "balcony"],
    "pet_friendly": true,
    "scraped_at": "2026-09-01T10:00:00Z",
    "pii_verified_clean": true
  }
  ```

### 3. Curate `data/neighborhood_guides/guides_chunks.json`
- Collect public guide text (Wikipedia + open civic transit summaries) for the **exact same ≤3 neighborhoods** present in `listings_cleaned.json`.
- Chunk each guide into `300–500` token segments (`50`-token overlap) and store as a JSON array in `data/neighborhood_guides/guides_chunks.json`:
  ```json
  [
    {
      "chunk_id": "koramangala-wiki-01",
      "neighborhood": "Koramangala",
      "topic": "transit",
      "source_title": "Koramangala — Wikipedia",
      "source_url": "https://en.wikipedia.org/wiki/Koramangala",
      "section_heading": "Transport and Connectivity",
      "retrieved_at": "2026-09-01",
      "text": "..."
    }
  ]
  ```

---

## Verification & Exit Criteria

Run:
```bash
python -m scripts.clean_listings
pytest tests/test_phase1_data.py -v
```
**Exit Criteria**:
1. `data/listings_cleaned.json` has `1 <= len <= 15` listings, `<= 3` distinct neighborhoods, `100%` `availability_status == "available"`, and `0` PII regex matches.
2. `data/neighborhood_guides/guides_chunks.json` covers all neighborhoods in `listings_cleaned.json`, and every chunk has a non-empty `chunk_id`, `source_title`, `source_url`, `section_heading`, and `text`.
3. `data/raw/` is ignored by `git status`.
