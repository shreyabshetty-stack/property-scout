import type {
  BookResponse,
  ChatResponse,
  SessionState,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) || "";

// ---- Requests: timeouts and plain-language errors ---------------------------------------------

const RETRYABLE_LLM_CODES = new Set(["rate_limited", "unreachable", "bad_output"]);

/**
 * A failed request, with a message written for the renter and a machine-readable `code` the UI
 * uses to offer the right recovery (retry, reconnect, start a new search).
 */
export class ChatError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string | null = null,
    readonly retryAfterSec: number | null = null
  ) {
    super(message);
    this.name = "ChatError";
  }

  /** The model was busy or misread the turn: worth one automatic retry. */
  get retryable(): boolean {
    return this.code !== null && RETRYABLE_LLM_CODES.has(this.code);
  }
}
export { ChatError as ApiError };

const STATUS_MESSAGES: Record<number, { code: string; message: string }> = {
  404: { code: "session_expired", message: "This conversation has expired. Start a new search to continue." },
  413: { code: "too_large", message: "That recording is too long. Keep voice messages under about a minute." },
  422: { code: "invalid", message: "Something in that request wasn't valid. Check it and try again." },
  429: {
    code: "rate_limited",
    message: "You've sent a lot of messages this hour. Wait a few minutes and try again.",
  },
};

async function request<T>(path: string, init: RequestInit, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, signal: controller.signal });
  } catch (err) {
    if (controller.signal.aborted) {
      throw new ChatError("That took too long to answer. Try again.", 0, "timeout");
    }
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      throw new ChatError("You're offline. Check your connection and try again.", 0, "offline");
    }
    throw new ChatError(
      "Can't reach Property Scout right now. Check that the server is running, then try again.",
      0,
      "unreachable_server"
    );
  } finally {
    window.clearTimeout(timer);
  }

  if (res.ok) return (await res.json()) as T;

  // The backend reports LLM problems as {detail: {code, message, retry_after}} with a 503.
  const raw = await res.text().catch(() => "");
  let detail: unknown = null;
  try {
    detail = (JSON.parse(raw) as { detail?: unknown }).detail ?? null;
  } catch {
    // non-JSON error body
  }
  let retryAfter: number | null = null;
  const header = Number(res.headers.get("Retry-After"));
  if (Number.isFinite(header) && header > 0) retryAfter = header;

  if (detail && typeof detail === "object" && !Array.isArray(detail) && "code" in detail) {
    const d = detail as { code?: string; message?: string; retry_after?: number | null };
    throw new ChatError(
      d.message ?? "The assistant is unavailable right now. Try again in a moment.",
      res.status,
      d.code ?? null,
      d.retry_after ?? retryAfter
    );
  }
  const known = STATUS_MESSAGES[res.status];
  if (known) {
    // Server wording for these statuses is technical ("Session not found or expired"); use ours.
    throw new ChatError(known.message, res.status, known.code, retryAfter);
  }
  // Gateways answer 502/503/504 when the backend is down; the dev proxy answers an empty 500.
  if (res.status === 502 || res.status === 503 || res.status === 504 || (res.status === 500 && !raw.trim())) {
    // A proxy or gateway answered because the backend itself is down or restarting.
    throw new ChatError(
      "Can't reach Property Scout right now. Check that the server is running, then try again.",
      res.status,
      "unreachable_server"
    );
  }
  if (res.status === 400 && typeof detail === "string") {
    throw new ChatError(detail, res.status, "bad_request");
  }
  throw new ChatError("Something went wrong on our side. Try again in a moment.", res.status, "server_error");
}

export function createSession(): Promise<{ session_id: string; state: SessionState }> {
  return request("/api/session", { method: "POST" }, 10_000);
}

export async function transcribeAudio(blob: Blob, sessionId: string): Promise<string> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");
  const data = await request<{ transcript: string }>(
    `/api/transcribe?session_id=${encodeURIComponent(sessionId)}`,
    { method: "POST", body: form },
    30_000
  );
  return data.transcript;
}

/** Longest a single typed or spoken message may be (the backend enforces the same limit). */
export const MAX_MESSAGE_CHARS = 1000;

export function sendChat(sessionId: string, message: string): Promise<ChatResponse> {
  return request(
    "/api/chat",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: message.slice(0, MAX_MESSAGE_CHARS) }),
    },
    // The agent may reason and call several tools; allow for it, but never spin forever.
    120_000
  );
}

