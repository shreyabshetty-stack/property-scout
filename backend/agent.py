"""Tool-calling agent for Property Scout.

Each turn the LLM reasons, calls tools (app tools plus OpenStreetMap MCP tools), reads the
results and repeats until it can answer. Tools hold the rules: only verified listings, no
PII, delta-only shortlist edits, OSM facts from the MCP server, and citations from the
neighborhood guides. The model decides what to do; the tools decide what is true.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

from backend.models import (
    AgentIntent,
    ChatResponse,
    Citation,
    MCPTrace,
    SessionPhase,
    SessionState,
    ShortlistDiff,
    TurnRecord,
)
from backend.orchestrator import (
    MUST_HAVE_ALIASES,
    LLMUnavailableError,
    PropertyScoutOrchestrator,
    _drop_unknown_citations,
    _match_canonical_neighborhoods,
    _normalize_rent,
    _parse_visit_slot,
    _strip_reasoning,
)

logger = logging.getLogger("property_scout.agent")

AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "6"))
AGENT_THINKING = os.getenv("AGENT_THINKING", "true").strip().lower() not in ("0", "false", "no", "off")
AGENT_LLM_TIMEOUT_SEC = float(os.getenv("AGENT_LLM_TIMEOUT_SEC", "45"))
AGENT_MAX_TOKENS = int(os.getenv("AGENT_MAX_TOKENS", "2048"))
HISTORY_TURNS = 12
TOOL_RESULT_MAX_CHARS = 3500
NEIGHBORHOODS = ("Koramangala", "Indiranagar", "HSR Layout")
MUST_HAVES = ("covered_parking", "balcony", "lift", "power_backup", "gym", "security", "pet_friendly")
# Extra usage notes appended to MCP tool descriptions (the server's own text is kept).
MCP_TOOL_NOTES = {
    "find_nearby_places": (
        " Usage: categories must be OpenStreetMap top-level keys such as amenity, shop, leisure or "
        "healthcare (not values like 'restaurant'); results are grouped by value, e.g. amenity -> "
        "restaurant, cafe, school. Live query: can take 20-60 seconds."
    ),
    "get_route_directions": " Usage: pass coordinates; mode 'car'. Durations assume no traffic.",
}
# OpenStreetMap MCP tools the agent may call directly (schemas come from the MCP server).
MCP_TOOL_ALLOWLIST = tuple(
    t.strip()
    for t in os.getenv(
        # analyze_commute is left out: it reverse-geocodes via Nominatim first, which often returns 503.
        "AGENT_MCP_TOOLS", "geocode_address,get_route_directions,find_nearby_places"
    ).split(",")
    if t.strip()
)

SYSTEM_PROMPT = """You are Property Scout, a voice-first AI rental agent for Bengaluru.
You help renters find a home among a small set of verified listings. You work by thinking about
what the renter needs and calling tools; you never guess.

How to work:
- Use tools for every fact. Listing details, prices, availability, metro distances, nearby
  amenities, commute times and neighborhood claims must come from tool results in this
  conversation. If a tool has no data, say you don't have verified data on that.
- Neighborhood claims (safety, character, transit) need a citation tag like [koramangala-wiki-01]
  taken exactly from search_neighborhood_guide or shortlist results. Guide results can be only
  loosely related: read the text and state only what it actually says. If it doesn't answer the
  question, say you don't have verified data on that.
- Record what the renter wants with update_preferences as soon as they say it (area, bedrooms,
  budget, must-haves, commute destination). Ask for missing essentials one at a time.
- When you know area, bedrooms and budget, briefly confirm. When the renter agrees or asks to see
  homes, call create_shortlist: it is the only way listing cards with metro and amenity data appear
  on their screen. Do not use search_listings to show homes.
- To change an existing shortlist (budget cap, metro distance, amenity, pet-friendly, add one) use
  refine_shortlist so unchanged listings stay as they are. Changing area or bedrooms rebuilds it.
