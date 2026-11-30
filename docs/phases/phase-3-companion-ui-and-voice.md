# Phase 3 — Companion UI & Voice Integration

**Goal**: Build the 5-panel Vite + React + TypeScript Companion UI wired to the FastAPI backend with Whisper voice capture, live transcript, delta badges, neighborhood snapshots, citations, and booking/email delivery.

---

## File Boundary (`Create` / `Modify`)

| Action | Path | Purpose |
| :--- | :--- | :--- |
| `Create` | `frontend/package.json` | Vite, React 18, TypeScript, Tailwind CSS, Lucide icons |
| `Create` | `frontend/index.html` | App shell |
| `Create` | `frontend/vite.config.ts` | Vite config |
| `Create` | `frontend/tsconfig.json` | TypeScript strict config |
| `Create` | `frontend/.env.example` | `VITE_API_URL=http://localhost:8000` |
| `Create` | `frontend/src/types.ts` | TypeScript interfaces mirroring `backend/models.py` |
| `Create` | `frontend/src/api.ts` | Typed `fetch` wrappers for `/api/session`, `/api/transcribe`, `/api/chat`, `/api/book` |
| `Create` | `frontend/src/App.tsx` | 5-panel layout + session initialization |
| `Create` | `frontend/src/components/VoiceRecorder.tsx` | Mic toggle (`MediaRecorder` `audio/webm`), live transcript display, + text input fallback |
| `Create` | `frontend/src/components/ShortlistCards.tsx` | Cards with rent, BHK, sqft, amenities, and `Added`/`Kept` delta badges (removed items shown briefly in a collapsible "Dropped" note) |
| `Create` | `frontend/src/components/NeighborhoodPanel.tsx` | Per-listing OSM snapshot (nearest metro + amenities) & RAG safety/area notes; `"Data unavailable"` badge on missing data |
| `Create` | `frontend/src/components/SourcesPanel.tsx` | Clickable RAG citations (`source_title`, `section_heading`, `source_url`, excerpt) + live MCP call trace badge |
| `Create` | `frontend/src/components/BookingPanel.tsx` | Selected listing, slot, `PS-YYYY-XXXX` confirmation code, `recipient_email` input, and `"Email Shortlist PDF"` / retry button |

---

## Step-by-Step Execution

1. **Initialize Frontend**: Scaffold `frontend/` with Vite + React + TypeScript + Tailwind CSS.
2. **Voice Capture (`VoiceRecorder.tsx`)**:
   - Request mic via `navigator.mediaDevices.getUserMedia({ audio: true })` and record `audio/webm` (fallback `audio/mp4`).
   - On stop, upload blob to `POST /api/transcribe`, display returned `transcript` in the **Live Transcript** pane, and automatically submit to `POST /api/chat` (unless transcript is empty).
   - Provide a visible text input fallback for accessibility and quick testing.
3. **5-Panel State Binding (`App.tsx`)**:
   - Store `SessionState`, `sources`, `mcp_trace`, and `diff` in React state.
   - Clicking a shortlist card updates the active listing in `NeighborhoodPanel.tsx`.
   - When `diff.added` is non-empty, highlight newly added cards with an `"Added"` badge; unchanged cards keep `"Kept"`.
4. **Booking & Email (`BookingPanel.tsx`)**:
   - Collect `recipient_email` in a dedicated UI input field (never sent to `/api/chat` or stored in `SessionState`), and call `POST /api/book` on submit or retry.

---

## Verification & Exit Criteria

Run:
```bash
cd frontend && npm install && npm run build
```
**Exit Criteria**:
1. `npm run build` succeeds with zero TypeScript errors.
2. Manual smoke test against local FastAPI: mic recording -> live transcript -> constraint confirmation -> shortlist cards + OSM snapshot + RAG citations -> voice delta edit -> booking confirmation code rendered in UI.
