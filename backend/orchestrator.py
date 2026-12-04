"""Deterministic orchestrator for preference collection, delta edits, explanations, and booking."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)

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

logger = logging.getLogger("property_scout.llm")

DEFAULT_LISTINGS_PATH =Path(__file__).resolve().parent.parent / "data" / "listings_cleaned.json"
MAX_CLARIFYING_QUESTIONS = 5
METRO_15_MIN_METERS = 1200
LLM_TIMEOUT_SEC = float(os.getenv("LLM_TIMEOUT_SEC", "8"))
# Total time a turn may spend waiting out provider rate limits (HTTP 429) before reporting "busy".
LLM_MAX_WAIT_SEC = float(os.getenv("LLM_MAX_WAIT_SEC", "20"))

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


IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_VISIT_HOUR = 16
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}


class LLMUnavailableError(Exception):
    """The LLM could not handle this turn; the API reports it instead of falling back to rules.

    code: "not_configured" | "rate_limited" | "unreachable" | "bad_output" | "error"
    """

    def __init__(self, code: str, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after


def _llm_api_key(base_url: str | None) -> str:
    """Pick the key for the configured LLM endpoint.

    LLM_API_KEY always wins. Otherwise use the provider's own variable based on OPENAI_BASE_URL,
    so a GROQ_API_KEY kept for speech-to-text is not sent to another provider.
    """
    explicit = os.getenv("LLM_API_KEY", "").strip()
    if explicit:
        return explicit
    host = (base_url or "").lower()
    if "nvidia.com" in host:
        return os.getenv("NVIDIA_API_KEY", "").strip()
    if "groq.com" in host:
        return os.getenv("GROQ_API_KEY", "").strip()
    return (os.getenv("OPENAI_API_KEY") or os.getenv("GROQ_API_KEY") or "").strip()


def _llm_extra_body() -> dict | None:
    raw = os.getenv("LLM_EXTRA_BODY", "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Ignoring LLM_EXTRA_BODY: not valid JSON")
        return None
    return value if isinstance(value, dict) else None


def _retry_after_seconds(exc: Exception) -> float | None:
    """Read the provider's suggested wait from a 429 (Retry-After header or 'try again in 12.5s')."""
    response = getattr(exc, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    m = re.search(r"try again in\s+([\d.]+)\s*(ms|s)\b", str(exc))
    if m:
        value = float(m.group(1))
        return value / 1000 if m.group(2) == "ms" else value
    return None


_FACT_PATTERNS = (
    re.compile(r"\b(?:blr|owner)-[0-9a-z]+\b"),  # listing IDs
    re.compile(r"\bPS-\d{4}-[0-9A-F]{4}\b"),  # booking confirmation codes
    re.compile(r"₹\d(?:[\d,]*\d)?"),  # rupee amounts (not a trailing comma)
    re.compile(r"\[[a-z0-9][a-z0-9-]*\]"),  # RAG citation tags
    re.compile(r"I don't have verified source data", re.I),
)


MIN_RENT_INR = 5000


def _normalize_rent(value: object) -> int | None:
    """Validate the LLM's budget: '25' means ₹25,000; anything below ₹5,000 is not a real budget."""
    try:
        rent = int(float(str(value).replace(",", "").replace("₹", "").strip()))
    except (TypeError, ValueError):
        return None
    if 5 <= rent < 1000:  # "25" / "25k" mis-read as rupees
        rent *= 1000
    return rent if rent >= MIN_RENT_INR else None


def _facts_to_keep(draft: str) -> list[str]:
    """Exact substrings a phrased reply must still contain."""
    found: list[str] = []
    for pattern in _FACT_PATTERNS:
        for fact in pattern.findall(draft):
            if fact not in found:
                found.append(fact)
    return found


_CITATION_LIKE = re.compile(r"[a-z0-9_]+(?:[-:.][a-z0-9_]+)+")


def _drop_unknown_citations(text: str, valid_ids: set[str]) -> str:
    """Remove [..] citations that are not retrieved chunk IDs, so the model can't invent sources."""

    def keep(match: re.Match[str]) -> str:
        inner = match.group(1)
        ids = [part.strip() for part in inner.split(",")]
        if ids and all(i in valid_ids for i in ids):
            return match.group(0)
        if all(_CITATION_LIKE.fullmatch(i) for i in ids):
            return ""  # looks like a source tag but was not retrieved: drop it
        return " " + inner  # ordinary bracketed words, e.g. "[100 Foot Road]": keep the words

    cleaned = re.sub(r"\s*\[([^\[\]]+)\]", keep, text)
    return re.sub(r"\s+([.,;:])", r"\1", cleaned).strip()


def _strip_reasoning(content: str | None) -> str:
    """Remove <think>...</think> blocks some reasoning models (e.g. Qwen3) put in content."""
    return re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()


def _asks_about_dropped(low: str) -> bool:
    """True for questions about excluded listings, not any sentence containing 'drop'."""
    return bool(
        re.search(r"\bwhy\b.*\b(drop|dropped|remove|removed|exclude|excluded|left out)\b", low)
        or re.search(r"\b(was|were|got|get|been|is|are)\s+(dropped|removed|excluded|left out)\b", low)
        or re.search(r"\b(dropped|removed|excluded)\s+(ones|listings|flats|homes|properties)\b", low)
    )


def _parse_visit_slot(text: str, now: datetime | None = None) -> datetime:
    """Parse 'tomorrow at 4 PM' / 'Saturday 11am' / 'today 6:30 pm' into a future IST slot."""
    low = text.lower()
    now = now or datetime.now(IST)
    day = now.date() + timedelta(days=1)
    if "today" in low or "tonight" in low:
        day = now.date()
    elif "day after tomorrow" in low:
        day = now.date() + timedelta(days=2)
    else:
        for idx, name in enumerate(WEEKDAYS):
            if re.search(rf"\b{name}\b", low):
                ahead = (idx - now.weekday()) % 7 or 7
                day = now.date() + timedelta(days=ahead)
                break

    hour, minute = DEFAULT_VISIT_HOUR, 0
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\b", low)
    if m:
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)
        minute = int(m.group(2) or 0)
    elif "morning" in low:
        hour = 11
    elif "evening" in low:
        hour = 18

    slot = datetime.combine(day, datetime.min.time(), IST).replace(hour=min(hour, 23), minute=min(minute, 59))
    if slot <= now:
        slot += timedelta(days=1)
    return slot