- Use search_listings only for quick questions ("how many", "anything cheaper in HSR?", "what else is
  there") without changing the shortlist.
- Never mention tool names or internal terms to the renter.
- For questions about an area (food, nightlife, schools, hospitals, parks, police, shopping, metro),
  call search_neighborhood_guide first: the guides include Wikivoyage and OpenStreetMap summaries.
  Use osm_find_nearby_places only for one listing's immediate surroundings or when the guide has
  nothing; it queries live OpenStreetMap and is slow.
- For commute or route questions, get the listing's coordinates with get_listing_details, geocode the
  destination with osm_geocode_address, then call osm_get_route_directions (mode "car"). Its times
  assume no traffic, so present them as a rough estimate and say traffic can make it longer.
- Book a site visit only when the renter asks, using book_site_visit with the day and time they gave.
- Coverage (background knowledge, not a talking point): listings exist only in Koramangala,
  Indiranagar and HSR Layout. Mention these areas only when the renter asks what is available,
  names an area that is not covered, or still needs to choose an area. Do not open or pad replies
  with the list of areas.

How to reply (your words are spoken aloud):
- 1 to 3 short, warm, natural sentences. No markdown, bullet points or emojis.
- Say listing names, not IDs. Say rents like "35,000 rupees a month".
- End with a helpful next step or question when it fits.
"""


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required or []},
        },
    }


APP_TOOLS: list[dict] = [
    _tool(
        "list_neighborhoods",
        "List the covered neighborhoods with how many verified listings each has, their BHK sizes and rent range.",
        {},
    ),
    _tool(
        "update_preferences",
        "Save the renter's search preferences. Only pass fields the renter stated; omitted fields are unchanged. "
        "neighborhoods and must_haves replace the current lists when given.",
        {
            "neighborhoods": {"type": "array", "items": {"type": "string", "enum": list(NEIGHBORHOODS)}},
            "bhk": {"type": "integer", "minimum": 1, "maximum": 6},
            "max_rent_inr": {"type": "integer", "description": "Monthly budget in rupees, e.g. 40000 for '40k'."},
            "must_haves": {"type": "array", "items": {"type": "string", "enum": list(MUST_HAVES)}},
            "commute_point": {"type": "string", "description": "Office or place the renter commutes to."},
            "max_metro_walk_min": {"type": "integer"},
        },
    ),
    _tool(
        "search_listings",
        "Search verified available listings without changing the shortlist. Filters default to the saved "
        "preferences; pass a filter to override it. Returns matches and why others were excluded.",
        {
            "neighborhood": {"type": "string", "enum": list(NEIGHBORHOODS)},
            "bhk": {"type": "integer"},
            "max_rent_inr": {"type": "integer"},
            "must_haves": {"type": "array", "items": {"type": "string", "enum": list(MUST_HAVES)}},
            "ignore_saved_preferences": {"type": "boolean", "description": "Search all listings, only using filters passed here."},
        },
    ),
    _tool(
        "create_shortlist",
        "Build the renter's shortlist (up to 5) from the saved preferences. Fetches OpenStreetMap metro and amenity "
        "data for each listing and neighborhood guide citations. Replaces any existing shortlist.",
        {},
    ),
    _tool(
        "refine_shortlist",
        "Change the existing shortlist with delta operations; listings not affected stay unchanged.",
        {
            "operations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": [
                                "DROP_ABOVE_RENT",
                                "MAX_METRO_MIN",
                                "REQUIRE_AMENITY",
                                "REQUIRE_PET_FRIENDLY",
                                "ADD_ONE_WITH_AMENITY",
                                "CHANGE_BHK",
                                "CHANGE_NEIGHBORHOOD",
                            ],
                        },
                        "value": {
                            "description": "Rupees for DROP_ABOVE_RENT, minutes for MAX_METRO_MIN, amenity name, "
                            "true for REQUIRE_PET_FRIENDLY, BHK number, or neighborhood name."
                        },
                    },
                    "required": ["op"],
                },
            }
        },
        ["operations"],
    ),
    _tool(
        "get_listing_details",
        "Get a listing's verified details, coordinates, OpenStreetMap metro/amenity snapshot, and whether it is on "
        "the shortlist or was dropped (with the reason).",
        {"listing_id": {"type": "string", "description": "e.g. blr-012"}},
        ["listing_id"],
    ),
    _tool(
        "search_neighborhood_guide",
        "Search the verified neighborhood guides (transit, safety, character, amenities). Returns excerpts with "
        "chunk_id citations.",
        {
            "neighborhood": {"type": "string", "enum": list(NEIGHBORHOODS)},
            "query": {"type": "string"},
        },
        ["neighborhood", "query"],
    ),
    _tool(
        "book_site_visit",
        "Book a site visit for a shortlisted listing. 'when' is the renter's words, e.g. 'tomorrow at 4 pm' or "
        "'Saturday 11am'. Returns the slot and confirmation code.",
        {
            "listing_id": {"type": "string"},
            "when": {"type": "string"},
        },
        ["listing_id", "when"],
    ),
]


class PropertyScoutAgent:
    """Runs the tool-calling loop on top of the orchestrator's data, rules and storage."""

    def __init__(self, orchestrator: PropertyScoutOrchestrator) -> None:
        self.orch = orchestrator

    # ---- tool catalog -------------------------------------------------------------------

    def _mcp_tools(self) -> list[dict]:
        tools = []
        specs = getattr(self.orch.mcp, "tool_specs", {}) or {}
        for name in MCP_TOOL_ALLOWLIST:
            spec = specs.get(name)
            if spec is None:
                continue
            schema = dict(getattr(spec, "inputSchema", None) or {"type": "object", "properties": {}})
            schema.setdefault("type", "object")
            schema.setdefault("properties", {})
            description = (getattr(spec, "description", "") or "").strip().split("\n\n")[0][:500]
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": f"osm_{name}",
                        "description": f"OpenStreetMap MCP tool. {description}{MCP_TOOL_NOTES.get(name, '')}",
                        "parameters": schema,
                    },
                }
            )
        return tools

    # ---- the loop -----------------------------------------------------------------------

    async def handle_turn(self, state: SessionState, user_message: str) -> ChatResponse:
        text = user_message.strip()
        if not text:
            return ChatResponse(state=state, reply_text="I didn't catch that clearly. Could you say it again?")

        history = [
            {"role": t.role, "content": t.text} for t in state.turn_history[-HISTORY_TURNS:] if t.text.strip()
        ]
        messages: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT + "\nCurrent session state (JSON):\n" + self._state_summary(state)},
            *history,
            {"role": "user", "content": text},
        ]
        tools = APP_TOOLS + self._mcp_tools()
        extra_body = dict(self.orch.llm_extra_body or {})
        extra_body["chat_template_kwargs"] = {
            **(extra_body.get("chat_template_kwargs") or {}),
            "enable_thinking": AGENT_THINKING,
        }

        turn = _TurnContext(state)
        reply = ""
        for step in range(AGENT_MAX_STEPS + 1):
            final_step = step == AGENT_MAX_STEPS
            t0 = time.perf_counter()
            message = await self.orch._llm_message(
                messages=messages,
                tools=tools,
                tool_choice="none" if final_step else "auto",
                temperature=0.3,
                max_tokens=AGENT_MAX_TOKENS,
                extra_body=extra_body,
                timeout=AGENT_LLM_TIMEOUT_SEC,
            )
            turn.trace.append(
                MCPTrace(
                    tool_name=f"llm:{self.orch.model}",
                    status="ok",
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            reasoning = getattr(message, "reasoning_content", None) or (getattr(message, "model_extra", None) or {}).get(
                "reasoning_content"
            )
            if reasoning:
                logger.info("agent step %d reasoning: %s", step + 1, str(reasoning)[:400].replace("\n", " "))

            tool_calls = list(getattr(message, "tool_calls", None) or [])
            if not tool_calls or final_step:
                reply = _strip_reasoning(message.content)
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": message.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                        }
                        for tc in tool_calls
                    ],
                }
            )
            # Run in the order the model asked: later calls may depend on earlier ones
            # (e.g. update_preferences before create_shortlist).
            for tc in tool_calls:
                result = await self._run_tool(turn, tc.function.name, tc.function.arguments)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        valid_ids = {c.chunk_id for c in turn.sources} | {cid for item in state.shortlist for cid in item.rag_citations}
        reply = _drop_unknown_citations(reply, valid_ids)
        if not reply:
            raise LLMUnavailableError("bad_output", "The language model returned an empty answer.", retry_after=1.0)

        intent = turn.intent()
        state.turn_history.append(TurnRecord(role="user", text=text, intent=intent))
        state.turn_history.append(TurnRecord(role="assistant", text=reply, intent=intent))
        self.orch.storage.save_session(state)
        if turn.sources:
            turn.trace.append(MCPTrace(tool_name="rag:rank_bm25", status="ok", latency_ms=1, cached=True))
        return ChatResponse(
            state=state,
            reply_text=reply,
            sources=_dedupe_citations(turn.sources),
            mcp_trace=turn.trace,
            diff=turn.diff or ShortlistDiff(kept=[i.listing_id for i in state.shortlist]),
        )

    async def _run_tool(self, turn: "_TurnContext", name: str, raw_args: str | None) -> str:
        t0 = time.perf_counter()
        status = "ok"
        try:
            args = json.loads(raw_args or "{}") or {}
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
            turn.tools_used.append(name)
            if name.startswith("osm_"):
                result: Any = await self._call_mcp(name[4:], args)
            else:
                handler = getattr(self, f"_tool_{name}", None)
                if handler is None:
                    raise ValueError(f"unknown tool {name}")
                result = await handler(turn, **args)
        except LLMUnavailableError:
            raise
        except Exception as exc:
            status = "error"
            result = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            logger.warning("agent tool %s failed: %s", name, result["error"])
        label = f"mcp:{name[4:]}" if name.startswith("osm_") else f"tool:{name}"
        turn.trace.append(MCPTrace(tool_name=label, status=status, latency_ms=int((time.perf_counter() - t0) * 1000)))
        out = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        return out[:TOOL_RESULT_MAX_CHARS]

    # ---- app tools ------------------------------------------------------------------------

    async def _tool_list_neighborhoods(self, turn: "_TurnContext") -> dict:
        out = []
        for area in NEIGHBORHOODS:
            subset = [x for x in self.orch.listings if x.neighborhood == area]
            if subset:
                rents = [x.rent_inr for x in subset]
                out.append(
                    {
                        "neighborhood": area,
                        "listings": len(subset),
                        "bhk_sizes": sorted({x.bedrooms_bhk for x in subset}),
                        "rent_range_inr": [min(rents), max(rents)],
                    }
                )
        return {"neighborhoods": out, "total_listings": len(self.orch.listings)}

    async def _tool_update_preferences(self, turn: "_TurnContext", **kw) -> dict:
        p = turn.state.preferences
        if kw.get("neighborhoods") is not None:
            areas: list[str] = []
            for a in kw["neighborhoods"]:
                for canonical in _match_canonical_neighborhoods(str(a)):
                    if canonical not in areas:
                        areas.append(canonical)
            p.neighborhoods = areas
        if kw.get("bhk") is not None and 1 <= int(kw["bhk"]) <= 6:
            p.bhk = int(kw["bhk"])
        if kw.get("max_rent_inr") is not None:
            rent = _normalize_rent(kw["max_rent_inr"])
            if rent is None:
                return {"error": "Budget must be a monthly rupee amount of at least 5,000.", "preferences": p.model_dump()}
            p.max_rent_inr = rent
        if kw.get("must_haves") is not None:
            p.must_haves = [
                m
                for m in dict.fromkeys(MUST_HAVE_ALIASES.get(str(x).lower(), str(x).lower()) for x in kw["must_haves"])
                if m in MUST_HAVES
            ]
        if kw.get("commute_point"):
            p.commute_point = str(kw["commute_point"]).strip()[:80]
        if kw.get("max_metro_walk_min") is not None:
            p.max_metro_walk_min = int(kw["max_metro_walk_min"])
        missing = [f for f, v in (("neighborhood", p.neighborhoods), ("bhk", p.bhk), ("budget", p.max_rent_inr)) if not v]
        if turn.state.phase == SessionPhase.PREFERENCE_COLLECTION and not missing:
            turn.state.phase = SessionPhase.CONFIRMATION
        turn.prefs_changed = True
        return {"preferences": p.model_dump(exclude_none=True), "missing_essentials": missing}

    async def _tool_search_listings(self, turn: "_TurnContext", **kw) -> dict:
        prefs = turn.state.preferences.model_copy(deep=True)
        if kw.get("ignore_saved_preferences"):
            prefs = type(prefs)()
        if kw.get("neighborhood"):
            prefs.neighborhoods = _match_canonical_neighborhoods(str(kw["neighborhood"]))
        if kw.get("bhk") is not None:
            prefs.bhk = int(kw["bhk"])
        if kw.get("max_rent_inr") is not None:
            prefs.max_rent_inr = _normalize_rent(kw["max_rent_inr"])
        if kw.get("must_haves") is not None:
            prefs.must_haves = [m for m in kw["must_haves"] if m in MUST_HAVES]
        matches, excluded = [], []
        for listing in sorted(self.orch.listings, key=lambda x: (x.rent_inr, x.listing_id)):
            ok, reasons = self.orch._matches_listing(listing, prefs)
            if ok:
                matches.append(_listing_brief(listing))
            else:
                excluded.append({"listing_id": listing.listing_id, "reason": "; ".join(reasons)})
        return {
            "filters": prefs.model_dump(exclude_none=True),
            "matches": matches,
            "match_count": len(matches),
            "excluded_count": len(excluded),
            "excluded_examples": excluded[:6],
        }

    async def _tool_create_shortlist(self, turn: "_TurnContext") -> dict:
        p = turn.state.preferences
        if not (p.neighborhoods or p.bhk or p.max_rent_inr):
            return {"error": "No preferences saved yet. Ask for area, bedrooms and budget first."}
        summary, sources, traces, diff = await self.orch._generate_initial_shortlist(turn.state)
        turn.sources.extend(sources)
        turn.trace.extend(traces)
        turn.diff = diff
        turn.shortlist_created = True
        return {
            "summary": summary,
            "shortlist": [_shortlist_brief(i) for i in turn.state.shortlist],
            "guide_citations": [{"chunk_id": c.chunk_id, "excerpt": c.excerpt[:200]} for c in sources],
            "dropped_count": len(turn.state.dropped_listings),
        }

    async def _tool_refine_shortlist(self, turn: "_TurnContext", operations: list) -> dict:
        if not turn.state.shortlist and turn.state.phase != SessionPhase.SHORTLIST_ACTIVE:
            return {"error": "There is no shortlist yet. Use create_shortlist first."}
        if turn.state.phase == SessionPhase.BOOKED:
            turn.state.phase = SessionPhase.SHORTLIST_ACTIVE
        summary, sources, traces, diff = await self.orch._apply_refinement(
            turn.state, "", llm_ops=[op for op in operations if isinstance(op, dict)]
        )
        turn.sources.extend(sources)
        turn.trace.extend(traces)
        turn.diff = diff
        turn.refined = True
        return {
            "summary": summary,
            "added": diff.added,
            "removed": diff.removed,
            "kept": diff.kept,
            "shortlist": [_shortlist_brief(i) for i in turn.state.shortlist],
        }

    async def _tool_get_listing_details(self, turn: "_TurnContext", listing_id: str) -> dict:
        listing = self.orch.listings_by_id.get(str(listing_id).strip().lower())
        if listing is None:
            return {"error": f"No verified listing with id {listing_id}."}
        item = next((i for i in turn.state.shortlist if i.listing_id == listing.listing_id), None)
        if item is not None:
            snapshot = item.osm_snapshot
        else:
            snapshot, trace = await self.orch.mcp.get_snapshot(listing, commute_point=turn.state.preferences.commute_point)
            turn.trace.append(trace)
        dropped = next((d.reason for d in turn.state.dropped_listings if d.listing_id == listing.listing_id), None)
        return {
            **_listing_brief(listing),
            "deposit_inr": listing.deposit_inr,
            "furnishing": listing.furnishing,
            "sqft": listing.sqft,
            "latitude": listing.latitude,
            "longitude": listing.longitude,
            "on_shortlist": item is not None,
            "match_reasons": item.match_reasons if item else [],
            "dropped_reason": dropped,
            "openstreetmap": snapshot.model_dump(exclude_none=True),
        }

    async def _tool_search_neighborhood_guide(self, turn: "_TurnContext", neighborhood: str, query: str) -> dict:
        areas = _match_canonical_neighborhoods(str(neighborhood))
        if not areas:
            return {"error": "Only Koramangala, Indiranagar and HSR Layout have guides."}
        cites = await asyncio.to_thread(self.orch.rag.retrieve, areas[0], str(query), 3)
        turn.sources.extend(cites)
        if not cites:
            return {"results": [], "note": "No verified guide data on this topic."}
        return {
            "results": [
                {
                    "chunk_id": c.chunk_id,
                    "section": c.section_heading,
                    "source": c.source_title,
                    "relevance": c.score,
                    # Full chunk text (citations only carry a short excerpt for the UI).
                    "text": self.orch.rag.by_id.get(c.chunk_id, {}).get("text", c.excerpt)[:1500],
                }
                for c in cites
            ]
        }

    async def _tool_book_site_visit(self, turn: "_TurnContext", listing_id: str, when: str) -> dict:
        state = turn.state
        lid = str(listing_id).strip().lower()
        if not any(i.listing_id == lid for i in state.shortlist):
            return {"error": f"{listing_id} is not on the shortlist. Only shortlisted listings can be booked."}
        message = self.orch._book_from_voice(state, f"{lid} {when}")
        turn.booked = True
        slot = _parse_visit_slot(str(when))
        return {
            "result": message,
            "listing_id": state.booking.listing_id,
            "slot": slot.strftime("%A %d %B at %I:%M %p").replace(" 0", " "),
            "confirmation_code": state.booking.confirmation_code,
        }

    # ---- MCP passthrough ----------------------------------------------------------------

    async def _call_mcp(self, tool_name: str, args: dict) -> Any:
        if tool_name not in MCP_TOOL_ALLOWLIST:
            raise ValueError(f"MCP tool {tool_name} is not allowed")
        text = await self.orch.mcp.call_tool_text(tool_name, args)
        return _compact_mcp_output(text)

    # ---- context --------------------------------------------------------------------------

    def _state_summary(self, state: SessionState) -> str:
        return json.dumps(
            {
                "phase": state.phase.value,
                "preferences": state.preferences.model_dump(exclude_none=True),
                "shortlist": [_shortlist_brief(i) for i in state.shortlist],
                "dropped_count": len(state.dropped_listings),
                "booking": state.booking.model_dump(exclude_none=True),
            },
            ensure_ascii=False,
        )


