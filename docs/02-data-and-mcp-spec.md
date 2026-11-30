# 02 — Data Pipeline & OpenStreetMap MCP Specification

## 1. Listings Dataset (`bengaluru.rent`)

### 1.1 Collection & Filtering Rules
- **Source**: `https://bengaluru.rent/`
- **Volume Cap**: Maximum **15 listings** in the final cleaned dataset (`data/listings_cleaned.json`).
- **Neighborhood Cap**: Maximum **3 neighborhoods** (e.g., `Koramangala`, `Indiranagar`, `HSR Layout`).
- **Availability Filter (CRITICAL)**:
  - `bengaluru.rent` contains resident-submitted rent-transparency pins explicitly marked `"Not for rent"`.
  - **Rule**: Exclude every pin marked `"Not for rent"` or lacking an active available status. Only pins explicitly marked as currently available enter `listings_cleaned.json`.
  - Every record must retain `source_url` / `source_pin_id` so evaluations can trace it back to the scraped raw snapshot.

### 1.2 PII Scrubbing Pipeline (CRITICAL)
No PII may touch the cleaned dataset, UI, LLM prompts, or application logs.
- **PII Fields to Strip Immediately at Scrape/Clean Time**:
  - Owner / broker / resident names
  - Phone numbers (regex: `+91`, 10-digit Indian mobile patterns, landline patterns)
  - Email addresses
  - Exact flat/door numbers or personal social handles
- **Two-Stage Verification**:
  1. Automated scrubber script (`scripts/clean_listings.py`) strips contact fields and runs regex PII assertions on all remaining text fields (`description`, `society_name`, `raw_notes`).
  2. Manual audit of all ≤15 records before committing `data/listings_cleaned.json` to Git.
- **Git Hygiene**: Do NOT commit raw uncleaned scrapes containing PII (`data/raw/` must be in `.gitignore`). Commit only `data/listings_cleaned.json` and the cleaning script.

### 1.3 Cleaned Listing Schema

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

---

## 2. OpenStreetMap MCP Integration

### 2.1 Server Details
- **Repository**: `https://github.com/jagan-shanmugam/open-streetmap-mcp`
- **Role**: Provides structured, queryable geodata (nearby amenities, transit points, POIs, distances) around each listing's `(latitude, longitude)`.
- **Constraint**: Must be wired into the **orchestration layer** as a real MCP client calling the MCP server—not mocked or bypassed with hardcoded distances.

### 2.2 Orchestration Wiring
1. **Transport**: Backend spawns `open-streetmap-mcp` as a managed subprocess over `stdio` (or connects via SSE if hosted separately) using the official `mcp` Python SDK (`ClientSession`, `stdio_client`).
2. **Startup Discovery**: On backend startup, call `session.list_tools()` to discover available OSM tools (e.g., `find_nearby_places`, `geocode_address`, `get_route_distance` / `search_amenities` — exact tool names discovered dynamically from `list_tools()`).
3. **Runtime Invocation**:
   - Triggered when evaluating candidate listings for:
     - Nearest metro station / bus stop (`highway=bus_stop`, `railway=station` / `station=subway`)
     - Daily-life amenities within `500m–1000m` (groceries, pharmacies, parks, hospitals, gyms)
     - Commute feasibility check relative to the user's stated `commute_point`
   - **Caching**: Cache MCP responses in memory / SQLite keyed by `(listing_id, query_type, radius_m)` with a TTL (e.g., 24 hours) so repeated refinements ("drop above 40k") do not hammer Overpass/OSM APIs.
   - **Observability**: Log every MCP tool call (`tool_name`, `arguments`, `latency_ms`, `result_count`) with zero PII so the demo and `README.md` can clearly show live MCP execution.

### 2.3 Commute & Distance Grounding Rules
- **Walking Time Estimate**: Derive from OSM distance using a conservative `80 m/min` (`4.8 km/h`) walking speed, or direct routing tool output if provided by the MCP server.
- **No Guessing**: If OSM returns zero metro stations within `3000m` or times out, report `"No metro station found within 3 km in OpenStreetMap"` or `"OSM data unavailable"`—never estimate from LLM prior knowledge.
