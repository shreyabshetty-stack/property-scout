# Phase 4 — n8n Workflow Automation (PDF + Email)

**Goal**: Implement the n8n workflow that compiles a confirmed shortlist into a PII-free PDF and emails it to the user, invoked asynchronously by `backend/n8n_client.py`.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `backend/n8n_client.py` | Async `httpx` client calling `N8N_WEBHOOK_URL` with `X-Webhook-Secret` header and 10s timeout |
| `Create` | `n8n/shortlist_pdf_email_workflow.json` | Exported n8n workflow (Webhook -> Auth Check -> HTML-Escaped Code Node -> Gotenberg/PDF -> SMTP -> Respond) |
| `Modify` | `backend/app.py` | Wire `BackgroundTasks.add_task(send_shortlist_email, ...)` in `POST /api/book` |
| `Create` | `tests/test_phase4_n8n.py` | Unit tests for webhook header auth, HTML escaping, non-blocking booking response, and n8n failure handling |

---

## Step-by-Step Execution

### 1. Implement `backend/n8n_client.py`
- Send `POST` to `N8N_WEBHOOK_URL` with header `X-Webhook-Secret: <N8N_WEBHOOK_SECRET>` and `timeout=10.0`.
- Payload excludes all listing/owner PII; includes `session_id`, `recipient_email`, `preferences`, `shortlist[]`, `citations[]`, and `booking`.
- **Zero-PII Logging**: Never log `recipient_email` in application logs; log only `session_id` and HTTP status code.
- **Non-Blocking Dispatch**: `POST /api/book` commits `SessionState.booking` and returns `confirmation_code` immediately, scheduling `n8n_client.send_shortlist_email(...)` via FastAPI `BackgroundTasks`. If `recipient_email` is submitted later via `"Email Shortlist PDF"` retry in `BookingPanel`, `POST /api/book` re-triggers the background task.

### 2. Build & Export `n8n/shortlist_pdf_email_workflow.json`
1. **Webhook Node** (`POST /webhook/property-scout-shortlist`, `responseMode: "onReceived"` -> immediately returns `202 Accepted` or responds after validation).
2. **IF Node (Auth Check)**: Verify `$json.headers['x-webhook-secret'] === $env.N8N_WEBHOOK_SECRET`; reject `401` otherwise.
3. **Code Node (HTML Builder)**:
   - Escape all user-supplied strings (`preferences.commute_point`, `must_haves`, `society_name`) using an `escapeHtml()` helper to prevent HTML/XSS injection.
   - Render shortlist table (Society, Area, Rent, BHK, Amenities, Nearest Metro), RAG citations, and Booking Confirmation Code.
4. **HTTP Request Node -> Gotenberg** (or n8n HTML-to-PDF community node): Convert rendered HTML to `property-scout-shortlist.pdf`.
5. **Send Email Node (SMTP)**: Attach `property-scout-shortlist.pdf` and send to `recipient_email`.

---

## Verification & Exit Criteria

Run:
```bash
pytest tests/test_phase4_n8n.py -v
```
**Exit Criteria**:
1. `POST /api/book` returns `200 OK` with `PS-YYYY-XXXX` even if the n8n webhook is unreachable.
2. Live test with n8n delivers a readable, PII-free `property-scout-shortlist.pdf` to a test inbox.
3. `n8n/shortlist_pdf_email_workflow.json` is exported and committed.