class _TurnContext:
    def __init__(self, state: SessionState) -> None:
        self.state = state
        self.trace: list[MCPTrace] = []
        self.sources: list[Citation] = []
        self.diff: ShortlistDiff | None = None
        self.tools_used: list[str] = []
        self.prefs_changed = False
        self.shortlist_created = False
        self.refined = False
        self.booked = False

    def intent(self) -> AgentIntent:
        """Label the turn by what the agent did (the UI uses it to show cards and bookings)."""
        if self.booked:
            return AgentIntent.BOOK_VISIT
        if self.refined:
            return AgentIntent.REFINE_SHORTLIST
        if self.shortlist_created:
            return AgentIntent.CONFIRM_CONSTRAINTS
        if "get_listing_details" in self.tools_used or any(t.startswith("osm_") for t in self.tools_used):
            return AgentIntent.EXPLAIN_LISTING
        if "search_neighborhood_guide" in self.tools_used:
            return AgentIntent.EXPLAIN_AREA
        if self.prefs_changed:
            return AgentIntent.PROVIDE_PREFS
        return AgentIntent.CLARIFY


def _listing_brief(listing) -> dict:
    return {
        "listing_id": listing.listing_id,
        "name": listing.society_name,
        "neighborhood": listing.neighborhood,
        "bhk": listing.bedrooms_bhk,
        "rent_inr": listing.rent_inr,
        "amenities": listing.amenities,
        "pet_friendly": listing.pet_friendly,
    }


