"""Deterministic orchestrator for preference collection, delta edits, explanations, and booking."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path

from openai import AsyncOpenAI

from backend.mcp_client import OpenStreetMapMCPClient
from backend.models import (
    AgentIntent,
    Booking,
    ChatResponse,
    Citation,
    DeltaOperation,
    DeltaOpType,
    DroppedListing,
    Listing,
    MCPTrace,
    Preferences,
    SessionPhase,
    SessionState,
    ShortlistDiff,
    ShortlistItem,
    TurnRecord,
)
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage

DEFAULT_LISTINGS_PATH = Path(__file__).resolve().parent.parent / "data" / "listings_cleaned.json"
MAX_CLARIFYING_QUESTIONS = 5
METRO_15_MIN_METERS = 1200

MUST_HAVE_ALIASES: dict[str, str] = {
    "parking": "covered_parking",
    "covered parking": "covered_parking",
    "balcony": "balcony",
    "lift": "lift",
    "elevator": "lift",
    "power backup": "power_backup",
    "gym": "gym",
    "security": "security",
    "pet-friendly": "pet_friendly",
    "pet friendly": "pet_friendly",
    "pets": "pet_friendly",
}


NEIGHBORHOOD_STT_ALIASES: dict[str, tuple[str, ...]] = {
    "Koramangala": ("koramangala", "kormangala", "koramangla", "kormangla", "koramangalam"),
    "Indiranagar": ("indiranagar", "indranagar", "indira nagar", "indra nagar"),
    "HSR Layout": ("hsr layout", "hsr"),
}


def _match_canonical_neighborhoods(text: str) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for canonical, aliases in NEIGHBORHOOD_STT_ALIASES.items():
        if any(alias in low for alias in aliases) and canonical not in found:
            found.append(canonical)
    return found


class PropertyScoutOrchestrator:
    """Coordinates intent routing, deterministic filtering/edits, MCP, RAG, and booking."""

    def __init__(
        self,
        storage: SQLiteStorage,
        mcp_client: OpenStreetMapMCPClient,
        rag: NeighborhoodRAG,
        listings_path: str | Path | None = None,
    ) -> None:
        self.storage = storage
        self.mcp = mcp_client
        self.rag = rag
        self.listings: list[Listing] = []
        self.listings_by_id: dict[str, Listing] = {}
        self._base_listings_path = Path(listings_path or DEFAULT_LISTINGS_PATH)
        self.reload_listings()
        api_key = (os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        self.openai = AsyncOpenAI(api_key=api_key, base_url=base_url) if api_key else None
        self.model = os.getenv("OPENAI_MODEL", "llama-3.1-8b-instant")

    def reload_listings(self) -> None:
        """Load base cleaned listings merged with owner SQLite overrides/additions."""
        raw = json.loads(self._base_listings_path.read_text(encoding="utf-8"))
        merged: dict[str, dict] = {item["listing_id"]: item for item in raw}
        for ol in self.storage.list_owner_listings():
            is_active = ol.pop("_is_active", True)
            if is_active:
                merged[ol["listing_id"]] = ol
            else:
                merged.pop(ol["listing_id"], None)
        self.listings = [Listing.model_validate(v) for v in list(merged.values())[:15]]
        self.listings_by_id = {item.listing_id: item for item in self.listings}

    async def handle_turn(self, state: SessionState, user_message: str) -> ChatResponse:
        """Process one user turn, mutate SessionState deterministically, and persist."""
        text = user_message.strip()
        if not text:
            return ChatResponse(
                state=state,
                reply_text="I didn't catch that clearly—could you repeat your preference?",
            )

        t_llm = time.perf_counter()
        llm_parsed = await self._llm_parse_turn(state, text)
        if llm_parsed is not None:
            intent = llm_parsed["intent"]
            llm_latency = int((time.perf_counter() - t_llm) * 1000)
        else:
            intent = self._classify_intent(state, text)
            llm_latency = 0
        state.turn_history.append(TurnRecord(role="user", text=text, intent=intent))

        sources: list[Citation] = []
        mcp_trace: list[MCPTrace] = []
        if llm_parsed is not None:
            mcp_trace.append(
                MCPTrace(tool_name=f"llm:{self.model}", status="ok", latency_ms=llm_latency, cached=False)
            )
        diff = ShortlistDiff(kept=[item.listing_id for item in state.shortlist])

        if intent == AgentIntent.PROVIDE_PREFS:
            if llm_parsed and llm_parsed.get("preferences"):
                self._merge_preferences(state.preferences, llm_parsed["preferences"])
            else:
                self._extract_preferences(text, state.preferences)
            reply = await self._handle_preference_step_async(state, text)
        elif intent == AgentIntent.CONFIRM_CONSTRAINTS:
            reply, sources, init_traces, diff = await self._generate_initial_shortlist(state)
            mcp_trace.extend(init_traces)
        elif intent == AgentIntent.REFINE_SHORTLIST:
            if state.phase == SessionPhase.BOOKED:
                state.phase = SessionPhase.SHORTLIST_ACTIVE
            reply, sources, ref_traces, diff = await self._apply_refinement(
                state, text, llm_ops=llm_parsed.get("delta_ops") if llm_parsed else None
            )
            mcp_trace.extend(ref_traces)
        elif intent in (AgentIntent.EXPLAIN_LISTING, AgentIntent.EXPLAIN_AREA):
            t_exp = time.perf_counter()
            reply, sources = await self._explain(state, text, intent)
            if self.openai is not None and not llm_parsed:
                mcp_trace.append(
                    MCPTrace(
                        tool_name=f"llm:{self.model}",
                        status="ok",
                        latency_ms=int((time.perf_counter() - t_exp) * 1000),
                        cached=False,
                    )
                )
        elif intent == AgentIntent.BOOK_VISIT:
            reply = self._book_from_voice(state, text)
        else:
            reply = await self._handle_preference_step_async(state, text)

        if sources:
            mcp_trace.append(
                MCPTrace(tool_name="rag:rank_bm25", status="ok", latency_ms=1, cached=True)
            )

        state.turn_history.append(TurnRecord(role="assistant", text=reply, intent=intent))
        self.storage.save_session(state)
        return ChatResponse(
            state=state,
            reply_text=reply,
            sources=sources,
            mcp_trace=mcp_trace,
            diff=diff,
        )

    async def _llm_parse_turn(self, state: SessionState, text: str) -> dict | None:
        """Use Groq/OpenAI LLM to classify intent and extract structured slots/delta ops."""
        if self.openai is None:
            return None
        try:
            prompt = (
                "Extract intent and structured parameters from the user's rental search message as strict JSON.\n"
                f"Current phase: {state.phase.value}\n"
                f"Current preferences: {state.preferences.model_dump_json()}\n"
                "Allowed intents: PROVIDE_PREFS, CONFIRM_CONSTRAINTS, REFINE_SHORTLIST, "
                "EXPLAIN_LISTING, EXPLAIN_AREA, BOOK_VISIT, CLARIFY.\n"
                "If phase is CONFIRMATION and user agrees (yes/ok/go ahead/generate), intent MUST be CONFIRM_CONSTRAINTS.\n"
                "If phase is SHORTLIST_ACTIVE or BOOKED and user adds/modifies a filter (e.g. pet-friendly, budget, metro, balcony), intent MUST be REFINE_SHORTLIST.\n"
                "If user asks why a listing was picked or dropped or about commute, intent MUST be EXPLAIN_LISTING.\n"
                "If user asks what an area is like or about neighborhood safety/groundwater, intent MUST be EXPLAIN_AREA.\n"
                "Allowed delta_ops[].op: DROP_ABOVE_RENT, MAX_METRO_MIN, REQUIRE_AMENITY, REQUIRE_PET_FRIENDLY, ADD_ONE_WITH_AMENITY, CHANGE_BHK, CHANGE_NEIGHBORHOOD.\n"
                "Return ONLY JSON with keys: "
                '{"intent": str, "preferences": {"neighborhoods": [], "bhk": int|null, "max_rent_inr": int|null, '
                '"commute_point": str|null, "must_haves": []}, "delta_ops": [{"op": str, "value": any}]}\n'
                f"User message: {text}"
            )
            resp = await self.openai.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=220,
                response_format={"type": "json_object"},
            )
            raw = (resp.choices[0].message.content or "").strip()
            data = json.loads(raw)
            intent_str = str(data.get("intent", "")).upper()
            if intent_str not in AgentIntent.__members__:
                return None
            return {
                "intent": AgentIntent(intent_str),
                "preferences": data.get("preferences") or {},
                "delta_ops": data.get("delta_ops") or [],
            }
        except Exception:
            return None

    def _merge_preferences(self, prefs: Preferences, extracted: dict) -> None:
        for area in extracted.get("neighborhoods") or []:
            for canonical in _match_canonical_neighborhoods(str(area)):
                if canonical not in prefs.neighborhoods:
                    prefs.neighborhoods.append(canonical)
        if extracted.get("bhk") is not None:
            try:
                prefs.bhk = int(extracted["bhk"])
            except (TypeError, ValueError):
                pass
        if extracted.get("max_rent_inr") is not None:
            try:
                prefs.max_rent_inr = int(extracted["max_rent_inr"])
            except (TypeError, ValueError):
                pass
        if extracted.get("commute_point"):
            prefs.commute_point = str(extracted["commute_point"]).strip()
        for mh in extracted.get("must_haves") or []:
            key = str(mh).strip().lower()
            canonical = MUST_HAVE_ALIASES.get(key, key)
            if canonical in ("covered_parking", "balcony", "lift", "power_backup", "gym", "security", "pet_friendly"):
                if canonical not in prefs.must_haves:
                    prefs.must_haves.append(canonical)

    def _classify_intent(self, state: SessionState, text: str) -> AgentIntent:
        low = text.lower()
        if state.phase == SessionPhase.CONFIRMATION and any(
            w in low for w in ("yes", "yep", "sure", "go ahead", "generate", "pull", "confirm", "ok")
        ):
            return AgentIntent.CONFIRM_CONSTRAINTS
        if any(w in low for w in ("book", "schedule", "site visit", "visit slot")):
            return AgentIntent.BOOK_VISIT
        if any(w in low for w in ("why did you pick", "why this one", "why did you drop", "dropped", "commute", "realistic")):
            return AgentIntent.EXPLAIN_LISTING
        if any(w in low for w in ("what's this area", "what is this area", "area like", "safe", "safety", "neighborhood")):
            return AgentIntent.EXPLAIN_AREA
        if state.phase in (SessionPhase.SHORTLIST_ACTIVE, SessionPhase.BOOKED) and any(
            w in low for w in ("drop", "remove", "only show", "within", "pet", "balcony", "add one", "under ", "above ")
        ):
            return AgentIntent.REFINE_SHORTLIST
        return AgentIntent.PROVIDE_PREFS

    def _extract_preferences(self, text: str, prefs: Preferences) -> None:
        low = text.lower()
        for canonical in _match_canonical_neighborhoods(low):
            if canonical not in prefs.neighborhoods:
                prefs.neighborhoods.append(canonical)

        bhk_match = re.search(r"(\d)\s*bhk", low)
        if bhk_match:
            prefs.bhk = int(bhk_match.group(1))

        budget_k = re.search(r"(?:budget|under|below|max|up to)?\s*(\d{1,3})\s*k\b", low)
        budget_full = re.search(r"\b([1-9]\d{4,5})\b", low)
        if budget_k:
            prefs.max_rent_inr = int(budget_k.group(1)) * 1000
        elif budget_full:
            prefs.max_rent_inr = int(budget_full.group(1))

        commute_match = re.search(r"(?:commute to|office in|work (?:at|in))\s+([a-zA-Z0-9\s]+?)(?:[,.]|$)", low)
        if commute_match:
            prefs.commute_point = commute_match.group(1).strip().title()

        metro_min = re.search(r"within\s+(\d+)\s*min(?:ute)?s?\s+(?:of\s+)?(?:a\s+)?metro", low)
        if metro_min:
            prefs.max_metro_walk_min = int(metro_min.group(1))
        elif "close to a metro" in low or "near metro" in low or "metro" in low:
            prefs.commute_point = prefs.commute_point or "Metro Station"

        for alias, canonical in MUST_HAVE_ALIASES.items():
            if alias in low and canonical not in prefs.must_haves:
                prefs.must_haves.append(canonical)

    async def _handle_preference_step_async(self, state: SessionState, user_text: str) -> str:
        fallback = self._handle_preference_step(state)
        if self.openai is None:
            return fallback
        try:
            prompt = (
                "You are Property Scout, a helpful, concise Bengaluru rental assistant.\n"
                "You ONLY have verified listings in 3 neighborhoods: Koramangala, Indiranagar, and HSR Layout.\n"
                f"User just said: {user_text}\n"
                f"Extracted preferences so far: {state.preferences.model_dump_json()}\n"
                f"Current phase: {state.phase.value}\n"
                f"Required next step: {fallback}\n"
                "Write a natural 1-2 sentence reply that acknowledges what the user said "
                "(if they named an area outside Koramangala/Indiranagar/HSR Layout, politely tell them you only cover those 3 areas) "
                "and conveys the exact next step or constraint confirmation above."
            )
            resp = await self.openai.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
                max_tokens=140,
            )
            content = (resp.choices[0].message.content or "").strip()
            return content or fallback
        except Exception:
            return fallback

    def _handle_preference_step(self, state: SessionState) -> str:
        p = state.preferences
        missing: list[str] = []
        if not p.neighborhoods:
            missing.append("preferred neighborhood (Koramangala, Indiranagar, or HSR Layout)")
        if p.bhk is None:
            missing.append("number of bedrooms (BHK)")
        if p.max_rent_inr is None:
            missing.append("maximum monthly budget in INR")

        if missing and state.clarifying_questions_asked < MAX_CLARIFYING_QUESTIONS:
            state.clarifying_questions_asked += 1
            return f"Could you share your {missing[0]}?"

        state.phase = SessionPhase.CONFIRMATION
        areas = ", ".join(p.neighborhoods) if p.neighborhoods else "any of the 3 areas"
        bhk_str = f"{p.bhk}BHK" if p.bhk else "any BHK"
        budget_str = f"up to ₹{p.max_rent_inr:,}" if p.max_rent_inr else "flexible budget"
        must_str = f", with {', '.join(p.must_haves)}" if p.must_haves else ""
        return f"Got it: {bhk_str} in {areas}, {budget_str}{must_str}. Should I generate your shortlist now?"

    def _matches_listing(self, listing: Listing, prefs: Preferences) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        if prefs.neighborhoods and listing.neighborhood not in prefs.neighborhoods:
            reasons.append(f"Outside requested neighborhood ({listing.neighborhood})")
        if prefs.bhk is not None and listing.bedrooms_bhk != prefs.bhk:
            reasons.append(f"{listing.bedrooms_bhk}BHK does not match {prefs.bhk}BHK")
        if prefs.max_rent_inr is not None and listing.rent_inr > prefs.max_rent_inr:
            reasons.append(f"Rent ₹{listing.rent_inr:,} exceeds ₹{prefs.max_rent_inr:,} budget")
        for req in prefs.must_haves:
            if req == "pet_friendly":
                if not listing.pet_friendly:
                    reasons.append("Not pet-friendly")
            elif req not in listing.amenities:
                reasons.append(f"Missing {req}")
        return (len(reasons) == 0), reasons

    def _tightest_constraint(self, prefs: Preferences) -> str:
        counts: dict[str, int] = {}
        if prefs.max_rent_inr is not None:
            counts["budget"] = sum(1 for x in self.listings if x.rent_inr > prefs.max_rent_inr)
        if prefs.bhk is not None:
            counts["BHK"] = sum(1 for x in self.listings if x.bedrooms_bhk != prefs.bhk)
        if prefs.neighborhoods:
            counts["neighborhood"] = sum(1 for x in self.listings if x.neighborhood not in prefs.neighborhoods)
        for req in prefs.must_haves:
            if req == "pet_friendly":
                counts["pet-friendly"] = sum(1 for x in self.listings if not x.pet_friendly)
            else:
                counts[req] = sum(1 for x in self.listings if req not in x.amenities)
        return max(counts, key=counts.get) if counts else "budget"

    async def _generate_initial_shortlist(
        self, state: SessionState
    ) -> tuple[str, list[Citation], list[MCPTrace], ShortlistDiff]:
        state.phase = SessionPhase.SHORTLIST_ACTIVE
        matched: list[Listing] = []
        dropped: list[DroppedListing] = []
        for listing in sorted(self.listings, key=lambda x: (x.rent_inr, x.listing_id)):
            ok, reasons = self._matches_listing(listing, state.preferences)
            if ok:
                matched.append(listing)
            else:
                dropped.append(DroppedListing(listing_id=listing.listing_id, reason="; ".join(reasons)))

        state.dropped_listings = dropped
        if not matched:
            state.shortlist = []
            tightest = self._tightest_constraint(state.preferences)
            return (
                f"No available listings matched all constraints. The tightest constraint is {tightest}—would you like to relax it?",
                [],
                [],
                ShortlistDiff(),
            )

        items: list[ShortlistItem] = []
        all_sources: list[Citation] = []
        traces: list[MCPTrace] = []
        seen_cids: set[str] = set()

        top_matches = matched[:5]
        mcp_results = await asyncio.gather(
            *[self.mcp.get_snapshot(listing, commute_point=state.preferences.commute_point) for listing in top_matches]
        )

        for rank, (listing, (snap, trace)) in enumerate(zip(top_matches, mcp_results), start=1):
            traces.append(trace)
            cites = self.rag.retrieve(listing.neighborhood, "transit safety amenities character", top_k=2)
            for c in cites:
                if c.chunk_id not in seen_cids:
                    seen_cids.add(c.chunk_id)
                    all_sources.append(c)
            reasons = [f"Rent ₹{listing.rent_inr:,}", f"{listing.bedrooms_bhk}BHK in {listing.neighborhood}"]
            items.append(
                ShortlistItem(
                    listing_id=listing.listing_id,
                    rank=rank,
                    listing=listing,
                    match_reasons=reasons,
                    osm_snapshot=snap,
                    rag_citations=[c.chunk_id for c in cites],
                )
            )

        state.shortlist = items
        added_ids = [i.listing_id for i in items]
        return (
            f"Found {len(items)} matching listing(s) in {', '.join(state.preferences.neighborhoods or ['Bengaluru'])}.",
            all_sources,
            traces,
            ShortlistDiff(added=added_ids),
        )

    def _parse_delta_ops(self, text: str) -> list[DeltaOperation]:
        low = text.lower()
        ops: list[DeltaOperation] = []
        drop_above = re.search(r"(?:above|over)\s*(\d{1,3})\s*k\b", low)
        if drop_above:
            ops.append(DeltaOperation(op=DeltaOpType.DROP_ABOVE_RENT, value=int(drop_above.group(1)) * 1000))
        metro = re.search(r"within\s+(\d+)\s*min", low)
        if metro:
            ops.append(DeltaOperation(op=DeltaOpType.MAX_METRO_MIN, value=int(metro.group(1))))
        if "pet-friendly" in low or "pet friendly" in low:
            ops.append(DeltaOperation(op=DeltaOpType.REQUIRE_PET_FRIENDLY, value=True))
        if "add one" in low and "balcony" in low:
            ops.append(DeltaOperation(op=DeltaOpType.ADD_ONE_WITH_AMENITY, value="balcony"))
        elif "balcony" in low:
            ops.append(DeltaOperation(op=DeltaOpType.REQUIRE_AMENITY, value="balcony"))
        bhk_m = re.search(r"(\d)\s*bhk", low)
        if bhk_m:
            ops.append(DeltaOperation(op=DeltaOpType.CHANGE_BHK, value=int(bhk_m.group(1))))
        for area in ("Koramangala", "Indiranagar", "HSR Layout"):
            if area.lower() in low or ("hsr" in low and area == "HSR Layout"):
                ops.append(DeltaOperation(op=DeltaOpType.CHANGE_NEIGHBORHOOD, value=area))
        return ops

    async def _apply_refinement(
        self, state: SessionState, text: str, llm_ops: list[dict] | None = None
    ) -> tuple[str, list[Citation], list[MCPTrace], ShortlistDiff]:
        ops: list[DeltaOperation] = []
        if llm_ops:
            for raw_op in llm_ops:
                try:
                    ops.append(DeltaOperation(op=DeltaOpType(raw_op["op"]), value=raw_op.get("value")))
                except Exception:
                    pass
        if not ops:
            ops = self._parse_delta_ops(text)
        if not ops:
            return (
                "Tell me what you'd like to change—for example a BHK size, neighborhood, rent cap, metro distance, or amenity.",
                [],
                [],
                ShortlistDiff(kept=[i.listing_id for i in state.shortlist]),
            )

        # If user changes BHK or neighborhood, update preferences and regenerate shortlist
        if any(op.op in (DeltaOpType.CHANGE_BHK, DeltaOpType.CHANGE_NEIGHBORHOOD) for op in ops):
            for op in ops:
                if op.op == DeltaOpType.CHANGE_BHK and op.value is not None:
                    state.preferences.bhk = int(op.value)
                elif op.op == DeltaOpType.CHANGE_NEIGHBORHOOD and op.value:
                    area_val = str(op.value)
                    if area_val not in state.preferences.neighborhoods:
                        state.preferences.neighborhoods = [area_val]
            return await self._generate_initial_shortlist(state)

        before_ids = [i.listing_id for i in state.shortlist]
        kept_items = list(state.shortlist)
        added_ids: list[str] = []
        removed_ids: list[str] = []
        traces: list[MCPTrace] = []
        sources: list[Citation] = []

        for op in ops:
            if op.op == DeltaOpType.DROP_ABOVE_RENT:
                state.preferences.max_rent_inr = int(op.value)
                next_kept = []
                for item in kept_items:
                    if item.listing.rent_inr <= int(op.value):
                        next_kept.append(item)
                    else:
                        removed_ids.append(item.listing_id)
                        state.dropped_listings.append(
                            DroppedListing(listing_id=item.listing_id, reason=f"Rent > ₹{int(op.value):,}")
                        )
                kept_items = next_kept

            elif op.op == DeltaOpType.MAX_METRO_MIN:
                state.preferences.max_metro_walk_min = int(op.value)
                next_kept = []
                for item in kept_items:
                    metro = item.osm_snapshot.nearest_metro
                    if metro is not None and metro.walk_min <= int(op.value):
                        next_kept.append(item)
                    else:
                        removed_ids.append(item.listing_id)
                        state.dropped_listings.append(
                            DroppedListing(
                                listing_id=item.listing_id,
                                reason=f"Metro walk time exceeds {op.value} min or is unavailable",
                            )
                        )
                kept_items = next_kept

            elif op.op == DeltaOpType.REQUIRE_PET_FRIENDLY:
                if "pet_friendly" not in state.preferences.must_haves:
                    state.preferences.must_haves.append("pet_friendly")
                next_kept = []
                for item in kept_items:
                    if item.listing.pet_friendly:
                        next_kept.append(item)
                    else:
                        removed_ids.append(item.listing_id)
                        state.dropped_listings.append(
                            DroppedListing(listing_id=item.listing_id, reason="Not pet-friendly")
                        )
                kept_items = next_kept

            elif op.op == DeltaOpType.REQUIRE_AMENITY:
                req = str(op.value)
                if req not in state.preferences.must_haves:
                    state.preferences.must_haves.append(req)
                next_kept = []
                for item in kept_items:
                    if req in item.listing.amenities:
                        next_kept.append(item)
                    else:
                        removed_ids.append(item.listing_id)
                        state.dropped_listings.append(
                            DroppedListing(listing_id=item.listing_id, reason=f"Missing {req}")
                        )
                kept_items = next_kept

            elif op.op == DeltaOpType.ADD_ONE_WITH_AMENITY:
                req = str(op.value)
                current_ids = {i.listing_id for i in kept_items}
                candidates = [
                    x
                    for x in sorted(self.listings, key=lambda l: (l.rent_inr, l.listing_id))
                    if x.listing_id not in current_ids
                    and req in x.amenities
                    and self._matches_listing(x, state.preferences)[0]
                ]
                if candidates:
                    chosen = candidates[0]
                    snap, trace = await self.mcp.get_snapshot(chosen, commute_point=state.preferences.commute_point)
                    traces.append(trace)
                    cites = self.rag.retrieve(chosen.neighborhood, "transit safety amenities", top_k=2)
                    sources.extend(cites)
                    kept_items.append(
                        ShortlistItem(
                            listing_id=chosen.listing_id,
                            rank=len(kept_items) + 1,
                            listing=chosen,
                            match_reasons=[f"Added for {req}", f"Rent ₹{chosen.rent_inr:,}"],
                            osm_snapshot=snap,
                            rag_citations=[c.chunk_id for c in cites],
                        )
                    )
                    added_ids.append(chosen.listing_id)

        for idx, item in enumerate(kept_items, start=1):
            item.rank = idx
        state.shortlist = kept_items
        kept_ids = [i.listing_id for i in kept_items if i.listing_id in before_ids]
        return (
            f"Updated shortlist: {len(kept_ids)} kept, {len(removed_ids)} removed, {len(added_ids)} added.",
            sources,
            traces,
            ShortlistDiff(added=added_ids, removed=removed_ids, kept=kept_ids),
        )

    async def _explain(
        self, state: SessionState, text: str, intent: AgentIntent
    ) -> tuple[str, list[Citation]]:
        low = text.lower()
        if "drop" in low:
            if not state.dropped_listings:
                return "No listings were dropped for your current constraints.", []
            reasons = "; ".join(f"{d.listing_id}: {d.reason}" for d in state.dropped_listings[:5])
            return f"Listings dropped from your search: {reasons}.", []

        # Detect area mentioned in question or active shortlist
        mentioned_area = next(
            (a for a in ("Koramangala", "Indiranagar", "HSR Layout") if a.lower() in low or ("hsr" in low and a == "HSR Layout")),
            None,
        )

        if intent == AgentIntent.EXPLAIN_AREA and mentioned_area is None and not state.shortlist:
            area_stats = []
            for a in ("Koramangala", "Indiranagar", "HSR Layout"):
                subset = [x for x in self.listings if x.neighborhood == a]
                if subset:
                    rents = [x.rent_inr for x in subset]
                    area_stats.append(f"{a} ({len(subset)} listings, ₹{min(rents):,}–₹{max(rents):,}/mo)")
            return (
                f"I currently cover 3 Bengaluru neighborhoods with verified listings and public guides: "
                f"{'; '.join(area_stats)}. Which area would you like to explore?",
                [],
            )

        if intent == AgentIntent.EXPLAIN_LISTING and not state.shortlist:
            return "There is no active shortlist yet. Share and confirm your preferences first.", []

        target = state.shortlist[0] if state.shortlist else None
        area = mentioned_area or (target.listing.neighborhood if target else "Koramangala")
        cites = self.rag.retrieve(area, text, top_k=3)

        if not cites:
            return f"I don't have verified source data on that topic for {area}.", []

        # If asking about a specific unindexed topic (e.g. groundwater/crime stats not in chunks)
        chunk_blob = " ".join(c.excerpt.lower() for c in cites)
        for probe in ("groundwater", "flood", "crime rate", "street light"):
            if probe in low and probe not in chunk_blob:
                return (
                    f"I don't have verified source data on {probe} in {area}. "
                    f"Based on available sources [{cites[0].chunk_id}]: {cites[0].excerpt}",
                    cites,
                )

        if self.openai is not None:
            try:
                listing_ctx = (
                    f"Listing: {target.listing.society_name} ({target.listing.listing_id}), "
                    f"{target.listing.bedrooms_bhk}BHK in {target.listing.neighborhood}, ₹{target.listing.rent_inr:,}/mo, "
                    f"amenities={target.listing.amenities}, pet_friendly={target.listing.pet_friendly}, "
                    f"match_reasons={target.match_reasons}.\n"
                    if target
                    else f"Area focus: {area} (no shortlist generated yet).\n"
                )
                osm_summary = (
                    f"Nearest metro: {target.osm_snapshot.nearest_metro.name} "
                    f"({target.osm_snapshot.nearest_metro.distance_m}m, ~{target.osm_snapshot.nearest_metro.walk_min} min walk); "
                    f"Nearby 500m: {', '.join(target.osm_snapshot.amenities_within_500m) or 'none'}"
                    if target and target.osm_snapshot.status == "ok" and target.osm_snapshot.nearest_metro
                    else "OpenStreetMap metro data unavailable"
                )
                rag_context = "\n".join(f"[{c.chunk_id}] ({c.section_heading}): {c.excerpt}" for c in cites)
                prompt = (
                    "You are Property Scout. Answer the user's question concisely and naturally using ONLY the provided "
                    "listing facts, OpenStreetMap data, and RAG excerpts. "
                    "Include inline [chunk_id] citations for neighborhood claims. "
                    "Only say \"I don't have verified source data on that topic.\" if the user asks about a specific "
                    "neighborhood fact (e.g. groundwater, flooding, crime rate) that is not covered in the provided data.\n\n"
                    f"{listing_ctx}"
                    f"OSM: {osm_summary}\n"
                    f"RAG:\n{rag_context}\n\n"
                    f"User question: {text}"
                )
                resp = await self.openai.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.2,
                    max_tokens=250,
                )
                content = (resp.choices[0].message.content or "").strip()
                if content:
                    return content, cites
            except Exception:
                pass

        if intent == AgentIntent.EXPLAIN_LISTING:
            metro = target.osm_snapshot.nearest_metro
            metro_str = (
                f"Nearest metro from OpenStreetMap is {metro.name} ({metro.distance_m}m, ~{metro.walk_min} min walk)."
                if metro
                else "Live OpenStreetMap metro distance is currently unavailable for this listing."
            )
            return (
                f"{target.listing.society_name} ({target.listing.listing_id}) was selected because it is a "
                f"{target.listing.bedrooms_bhk}BHK in {area} at ₹{target.listing.rent_inr:,}/mo. {metro_str}",
                cites,
            )

        summary = " ".join(f"{c.excerpt} [{c.chunk_id}]" for c in cites[:2])
        return f"Verified neighborhood notes for {area}: {summary}", cites

    def _book_from_voice(self, state: SessionState, text: str) -> str:
        if not state.shortlist:
            return "You don't have an active shortlist yet—generate a shortlist before booking a visit."
        chosen = state.shortlist[0]
        slot_iso = "2026-09-18T16:00:00+05:30"
        code = self.generate_confirmation_code(state.session_id, chosen.listing_id, slot_iso)
        state.booking = Booking(listing_id=chosen.listing_id, slot_iso=slot_iso, confirmation_code=code)
        state.phase = SessionPhase.BOOKED
        self.storage.save_booking(
            confirmation_code=code,
            session_id=state.session_id,
            listing_id=chosen.listing_id,
            society_name=chosen.listing.society_name,
            neighborhood=chosen.listing.neighborhood,
            slot_iso=slot_iso,
            status="pending",
        )
        return f"Booked site visit for {chosen.listing.society_name} ({chosen.listing_id}). Confirmation code: {code}."

    @staticmethod
    def generate_confirmation_code(session_id: str, listing_id: str, slot_iso: str) -> str:
        digest = hashlib.sha256(f"{session_id}:{listing_id}:{slot_iso}".encode("utf-8")).hexdigest()[:4].upper()
        return f"PS-2026-{digest}"
