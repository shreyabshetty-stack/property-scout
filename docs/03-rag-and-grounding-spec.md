# 03 — Neighborhood RAG & Grounding Specification

## 1. Purpose & Scope

RAG (Retrieval-Augmented Generation) is strictly scoped to:
1. **Neighborhood practical guidance**: Safety notes, walkability, traffic/transit character, noise/nightlife, water/power reliability, and general living experience.
2. **Explanations & justifications** for shortlist decisions when answering questions like `"What's this area actually like to live in?"` or `"Why did you pick this one?"`.

**Scope Cap**: Maximum **3 neighborhoods** (matching the listings dataset, e.g., `Koramangala`, `Indiranagar`, `HSR Layout`).

---

## 2. Source Curation & Ingestion

### 2.1 Approved Public Sources
- Wikipedia neighborhood articles (e.g., `Koramangala`, `Indiranagar`, `HSR Layout`)
- Open civic/city guides, public transit portals (Namma Metro / BMTC route summaries), or openly licensed Bengaluru neighborhood guides
- **Prohibited**: Unverified social media rumors, private blogs with PII, or LLM-generated synthetic "guides"

### 2.2 Chunking & Metadata Schema
Each document is split into semantic sections (`300–500` tokens, `50`-token overlap) and stored in ChromaDB/FAISS with mandatory citation metadata:

```json
{
  "chunk_id": "koramangala-wiki-03",
  "neighborhood": "Koramangala",
  "topic": "transit | safety | character | amenities",
  "source_title": "Koramangala — Wikipedia",
  "source_url": "https://en.wikipedia.org/wiki/Koramangala",
  "section_heading": "Transport and Connectivity",
  "retrieved_at": "2026-09-01",
  "text": "Koramangala is connected via Intermediate Ring Road and Sarjapur Road..."
}
```

---

## 3. Retrieval & Citation Contract

1. **Metadata Filtering**: Always filter retrieval by `neighborhood == listing.neighborhood` (or requested neighborhood) with `top_k = 4` and minimum similarity threshold.
2. **Mandatory Citations**:
   - Every neighborhood claim in the LLM output must include an inline citation key (e.g., `[koramangala-wiki-03]`) mapped to `{ source_title, source_url, section_heading, excerpt }` in the response's `sources` array.
   - **Voice vs. UI Split**: Voice responses may summarize concisely (`"Koramangala has strong bus connectivity along Inner Ring Road, though it does not have a metro station inside the neighborhood itself"`), while the **Companion UI Sources panel** displays the full clickable citation and excerpt.
3. **Anti-Hallucination & Uncertainty Rules**:
   - System prompt instructs the synthesis model: *"Use ONLY the retrieved RAG chunks for neighborhood character/safety claims and ONLY OpenStreetMap MCP results for distances/POIs. If a topic (e.g., late-night street lighting in 6th Block) is not covered in the retrieved chunks, explicitly state: 'I don't have verified source data on [topic] for this area.'"*
   - Never fall back to parametric LLM knowledge for neighborhood claims.
