# 00 — Overview, Scope & Requirements

## 1. Objective

Build **The Property Scout**, a voice-first AI property scout for Bengaluru that:
1. Understands a renter or buyer's spoken preferences through conversational voice input.
2. Shortlists real, currently available property listings from a cleaned dataset.
3. Grounds every neighborhood, transit, and amenity claim in real external tools (OpenStreetMap MCP) and curated public sources (RAG with explicit citations).
4. Supports surgical, delta-only shortlist refinements via voice commands.
5. Explains shortlist decisions and area character with grounded evidence, explicitly stating uncertainty when data is missing.
6. Books a site-visit slot via voice and triggers an n8n workflow that compiles the shortlist into a PDF and emails it to the user.

---

## 2. Problem Statement & Core Value Proposition

Renters and buyers do not struggle to find raw listings—they struggle to judge whether a listing fits their actual life:
- Is the commute to their workplace/commute point realistic?
- Is the neighborhood safe at night, and what is it actually like to live there?
- Is the extra rent worth the extra room or amenities?

Existing portals return static filter lists with generic or unverified descriptions. **The Property Scout** replaces static browsing with an interactive, verifiable, voice-driven decision assistant.

---

## 3. Scope Constraints (Hard Boundaries)

| Dimension | Constraint | Rationale |
| :--- | :--- | :--- |
| **City** | Bengaluru only | Keeps geodata, transit, and neighborhood guides bounded |
| **Listings Dataset** | Max **15 listings**, scraped and cleaned from `https://bengaluru.rent/` | Ensures manual PII verification and high data quality |
| **Neighborhoods** | Max **3 neighborhoods** with guide data (e.g., Koramangala, Indiranagar, HSR Layout) | Deep, well-cited RAG coverage over broad shallow coverage |
| **Listing Eligibility** | Only pins marked as **currently available** (`Not for rent` transparency pins excluded) | Prevents recommending non-rentable reference pins |
| **PII Policy** | **Zero PII** (no owner/agent names, phone numbers, emails) in dataset, UI, or logs | Privacy & compliance |
| **Focus** | Quality, grounding, and verifiability over inventory coverage | Matches evaluation rubric |

---

## 4. Non-Goals (Out of Scope)

- Multi-city support or live real-time crawling on every user query.
- Payment processing, legal lease generation, or real-world calendar integration with actual landlords (site-visit booking generates a structured booking slot + confirmation code in the application state).
- Custom MCP server development from scratch (must wire the existing OpenStreetMap MCP server into the orchestration layer).
- Full-duplex telephony/SIP calling (voice input via browser microphone + Speech-to-Text with optional TTS playback is sufficient).

---

## 5. Evaluation Rubric Alignment

| Criterion | Weight | Primary Spec Coverage |
| :--- | :---: | :--- |
| **Voice UX & Intent Handling** | 25% | [04-voice-and-agent-spec.md](04-voice-and-agent-spec.md) |
| **MCP Usage & System Design** | 20% | [01-system-architecture.md](01-system-architecture.md), [02-data-and-mcp-spec.md](02-data-and-mcp-spec.md) |
| **AI Evals & Iteration Depth** | 20% | [06-evals-and-testing-spec.md](06-evals-and-testing-spec.md) |
| **Grounding & RAG Quality** | 15% | [03-rag-and-grounding-spec.md](03-rag-and-grounding-spec.md) |
| **Workflow Automation (n8n)** | 10% | [05-companion-ui-and-n8n-spec.md](05-companion-ui-and-n8n-spec.md) |
| **Deployment & Code Quality** | 10% | [07-implementation-plan.md](07-implementation-plan.md) |

---

## 6. Required Deliverables

1. **Deployed Application Link**: Publicly accessible URL with working voice input, companion UI, MCP, RAG, and booking flow.
2. **5-Minute Demo Video** demonstrating:
   - Voice-based preference collection
   - Voice-based shortlist edit (delta-only update)
   - Explanation (`"Why this one?"`) with grounded reasoning
   - Sources / References view in the UI
   - OpenStreetMap MCP call execution
   - At least one runnable AI evaluation executing
   - Site-visit booking + n8n PDF email trigger
3. **Git Repository** containing:
   - `README.md` (architecture + local/cloud setup)
   - MCP integration documentation
   - Scraped & cleaned dataset + collection/cleaning scripts
   - Runnable evaluation suite + instructions
   - Sample test transcripts
