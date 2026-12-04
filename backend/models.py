"""Pydantic models for SessionState, listings, MCP snapshots, RAG citations, and API contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class SessionPhase(str, Enum):
    PREFERENCE_COLLECTION = "PREFERENCE_COLLECTION"
    CONFIRMATION = "CONFIRMATION"
    SHORTLIST_ACTIVE = "SHORTLIST_ACTIVE"
    BOOKED = "BOOKED"


class AgentIntent(str, Enum):
    PROVIDE_PREFS = "PROVIDE_PREFS"
    CONFIRM_CONSTRAINTS = "CONFIRM_CONSTRAINTS"
    REFINE_SHORTLIST = "REFINE_SHORTLIST"
    EXPLAIN_LISTING = "EXPLAIN_LISTING"
    EXPLAIN_AREA = "EXPLAIN_AREA"
    BOOK_VISIT = "BOOK_VISIT"
    SEND_SUMMARY = "SEND_SUMMARY"
    CLARIFY = "CLARIFY"


class DeltaOpType(str, Enum):
    DROP_ABOVE_RENT = "DROP_ABOVE_RENT"
    MAX_METRO_MIN = "MAX_METRO_MIN"
    REQUIRE_AMENITY = "REQUIRE_AMENITY"
    REQUIRE_PET_FRIENDLY = "REQUIRE_PET_FRIENDLY"
    ADD_ONE_WITH_AMENITY = "ADD_ONE_WITH_AMENITY"
    CHANGE_BHK = "CHANGE_BHK"
    CHANGE_NEIGHBORHOOD = "CHANGE_NEIGHBORHOOD"


class DeltaOperation(BaseModel):
    op: DeltaOpType
    value: Any = None


class Preferences(BaseModel):
    neighborhoods: list[str] = Field(default_factory=list)
    bhk: int | None = None
    max_rent_inr: int | None = None
    commute_point: str | None = None
    max_metro_walk_min: int | None = None
    must_haves: list[str] = Field(default_factory=list)
    nice_to_haves: list[str] = Field(default_factory=list)


class Listing(BaseModel):
    listing_id: str
    source_pin_id: str
    source_url: str
    availability_status: Literal["available"]
    neighborhood: str
    sub_locality: str
    latitude: float
    longitude: float
    rent_inr: int
    deposit_inr: int
    bedrooms_bhk: int
    sqft: int | None = None
    furnishing: str
    society_name: str
    amenities: list[str] = Field(default_factory=list)
    pet_friendly: bool = False
    scraped_at: str
    pii_verified_clean: bool = True


class MetroInfo(BaseModel):
    name: str
    distance_m: int
    walk_min: int


class OSMSnapshot(BaseModel):
    status: Literal["ok", "unavailable"] = "ok"
    nearest_metro: MetroInfo | None = None
    amenities_within_500m: list[str] = Field(default_factory=list)
    commute_note: str | None = None
    error: str | None = None


class Citation(BaseModel):
    chunk_id: str
    neighborhood: str
    topic: str
    source_title: str
    source_url: str
    section_heading: str
    excerpt: str
    score: float | None = None


class ShortlistItem(BaseModel):
    listing_id: str
    rank: int
    listing: Listing
    match_reasons: list[str] = Field(default_factory=list)
    osm_snapshot: OSMSnapshot = Field(default_factory=OSMSnapshot)
    rag_citations: list[str] = Field(default_factory=list)


class DroppedListing(BaseModel):
    listing_id: str
    reason: str


class Booking(BaseModel):
    listing_id: str | None = None
    slot_iso: str | None = None
    confirmation_code: str | None = None


class TurnRecord(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    intent: AgentIntent | None = None


class SessionState(BaseModel):
    session_id: str
    phase: SessionPhase = SessionPhase.PREFERENCE_COLLECTION
    clarifying_questions_asked: int = 0
    preferences: Preferences = Field(default_factory=Preferences)
    shortlist: list[ShortlistItem] = Field(default_factory=list)
    dropped_listings: list[DroppedListing] = Field(default_factory=list)
    booking: Booking = Field(default_factory=Booking)
    turn_history: list[TurnRecord] = Field(default_factory=list)


class MCPTrace(BaseModel):
    tool_name: str
    listing_id: str | None = None
    status: str
    latency_ms: int = 0
    cached: bool = False


class ShortlistDiff(BaseModel):
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    kept: list[str] = Field(default_factory=list)


class SessionCreateResponse(BaseModel):
    session_id: str
    state: SessionState


class TranscribeResponse(BaseModel):
    transcript: str
    provider: str | None = None


class ChatRequest(BaseModel):
    session_id: str = Field(max_length=64)
    message: str = Field(max_length=1000)


class ChatResponse(BaseModel):
    state: SessionState
    reply_text: str
    sources: list[Citation] = Field(default_factory=list)
    mcp_trace: list[MCPTrace] = Field(default_factory=list)
    diff: ShortlistDiff = Field(default_factory=ShortlistDiff)


class BookRequest(BaseModel):
    session_id: str = Field(max_length=64)
    listing_id: str = Field(max_length=40)
    slot_iso: str = Field(max_length=40)
    recipient_email: str | None = Field(default=None, max_length=254)


class BookResponse(BaseModel):
    state: SessionState
    confirmation_code: str
    email_dispatched: bool = False


class HealthResponse(BaseModel):
    status: str
    listings_loaded: int
    rag_chunks_loaded: int
    mcp_tools: list[str] = Field(default_factory=list)
    llm_model: str | None = None
    llm_required: bool = True
    rag_mode: str = "bm25"