def _pick_shortlist_item(shortlist: list[ShortlistItem], text: str) -> ShortlistItem:
    """Choose the listing the user named (id, society, or ordinal); default to the top-ranked one."""
    low = text.lower()
    for item in shortlist:
        if item.listing_id.lower() in low or item.listing.society_name.lower() in low:
            return item
    for word, pos in ORDINALS.items():
        if re.search(rf"\b{word}\b", low) and pos <= len(shortlist):
            return shortlist[pos - 1]
    m = re.search(r"\b(?:number|no\.?|#)\s*(\d)\b", low)
    if m and 1 <= int(m.group(1)) <= len(shortlist):
        return shortlist[int(m.group(1)) - 1]
    return shortlist[0]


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
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        api_key = _llm_api_key(base_url)
        # Provider-specific request fields, e.g. {"chat_template_kwargs": {"enable_thinking": false}} for NVIDIA.
        self.llm_extra_body = _llm_extra_body()
        # Retries are handled in _llm_complete so rate-limit waits follow the provider's Retry-After.
        self.openai = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=LLM_TIMEOUT_SEC, max_retries=0) if api_key else None
        self.model = os.getenv("OPENAI_MODEL", "llama-3.1-8b-instant")
        # When true (default) every turn must be understood by the LLM; failures are reported to the
        # user instead of silently answering with keyword rules. Set LLM_REQUIRED=false for offline tests.
        self.llm_required = os.getenv("LLM_REQUIRED", "true").strip().lower() not in ("0", "false", "no", "off")

    async def _llm_complete(self, **kwargs) -> str:
        """Call the LLM and return its text (reasoning stripped)."""
        message = await self._llm_message(**kwargs)
        return _strip_reasoning(message.content)

    async def _llm_message(self, **kwargs):
        """Call the LLM, waiting out rate limits within LLM_MAX_WAIT_SEC; raise LLMUnavailableError on failure.

        Returns the raw assistant message (content, tool_calls, reasoning) for agent loops.
        """
        if self.openai is None:
            raise LLMUnavailableError(
                "not_configured", "The language model is not configured. Set GROQ_API_KEY and restart the backend."
            )
        deadline = time.monotonic() + LLM_MAX_WAIT_SEC
        attempt = 0
        while True:
            try:
                if self.llm_extra_body:
                    kwargs.setdefault("extra_body", self.llm_extra_body)
                resp = await self.openai.chat.completions.create(model=self.model, **kwargs)
                return resp.choices[0].message
            except RateLimitError as exc:
                wait = _retry_after_seconds(exc) or min(2.0**attempt, 8.0)
                if time.monotonic() + wait > deadline:
                    logger.warning("LLM rate-limited; giving up (retry after %.1fs)", wait)
                    raise LLMUnavailableError(
                        "rate_limited", "The language model is busy (rate limit reached).", retry_after=wait
                    ) from exc
                logger.info("LLM rate-limited; waiting %.1fs (attempt %d)", wait, attempt + 1)
                await asyncio.sleep(wait + 0.2)
            except (APITimeoutError, APIConnectionError, InternalServerError) as exc:
                if attempt >= 1 or time.monotonic() + 1 > deadline:
                    logger.warning("LLM unreachable: %s", type(exc).__name__)
                    raise LLMUnavailableError(
                        "unreachable", "The language model is not responding.", retry_after=3.0
                    ) from exc
                await asyncio.sleep(1.0)
            except APIStatusError as exc:
                logger.warning("LLM error status=%s", exc.status_code)
                raise LLMUnavailableError("error", f"The language model returned an error ({exc.status_code}).") from exc
            attempt += 1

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

        reply_from_llm = False
        if intent in (AgentIntent.PROVIDE_PREFS, AgentIntent.CLARIFY):
            # CLARIFY answers ("4", "HSR") still carry preferences; keep whatever the LLM extracted.
            before = state.preferences.model_dump()
            if llm_parsed is not None:
                self._merge_preferences(state.preferences, llm_parsed.get("preferences") or {})
            else:  # only when LLM_REQUIRED=false
                self._extract_preferences(text, state.preferences)
            prefs_changed = state.preferences.model_dump() != before
            if state.phase in (SessionPhase.SHORTLIST_ACTIVE, SessionPhase.BOOKED) and not prefs_changed:
                # Small talk ("thank you", "ok") after a shortlist must not restart the search.
                reply = self._shortlist_followup_reply(state)
            else:
                reply = self._preference_reply(state, llm_parsed)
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
            reply, sources, explain_ms = await self._explain(state, text, intent)
            if explain_ms is not None:
                reply_from_llm = True
                mcp_trace.append(
                    MCPTrace(tool_name=f"llm:{self.model}:explain", status="ok", latency_ms=explain_ms, cached=False)
                )
        elif intent == AgentIntent.BOOK_VISIT:
            reply = self._book_from_voice(state, text)
        elif state.phase in (SessionPhase.SHORTLIST_ACTIVE, SessionPhase.BOOKED):
            reply = self._shortlist_followup_reply(state)
        else:
            reply = self._preference_reply(state, llm_parsed)

        if not reply_from_llm:
            # The code decides what happened (facts, next step); the LLM says it naturally.
            reply, phrase_ms = await self._phrase_reply(
                text, reply, state.preferences.model_dump_json(exclude_none=True, exclude_defaults=True)
            )
            if phrase_ms is not None:
                mcp_trace.append(
                    MCPTrace(tool_name=f"llm:{self.model}:reply", status="ok", latency_ms=phrase_ms, cached=False)
                )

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
        """Classify intent and extract slots/delta ops with the LLM.

        Raises LLMUnavailableError when the LLM is required; returns None (rule fallback) otherwise.
        """
        try:
            return await self._llm_parse_turn_strict(state, text)
        except LLMUnavailableError:
            if self.llm_required:
                raise
            return None

    async def _llm_parse_turn_strict(self, state: SessionState, text: str) -> dict:
        last_assistant = next((t.text for t in reversed(state.turn_history) if t.role == "assistant"), None)
        prompt = (
            "Extract intent and structured parameters from the user's rental search message as strict JSON.\n"
            f"Current phase: {state.phase.value}\n"
            f"Current preferences: {state.preferences.model_dump_json()}\n"
            f"Assistant's last message: {last_assistant or '(none)'}\n"
            "If the user's message is a short answer to the assistant's last question (e.g. '4', 'two', "
            "'HSR', '35k'), intent is PROVIDE_PREFS and put the answer in the slot that question asked for "
            "(e.g. a number after a bedrooms question is bhk; after a budget question it is max_rent_inr in rupees).\n"
            "Allowed intents: PROVIDE_PREFS, CONFIRM_CONSTRAINTS, REFINE_SHORTLIST, "
            "EXPLAIN_LISTING, EXPLAIN_AREA, BOOK_VISIT, CLARIFY.\n"
            "If phase is CONFIRMATION and user agrees (yes/ok/go ahead/generate), intent MUST be CONFIRM_CONSTRAINTS.\n"
            "If phase is SHORTLIST_ACTIVE or BOOKED and user adds/modifies a filter (e.g. pet-friendly, budget, metro, balcony), intent MUST be REFINE_SHORTLIST.\n"
            "If user asks why a listing was picked or dropped or about commute, intent MUST be EXPLAIN_LISTING.\n"
            "If user asks what an area is like or about neighborhood safety/groundwater, intent MUST be EXPLAIN_AREA.\n"
            "Allowed delta_ops[].op: DROP_ABOVE_RENT, MAX_METRO_MIN, REQUIRE_AMENITY, REQUIRE_PET_FRIENDLY, ADD_ONE_WITH_AMENITY, CHANGE_BHK, CHANGE_NEIGHBORHOOD.\n"
            "Only Koramangala, Indiranagar and HSR Layout are covered. List any other Bengaluru area the user "
            "asks to live in under unsupported_areas (not their office or commute point).\n"
            "max_rent_inr is a monthly amount in rupees: '25k' or '25' means 25000, '1.2 lakh' means 120000.\n"
            "Always include intent. Return ONLY JSON with keys: "
            '{"intent": str, "preferences": {"neighborhoods": [], "bhk": int|null, "max_rent_inr": int|null, '
            '"commute_point": str|null, "must_haves": []}, "delta_ops": [{"op": str, "value": any}], '
            '"unsupported_areas": []}\n'
            f"User message: {text}"
        )
        # Re-ask with the specific problem if the model returns bad JSON or no valid intent.
        messages: list[dict] = [{"role": "user", "content": prompt}]
        for attempt in range(3):
            raw = await self._llm_complete(
                messages=messages,
                temperature=0.0,
                max_tokens=220,
                response_format={"type": "json_object"},
            )
            problem = None
            data: dict = {}
            try:
                parsed = json.loads(raw)
                data = {str(k).lower(): v for k, v in parsed.items()} if isinstance(parsed, dict) else {}
                if not data:
                    problem = "Your reply was not a JSON object."
            except json.JSONDecodeError:
                problem = "Your reply was not valid JSON."
            intent_str = str(data.get("intent") or "").strip().upper().replace(" ", "_")
            if problem is None and intent_str not in AgentIntent.__members__:
                problem = f"Your reply had intent {intent_str!r}, which is not one of the allowed intents."
            if problem:
                logger.warning("LLM parse rejected (attempt %d): %s raw=%s", attempt + 1, problem, raw[:300])
                messages = [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": raw[:1000]},
                    {"role": "user", "content": f"{problem} Return the complete JSON again, including a valid intent."},
                ]
                continue
            return {
                "intent": AgentIntent(intent_str),
                "preferences": data.get("preferences") or {},
                "delta_ops": data.get("delta_ops") or [],
                "unsupported_areas": [
                    str(a).strip()
                    for a in (data.get("unsupported_areas") or [])
                    if str(a).strip() and not _match_canonical_neighborhoods(str(a))
                ],
            }
        raise LLMUnavailableError("bad_output", "The language model could not understand that message.", retry_after=1.0)

    def _merge_preferences(self, prefs: Preferences, extracted: dict) -> None:
        for area in extracted.get("neighborhoods") or []:
            for canonical in _match_canonical_neighborhoods(str(area)):
                if canonical not in prefs.neighborhoods:
                    prefs.neighborhoods.append(canonical)
        if extracted.get("bhk") is not None:
            try:
                bhk = int(extracted["bhk"])
                if 1 <= bhk <= 6:
                    prefs.bhk = bhk
            except (TypeError, ValueError):
                pass
        if extracted.get("max_rent_inr") is not None:
            rent = _normalize_rent(extracted["max_rent_inr"])
            if rent is not None:
                prefs.max_rent_inr = rent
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

    async def _phrase_reply(self, user_text: str, draft: str, known: str = "") -> tuple[str, int | None]:
        """Have the LLM say the code's draft reply naturally, keeping every fact verbatim.

        Returns (reply, latency_ms or None when no LLM call was made). If the model drops a fact
        twice, the exact draft is used so IDs, rents and confirmation codes are never lost.
        """
        if self.openai is None and not self.llm_required:
            return draft, None
        must_keep = _facts_to_keep(draft)
        prompt = (
            "You are Property Scout, a friendly, concise Bengaluru rental assistant. Your reply is shown in "
            "chat and read aloud.\n"
            "Reply to the user in your own words, conveying everything in the DRAFT below in 1-3 short, warm "
            "sentences. Briefly acknowledge what the user just said before moving on. Do not copy the draft "
            "word for word.\n"
            "Rules: keep every fact from the draft exactly as written, including listing IDs, names, rupee "
            "amounts (e.g. ₹35,000), dates, times, confirmation codes and [citation] tags. Do not add any facts, "
            "listings, numbers or areas that are not in the draft. If the draft ends with a question, end with "
            "that question. Plain text only: no markdown, lists or quotes.\n\n"
            f"User said: {user_text}\n"
            + (f"What you now know about their search: {known}\n" if known else "")
            + f"DRAFT: {draft}\n"
            "Reply:"
        )
        t0 = time.perf_counter()
        for attempt in range(2):
            try:
                out = await self._llm_complete(
                    messages=[{"role": "user", "content": prompt}], temperature=0.3, max_tokens=180
                )
            except LLMUnavailableError:
                if self.llm_required:
                    raise
                return draft, None
            out = out.strip().strip('"').strip()
            missing = [fact for fact in must_keep if fact not in out]
            if out and not missing:
                return out, int((time.perf_counter() - t0) * 1000)
            logger.warning("Phrased reply dropped facts %s (attempt %d)", missing, attempt + 1)
        return draft, int((time.perf_counter() - t0) * 1000)

    def _shortlist_followup_reply(self, state: SessionState) -> str:
        """Reply to small talk once a shortlist exists, without changing the search."""
        if state.phase == SessionPhase.BOOKED and state.booking.confirmation_code:
            return (
                f"You're welcome. Your visit is booked with code {state.booking.confirmation_code}. "
                "Would you like to look at other listings or change your filters?"
            )
        count = len(state.shortlist)
        if count:
            return (
                f"You're welcome. You have {count} listing(s) on your shortlist. "
                "I can explain one, change your filters, or book a site visit. What would you like?"
            )
        return "You're welcome. Would you like to relax a filter, like the budget or area, to see more listings?"

    def _preference_reply(self, state: SessionState, llm_parsed: dict | None) -> str:
        """Template reply for preference turns; no second LLM round trip."""
        next_step = self._handle_preference_step(state)
        unsupported = (llm_parsed or {}).get("unsupported_areas") or []
        if not unsupported:
            return next_step
        names = ", ".join(dict.fromkeys(unsupported))
        return (
            f"I only have verified listings in Koramangala, Indiranagar and HSR Layout, "
            f"so I can't search {names}. {next_step}"
        )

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
        must_str = f", {', '.join(m.replace('_', ' ') for m in p.must_haves)}" if p.must_haves else ""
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
            f"Found {len(items)} matching listing(s) in {', '.join(state.preferences.neighborhoods or ['Bengaluru'])}: "
            + "; ".join(
                f"{i.listing.society_name} ({i.listing_id}), {i.listing.bedrooms_bhk}BHK at ₹{i.listing.rent_inr:,}/mo"
                for i in items
            )
            + ". The cards show transit and nearby amenities from OpenStreetMap.",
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
        if not ops and llm_ops is None:  # regex parsing only when LLM_REQUIRED=false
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
    ) -> tuple[str, list[Citation], int | None]:
        """Answer explain questions. Returns (reply, sources, llm_latency_ms or None when no LLM was used)."""
        low = text.lower()
        if _asks_about_dropped(low):
            if not state.dropped_listings:
                return "No listings were dropped for your current constraints.", [], None
            named = [d for d in state.dropped_listings if d.listing_id.lower() in low]
            if named:
                return " ".join(f"{d.listing_id} was dropped: {d.reason}." for d in named), [], None
            reasons = "; ".join(f"{d.listing_id}: {d.reason}" for d in state.dropped_listings[:5])
            more = len(state.dropped_listings) - 5
            suffix = f" (and {more} more; ask about a listing ID for its reason)" if more > 0 else ""
            return f"Listings dropped from your search: {reasons}{suffix}.", [], None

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
                None,
            )

        if intent == AgentIntent.EXPLAIN_LISTING and not state.shortlist:
            return "There is no active shortlist yet. Share and confirm your preferences first.", [], None

        target = state.shortlist[0] if state.shortlist else None
        area = mentioned_area or (target.listing.neighborhood if target else "Koramangala")
        cites = self.rag.retrieve(area, text, top_k=3)

        if not cites:
            return f"I don't have verified source data on that topic for {area}.", [], None

        # If asking about a specific unindexed topic (e.g. groundwater/crime stats not in chunks)
        chunk_blob = " ".join(c.excerpt.lower() for c in cites)
        for probe in ("groundwater", "flood", "crime rate", "street light"):
            if probe in low and probe not in chunk_blob:
                return (
                    f"I don't have verified source data on {probe} in {area}. "
                    f"Based on available sources [{cites[0].chunk_id}]: {cites[0].excerpt}",
                    cites,
                    None,
                )

        listing_ctx = (
            f"Listing: {target.listing.society_name} ({target.listing.listing_id}), "
            f"{target.listing.bedrooms_bhk}BHK in {target.listing.neighborhood}, ₹{target.listing.rent_inr:,}/mo, "
            f"amenities={target.listing.amenities}, pet_friendly={target.listing.pet_friendly}, "
            f"match_reasons={target.match_reasons}.\n"
            if target
            else f"Area focus: {area} (no shortlist generated yet).\n"
        )
        if target and target.osm_snapshot.status == "ok":
            snap = target.osm_snapshot
            metro_part = (
                f"Nearest metro: {snap.nearest_metro.name} ({snap.nearest_metro.distance_m}m straight line, "
                f"~{snap.nearest_metro.walk_min} min walk)"
                if snap.nearest_metro
                else "No metro station within 2.5 km in OpenStreetMap"
            )
            osm_summary = f"{metro_part}; within 500m: {', '.join(snap.amenities_within_500m) or 'none found'}"
        else:
            osm_summary = "OpenStreetMap data unavailable for this listing"
        rag_context = "\n".join(f"[{c.chunk_id}] ({c.section_heading}): {c.excerpt}" for c in cites)
        prompt = (
            "You are Property Scout. Answer the user's question concisely and naturally using ONLY the provided "
            "listing facts, OpenStreetMap data, and RAG excerpts. "
            "Include inline [chunk_id] citations for neighborhood claims. "
            "If the user asks why a listing was picked, explain how its rent, BHK, area and amenities meet their "
            "preferences below, and mention the OpenStreetMap transit data. "
            "Only say \"I don't have verified source data on that topic.\" if the user asks about a specific "
            "neighborhood fact (e.g. groundwater, flooding, crime rate) that is not covered in the provided data.\n\n"
            f"User preferences: {state.preferences.model_dump_json(exclude_none=True)}\n"
            f"{listing_ctx}"
            f"OSM: {osm_summary}\n"
            f"RAG:\n{rag_context}\n\n"
            f"User question: {text}"
        )
        t_llm = time.perf_counter()
        try:
            content = await self._llm_complete(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
                max_tokens=200,
            )
        except LLMUnavailableError:
            if self.llm_required:
                raise
            content = ""
        content = _drop_unknown_citations(content, {c.chunk_id for c in cites})
        if content:
            return content, cites, int((time.perf_counter() - t_llm) * 1000)
        if self.llm_required:
            raise LLMUnavailableError("bad_output", "The language model returned an empty answer.", retry_after=1.0)

        # Template answers below are used only when LLM_REQUIRED=false.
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
                None,
            )

        summary = " ".join(f"{c.excerpt} [{c.chunk_id}]" for c in cites[:2])
        return f"Verified neighborhood notes for {area}: {summary}", cites, None

    def _book_from_voice(self, state: SessionState, text: str) -> str:
        if not state.shortlist:
            return "You don't have an active shortlist yet—generate a shortlist before booking a visit."
        chosen = _pick_shortlist_item(state.shortlist, text)
        slot_iso = _parse_visit_slot(text).isoformat()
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
        when = datetime.fromisoformat(slot_iso).strftime("%A %d %B at %I:%M %p").replace(" 0", " ")
        return (
            f"Booked site visit for {chosen.listing.society_name} ({chosen.listing_id}) on {when}. "
            f"Confirmation code: {code}."
        )

    @staticmethod
    def generate_confirmation_code(session_id: str, listing_id: str, slot_iso: str) -> str:
        digest = hashlib.sha256(f"{session_id}:{listing_id}:{slot_iso}".encode("utf-8")).hexdigest()[:4].upper()
        return f"PS-2026-{digest}"