export function bookVisit(
  sessionId: string,
  listingId: string,
  slotIso: string,
  recipientEmail?: string
): Promise<BookResponse> {
  return request(
    "/api/book",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId,
        listing_id: listingId,
        slot_iso: slotIso,
        recipient_email: recipientEmail || null,
      }),
    },
    20_000
  );
}

const ttsBlobCache = new Map<string, Blob>();

export function cleanTtsText(text: string): string {
  return text.replace(/\[[^\]]+\]/g, "").replace(/[*#_`]/g, "").trim();
}

const MIN_FIRST_CHUNK_CHARS = 40;

/**
 * Split a reply into at most two clips: the first sentence (so speech starts quickly) and
 * everything else as one clip. Fewer seams means the voice keeps its natural intonation
 * instead of restarting on every sentence.
 */
export function splitForSpeech(text: string): string[] {
  const cleaned = cleanTtsText(text)
    .replace(/\s+/g, " ")
    .replace(/\s+([.,!?;:])/g, "$1");
  if (!cleaned) return [];
  // Split only where sentence punctuation is followed by whitespace ("1.2 km" stays whole).
  const sentences = cleaned.split(/(?<=[.!?])\s+/).map((s) => s.trim()).filter(Boolean);
  let first = "";
  let i = 0;
  while (i < sentences.length && first.length < MIN_FIRST_CHUNK_CHARS) {
    first = first ? `${first} ${sentences[i]}` : sentences[i];
    i++;
  }
  const rest = sentences.slice(i).join(" ");
  return rest ? [first, rest] : [first];
}

/** Voices offered in the picker. The first entry is the default. */
export const VOICE_OPTIONS: { id: string; label: string }[] = [
  { id: "edge:en-IN-NeerjaNeural", label: "Neerja · Indian" },
  { id: "edge:en-IN-PrabhatNeural", label: "Prabhat · Indian" },
  { id: "magpie:Magpie-Multilingual.EN-US.Aria", label: "Aria" },
  { id: "magpie:Magpie-Multilingual.EN-US.Aria.Calm", label: "Aria · calm" },
  { id: "magpie:Magpie-Multilingual.EN-US.Sofia", label: "Sofia" },
  { id: "magpie:Magpie-Multilingual.EN-US.Mia", label: "Mia" },
  { id: "magpie:Magpie-Multilingual.EN-US.Jason", label: "Jason" },
  { id: "magpie:Magpie-Multilingual.EN-US.Leo", label: "Leo" },
  { id: "magpie:Magpie-Multilingual.HI-IN.Aria", label: "Aria · Indian accent" },
];

const DEFAULT_VOICE = VOICE_OPTIONS[0].id;

const VOICE_STORAGE_KEY = "property-scout.voice";
const SPEECH_ENABLED_KEY = "property-scout.speech-enabled";

/** Whether replies are spoken aloud (shared by the app shell and the voice UI). */
export function isSpeechEnabled(): boolean {
  try {
    return localStorage.getItem(SPEECH_ENABLED_KEY) !== "false";
  } catch {
    return true;
  }
}

export function setSpeechEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(SPEECH_ENABLED_KEY, String(enabled));
  } catch {
    // storage unavailable: the setting lasts for this page only
  }
}

export function getPreferredVoice(): string {
  try {
    const v = localStorage.getItem(VOICE_STORAGE_KEY) ?? "";
    return VOICE_OPTIONS.some((o) => o.id === v) ? v : DEFAULT_VOICE;
  } catch {
    return DEFAULT_VOICE;
  }
}

export function setPreferredVoice(voice: string): void {
  try {
    localStorage.setItem(VOICE_STORAGE_KEY, voice);
  } catch {
    // storage unavailable (private mode): the choice lasts for this page only
  }
}

export async function synthesizeSpeech(text: string, voice: string = getPreferredVoice()): Promise<Blob | null> {
  const cleaned = cleanTtsText(text);
  if (!cleaned) return null;
  const cacheKey = `${voice}|${cleaned}`;
  const cached = ttsBlobCache.get(cacheKey);
  if (cached) return cached;

  const res = await fetch(`${API_BASE}/api/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: cleaned, voice: voice || null }),
  });
  if (res.status === 204 || !res.ok) return null;
  const blob = await res.blob();
  if (blob.size > 0) {
    ttsBlobCache.set(cacheKey, blob);
    return blob;
  }
  return null;
}
