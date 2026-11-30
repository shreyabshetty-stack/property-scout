# 05 — Companion UI & n8n Workflow Specification

## 1. Companion UI Requirements

The UI is a single-page responsive web application containing **five mandatory panels**:

| Panel | Contents & Behavior |
| :--- | :--- |
| **1. Microphone & Live Transcript** | Push-to-talk / toggle mic button with recording indicator, real-time STT transcript display, and conversation log (user utterances + agent spoken replies). |
| **2. Shortlist Cards** | Displays active shortlisted listings: Society name, Neighborhood/Sub-locality, Rent (`₹/mo`), Bedrooms (`BHK`), Sqft, Furnishing, Key amenities, and a visual badge for newly added/updated items on delta edits. |
| **3. Neighborhood Snapshot (per listing)** | Expandable/selectable panel per listing showing **OpenStreetMap MCP** data: nearest metro station + distance/walk time, nearby pharmacies/groceries/parks, plus **RAG** safety & area notes. Shows explicit `"Data unavailable"` badge if OSM/RAG lacked data. |
| **4. Sources / References** | Dedicated section listing every citation ID referenced in the current shortlist/explanation (`source_title`, `section_heading`, clickable `source_url`, and retrieved excerpt) plus an MCP call indicator showing live OpenStreetMap tool usage. |
| **5. Visit-Confirmation Panel** | Appears once a site visit is booked: Listing name, scheduled date/time slot, generated **Confirmation Code** (`PS-XXXX-XXXX`), and `"Email Shortlist PDF"` status/trigger button. |

---

## 2. Backend-to-Frontend API Contract

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/api/session` | `POST` | Create a new `session_id` with empty `SessionState`. |
| `/api/transcribe` | `POST` | Accept `multipart/form-data` audio blob; return `{ "transcript": "..." }`. |
| `/api/chat` | `POST` | Accept `{ "session_id", "message" }`; return updated `SessionState`, `reply_text`, `sources[]`, `mcp_trace[]`, and `diff` (`added[]`, `removed[]`, `kept[]`). |
| `/api/book` | `POST` | Confirm site-visit booking and optionally trigger n8n email workflow. |
| `/api/health` | `GET` | Verify backend, RAG index, and OpenStreetMap MCP subprocess health. |

---

## 3. n8n Workflow Specification (PDF + Email)

### 3.1 Trigger & Payload
- **Trigger**: n8n **Webhook Node** (`POST /webhook/property-scout-shortlist`), invoked by the FastAPI backend when the user confirms a booking or requests their shortlist by email.
- **Payload**:
```json
{
  "session_id": "uuid-v4",
  "recipient_email": "renter@example.com",
  "preferences": { "bhk": 2, "max_rent_inr": 35000, "neighborhoods": ["Koramangala"] },
  "shortlist": [
    {
      "listing_id": "blr-001",
      "society_name": "Oakwood Residency",
      "neighborhood": "Koramangala",
      "rent_inr": 34000,
      "bedrooms_bhk": 2,
      "amenities": ["covered_parking", "lift"],
      "nearest_metro": "Indiranagar Metro (1.8 km)",
      "citations": ["https://en.wikipedia.org/wiki/Koramangala"]
    }
  ],
  "booking": {
    "listing_id": "blr-001",
    "slot_iso": "2026-09-18T16:00:00+05:30",
    "confirmation_code": "PS-2026-8421"
  }
}
```

### 3.2 Workflow Nodes
1. **Webhook** (`POST`) — Receives JSON payload; validates `recipient_email` and non-empty `shortlist`.
2. **Code / Function Node (HTML Builder)** — Renders a clean, PII-free HTML summary containing:
   - User constraints
   - Shortlist table (Society, Area, Rent, BHK, Amenities, Nearest Metro)
   - Grounded neighborhood notes + source URLs
   - Site-visit booking slot & confirmation code (if booked)
3. **HTML-to-PDF Node** (or Gotenberg / Puppeteer / n8n PDF community node / external PDF API) — Converts HTML into `property-scout-shortlist.pdf`.
4. **Email Node (SMTP / Gmail)** — Sends email to `recipient_email` with `property-scout-shortlist.pdf` attached.
5. **Respond to Webhook** — Returns `{ "status": "sent", "confirmation_code": "..." }` to the FastAPI backend.

### 3.3 Export & Versioning
- Export the n8n workflow JSON to `n8n/shortlist_pdf_email_workflow.json` in the Git repository so evaluators can inspect and import it directly.
