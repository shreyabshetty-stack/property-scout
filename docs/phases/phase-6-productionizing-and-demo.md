# Phase 6 — Productionizing, Security Hardening, Deployment & Demo

**Goal**: Containerize and deploy the backend + `open-streetmap-mcp` to Render and frontend to Vercel over HTTPS, harden quotas/security, complete `README.md`, and record the 5-minute demo video.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `Dockerfile` | Python 3.11 + Node.js 20 (for `npx @jagan-shanmugam/open-streetmap-mcp`), installs `requirements.txt`, starts `uvicorn backend.app:app` |
| `Create` | `render.yaml` | Render Web Service config + persistent disk mount for `/app/data/app_state.db` |
| `Create` | `frontend/vercel.json` | SPA rewrite rule + `VITE_API_URL` build config |
| `Create` | `.env.example` | Complete environment variable template |
| `Create` | `README.md` | Architecture diagram, local/cloud setup, MCP integration, dataset cleaning, `pytest evals/` guide |

---

## Production Hardening Checklist

1. **Security & Abuse Controls**:
   - `POST /api/transcribe`: Enforce `5 MB` max upload size and `60s` max audio duration (`413 Payload Too Large` otherwise).
   - **Per-Session Rate/Turn Cap**: Limit each `session_id` to `30` `/api/chat` turns and `10` `/api/transcribe` calls per hour (`429 Too Many Requests`).
   - **n8n Webhook Auth**: Enforce `X-Webhook-Secret` header match and HTML-escaping in the n8n Code Node.
   - **CORS**: Restrict `CORS_ORIGINS` strictly to `localhost:5173` and the production Vercel URL.
2. **Container & Persistence (`Dockerfile` + `render.yaml`)**:
   - Single Docker image includes Python 3.11 + Node.js 20 so `open-streetmap-mcp` runs cleanly as a `stdio` subprocess inside the backend container.
   - Mount a Render persistent disk at `/app/data` for `app_state.db` (or run single-worker Uvicorn `--workers 1` so SQLite locks never contend).
3. **Final Pre-Submission Verification**:
   - Run full test & eval suite: `pytest tests/ evals/ -v`
   - Verify live HTTPS URLs: `curl https://<render-backend>/api/health` and test mic recording on Vercel HTTPS URL.

---

## 5-Minute Demo Video Script

1. **0:00–0:45 — Architecture & Data**: Briefly show `README.md`, cleaned ≤15 listings (`"Not for rent"` excluded, zero PII), and `GET /api/health` showing `open-streetmap-mcp` tools loaded.
2. **0:45–1:45 — Voice Preference Collection**: Click mic -> speak `"I'm looking for a 2BHK in Koramangala, budget 35k, need parking, close to a metro station"` -> show live transcript + constraint confirmation -> generate shortlist.
3. **1:45–2:30 — Voice Delta Refinement**: Speak `"Drop anything above 40k"` / `"Add one more option with a balcony"` -> show only the affected card changes while kept cards remain untouched.
4. **2:30–3:30 — Grounded Explanation & Sources**: Ask `"Why did you pick this one?"` and `"What's this area actually like?"` -> show Neighborhood Snapshot (OSM MCP distances) and Sources/References panel with clickable citations.
5. **3:30–4:15 — Site-Visit Booking & n8n Email**: Speak `"Book a visit for the first one tomorrow at 4 PM"`, enter email in `BookingPanel`, show `PS-YYYY-XXXX` confirmation code and received PDF email.
6. **4:15–5:00 — Runnable AI Evals**: Run `pytest evals/ -v` in terminal and show all 3 evals passing.
