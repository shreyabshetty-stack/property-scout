import type {
  BookResponse,
  ChatResponse,
  OwnerBooking,
  OwnerListing,
  OwnerListingCreatePayload,
  SessionState,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) || "";

export async function createSession(): Promise<{ session_id: string; state: SessionState }> {
  const res = await fetch(`${API_BASE}/api/session`, { method: "POST" });
  if (!res.ok) throw new Error(`Failed to create session (${res.status})`);
  return res.json();
}

export async function transcribeAudio(blob: Blob, sessionId: string): Promise<string> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");
  const res = await fetch(`${API_BASE}/api/transcribe?session_id=${encodeURIComponent(sessionId)}`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    let detail = `Transcription failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string };
      if (errBody.detail) detail = `${detail}: ${errBody.detail}`;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  const data = (await res.json()) as { transcript: string };
  return data.transcript;
}

export async function sendChat(sessionId: string, message: string): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok) throw new Error(`Chat request failed (${res.status})`);
  return res.json();
}

export async function bookVisit(
  sessionId: string,
  listingId: string,
  slotIso: string,
  recipientEmail?: string
): Promise<BookResponse> {
  const res = await fetch(`${API_BASE}/api/book`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      listing_id: listingId,
      slot_iso: slotIso,
      recipient_email: recipientEmail || null,
    }),
  });
  if (!res.ok) throw new Error(`Booking failed (${res.status})`);
  return res.json();
}

export async function fetchOwnerListings(): Promise<{
  listings: OwnerListing[];
  total_active: number;
  max_listings: number;
}> {
  const res = await fetch(`${API_BASE}/api/owner/listings`);
  if (!res.ok) throw new Error(`Failed to fetch owner listings (${res.status})`);
  return res.json();
}

export async function createOwnerListing(
  payload: OwnerListingCreatePayload
): Promise<{ listing: OwnerListing; total_active: number }> {
  const res = await fetch(`${API_BASE}/api/owner/listings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let detail = `Failed to create listing (${res.status})`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

export async function toggleOwnerListing(
  listingId: string,
  isActive: boolean
): Promise<{ listing: OwnerListing; total_active: number }> {
  const res = await fetch(`${API_BASE}/api/owner/listings/${encodeURIComponent(listingId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_active: isActive }),
  });
  if (!res.ok) {
    let detail = `Failed to update listing (${res.status})`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

export async function fetchOwnerBookings(): Promise<{ bookings: OwnerBooking[] }> {
  const res = await fetch(`${API_BASE}/api/owner/bookings`);
  if (!res.ok) throw new Error(`Failed to fetch owner bookings (${res.status})`);
  return res.json();
}

export async function updateBookingStatus(
  confirmationCode: string,
  status: "pending" | "confirmed" | "cancelled"
): Promise<{ booking: OwnerBooking }> {
  const res = await fetch(`${API_BASE}/api/owner/bookings/${encodeURIComponent(confirmationCode)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  if (!res.ok) throw new Error(`Failed to update booking (${res.status})`);
  return res.json();
}

const ttsBlobCache = new Map<string, Blob>();

export function cleanTtsText(text: string): string {
  return text.replace(/\[[^\]]+\]/g, "").replace(/[*#_`]/g, "").trim();
}

export async function synthesizeSpeech(text: string): Promise<Blob | null> {
  const cleaned = cleanTtsText(text);
  if (!cleaned) return null;
  const cached = ttsBlobCache.get(cleaned);
  if (cached) return cached;

  const res = await fetch(`${API_BASE}/api/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: cleaned }),
  });
  if (res.status === 204 || !res.ok) return null;
  const blob = await res.blob();
  if (blob.size > 0) {
    ttsBlobCache.set(cleaned, blob);
    return blob;
  }
  return null;
}
