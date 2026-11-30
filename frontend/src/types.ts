export type SessionPhase =
  | "PREFERENCE_COLLECTION"
  | "CONFIRMATION"
  | "SHORTLIST_ACTIVE"
  | "BOOKED";

export interface Preferences {
  neighborhoods: string[];
  bhk: number | null;
  max_rent_inr: number | null;
  commute_point: string | null;
  max_metro_walk_min: number | null;
  must_haves: string[];
  nice_to_haves: string[];
}

export interface Listing {
  listing_id: string;
  source_pin_id: string;
  source_url: string;
  availability_status: "available";
  neighborhood: string;
  sub_locality: string;
  latitude: number;
  longitude: number;
  rent_inr: number;
  deposit_inr: number;
  bedrooms_bhk: number;
  sqft: number | null;
  furnishing: string;
  society_name: string;
  amenities: string[];
  pet_friendly: boolean;
  scraped_at: string;
  pii_verified_clean: boolean;
}

export interface MetroInfo {
  name: string;
  distance_m: number;
  walk_min: number;
}

export interface OSMSnapshot {
  status: "ok" | "unavailable";
  nearest_metro: MetroInfo | null;
  amenities_within_500m: string[];
  commute_note: string | null;
  error: string | null;
}

export interface Citation {
  chunk_id: string;
  neighborhood: string;
  topic: string;
  source_title: string;
  source_url: string;
  section_heading: string;
  excerpt: string;
}

export interface ShortlistItem {
  listing_id: string;
  rank: number;
  listing: Listing;
  match_reasons: string[];
  osm_snapshot: OSMSnapshot;
  rag_citations: string[];
}

export interface DroppedListing {
  listing_id: string;
  reason: string;
}

export interface Booking {
  listing_id: string | null;
  slot_iso: string | null;
  confirmation_code: string | null;
}

export interface TurnRecord {
  role: "user" | "assistant";
  text: string;
  intent: string | null;
}

export interface SessionState {
  session_id: string;
  phase: SessionPhase;
  clarifying_questions_asked: number;
  preferences: Preferences;
  shortlist: ShortlistItem[];
  dropped_listings: DroppedListing[];
  booking: Booking;
  turn_history: TurnRecord[];
}

export interface MCPTrace {
  tool_name: string;
  listing_id: string | null;
  status: string;
  latency_ms: number;
  cached: boolean;
}

export interface ShortlistDiff {
  added: string[];
  removed: string[];
  kept: string[];
}

export interface ChatResponse {
  state: SessionState;
  reply_text: string;
  sources: Citation[];
  mcp_trace: MCPTrace[];
  diff: ShortlistDiff;
}

export interface BookResponse {
  state: SessionState;
  confirmation_code: string;
  email_dispatched: boolean;
}

export interface OwnerListing extends Listing {
  is_active: boolean;
  source?: string;
}

export interface OwnerListingCreatePayload {
  neighborhood: "Koramangala" | "Indiranagar" | "HSR Layout";
  sub_locality: string;
  society_name: string;
  rent_inr: number;
  deposit_inr: number;
  bedrooms_bhk: number;
  sqft?: number | null;
  furnishing: "Unfurnished" | "Semi-Furnished" | "Fully Furnished";
  amenities: string[];
  pet_friendly: boolean;
}

export interface OwnerBooking {
  confirmation_code: string;
  session_id: string;
  listing_id: string;
  society_name: string;
  neighborhood: string;
  slot_iso: string;
  status: "pending" | "confirmed" | "cancelled";
  created_at: string;
}