def _shortlist_brief(item) -> dict:
    metro = item.osm_snapshot.nearest_metro
    return {
        "rank": item.rank,
        **_listing_brief(item.listing),
        "nearest_metro": (
            f"{metro.name}, {metro.distance_m} m straight line, about {metro.walk_min} min walk" if metro else None
        ),
        "osm_status": item.osm_snapshot.status,
        "amenities_within_500m": item.osm_snapshot.amenities_within_500m,
        "citations": item.rag_citations,
    }


def _compact_mcp_output(text: str) -> Any:
    """Shrink large OSM results (hundreds of POIs) to counts and a few names per type."""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text[:TOOL_RESULT_MAX_CHARS]
    if isinstance(data, dict) and isinstance(data.get("summary"), dict) and "directions" in data:
        # Route: keep the totals and the main roads, drop geometry and per-turn detail.
        summary = data["summary"]
        roads = [d.get("name") for d in data.get("directions") or [] if isinstance(d, dict) and d.get("name")]
        return {
            "distance_km": round(float(summary.get("distance") or 0) / 1000, 1),
            "duration_min_without_traffic": round(float(summary.get("duration") or 0) / 60),
            "main_roads": list(dict.fromkeys(roads))[:8],
        }
    if isinstance(data, dict) and isinstance(data.get("categories"), dict):
        compact = {}
        for cat, subs in data["categories"].items():
            if isinstance(subs, dict):
                compact[cat] = {
                    sub: {
                        "count": len(items),
                        "examples": [i.get("name") for i in items[:3] if isinstance(i, dict) and i.get("name")],
                    }
                    for sub, items in subs.items()
                    if isinstance(items, list)
                }
        return {"query": data.get("query"), "total_count": data.get("total_count"), "categories": compact}
    return data


def _dedupe_citations(cites: list[Citation]) -> list[Citation]:
    seen: set[str] = set()
    out = []
    for c in cites:
        if c.chunk_id not in seen:
            seen.add(c.chunk_id)
            out.append(c)
    return out
