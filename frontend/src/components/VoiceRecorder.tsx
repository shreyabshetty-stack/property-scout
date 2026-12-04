import { createContext, forwardRef, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  MAX_MESSAGE_CHARS,
  getPreferredVoice,
  isSpeechEnabled,
  setPreferredVoice,
  setSpeechEnabled,
  splitForSpeech,
  synthesizeSpeech,
  VOICE_OPTIONS,
} from "../api";
import {
  ActionBarPrimitive,
  AssistantRuntimeProvider,
  ComposerPrimitive,
  MessagePartPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
  useExternalStoreRuntime,
  type AppendMessage,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import {
  ArrowDown,
  ArrowUp,
  BookOpen,
  Building2,
  CalendarCheck,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Compass,
  Copy,
  ExternalLink,
  Keyboard,
  Loader2,
  Mail,
  MapPin,
  Mic,
  MicOff,
  Plus,
  ShieldCheck,
  Train,
  Volume2,
  VolumeX,
  Headphones,
  AudioLines,
} from "lucide-react";
import type {
  Booking,
  Citation,
  MCPTrace,
  SessionPhase,
  ShortlistDiff,
  ShortlistItem,
  TurnRecord,
} from "../types";

export type AIUiStage = "idle" | "transcribing" | "thinking" | "retrying";

export interface TurnArtifact {
  shortlist: ShortlistItem[];
  diff: ShortlistDiff;
  sources: Citation[];
  mcpTrace: MCPTrace[];
  booking?: Booking;
}

interface VoiceRecorderProps {
  phase: SessionPhase;
  turns: TurnRecord[];
  turnArtifacts: Record<number, TurnArtifact>;
  activeBooking?: Booking;
  emailDispatched: boolean;
  liveTranscript: string;
  aiStage: AIUiStage;
  /** Shown while aiStage is "retrying", e.g. "The language model is busy… Retrying in 12s…" */
  stageNote?: string | null;
  /** The user's just-sent message, shown before the server replies. */
  pendingUserText?: string | null;
  isSessionReady: boolean;
  onLiveTranscript: (text: string) => void;
  onAudioCaptured: (blob: Blob) => Promise<void>;
  onTextSubmit: (text: string) => Promise<void>;
  onBook: (listingId: string, slotIso: string, email?: string) => Promise<void>;
}

const WELCOME_SUGGESTIONS = [
  {
    title: "2BHK in Koramangala",
    subtitle: "Budget 40k",
    prompt: "I'm looking for a 2BHK in Koramangala, budget 40k.",
  },
  {
    title: "2BHK in Indiranagar",
    subtitle: "Budget 40k, close to a metro station",
    prompt: "I need a 2BHK in Indiranagar, budget 40k, close to a metro station.",
  },
  {
    title: "2BHK in HSR Layout",
    subtitle: "Budget 25k, pet-friendly",
    prompt: "Looking for a 2BHK in HSR Layout, budget 25k, pet-friendly.",
  },
  {
    title: "Explore neighborhood",
    subtitle: "Ask about transit, safety & area character",
    prompt: "What is Koramangala actually like to live in?",
  },
];

function getQuickChips(phase: SessionPhase): string[] {
  if (phase === "CONFIRMATION") {
    return ["Yes, generate my shortlist", "Change budget to 40k"];
  }
  if (phase === "SHORTLIST_ACTIVE" || phase === "BOOKED") {
    return [
      "Drop anything above 35k",
      "I need something pet-friendly",
      "Why did you pick this one?",
      "What's this area actually like?",
      "Book a visit tomorrow at 4 PM",
    ];
  }
  return [];
}

function formatSlot(slotIso: string | null | undefined): string {
  if (!slotIso) return "";
  const dt = new Date(slotIso);
  if (Number.isNaN(dt.getTime())) return slotIso;
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" }).format(dt);
}

function AudioEqualizer({ containerRef }: { containerRef: React.RefObject<HTMLSpanElement> }) {
  const weights = [0.45, 0.85, 1.0, 0.75, 0.5];
  return (
    <span ref={containerRef} className="inline-flex h-4 items-center gap-0.5" aria-hidden="true">
      {weights.map((w, idx) => (
        <span
          key={idx}
          data-weight={w}
          style={{ height: "5px" }}
          className="w-0.5 rounded-full bg-red-600 transition-[height] duration-75"
        />
      ))}
    </span>
  );
}

function nextDayAt(hour: number): Date {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  d.setHours(hour, 0, 0, 0);
  return d;
}

/** Date -> value for <input type="datetime-local"> in local time. */
function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "Koramangala — Wikipedia" -> "Wikipedia"; "Bangalore/East — Wikivoyage" -> "Wikivoyage". */
function sourceName(title: string): string {
  const parts = title.split(" — ");
  return parts.length > 1 ? parts[parts.length - 1] : title;
}

function InlineTurnExtras({
  artifact,
  activeBooking,
  emailDispatched,
  onBook,
}: {
  artifact: TurnArtifact;
  activeBooking?: Booking;
  emailDispatched: boolean;
  onBook: (listingId: string, slotIso: string, email?: string) => Promise<void>;
}) {
  const [expandedSnapId, setExpandedSnapId] = useState<string | null>(
    artifact.shortlist[0]?.listing_id || null
  );
  const [bookingListingId, setBookingListingId] = useState<string | null>(null);
  // Default visit: tomorrow at 4 pm local time; past times can't be picked.
  const [slotLocal, setSlotLocal] = useState(() => toLocalInput(nextDayAt(16)));
  const minSlot = toLocalInput(new Date());
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submitBooking(e: React.FormEvent, listingId: string) {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    try {
      // datetime-local is the renter's local time; send an unambiguous UTC timestamp.
      await onBook(listingId, new Date(slotLocal).toISOString(), email.trim() || undefined);
      setBookingListingId(null);
    } finally {
      setSubmitting(false);
    }
  }

  const confirmedBooking =
    artifact.booking?.confirmation_code
      ? artifact.booking
      : activeBooking?.confirmation_code &&
        artifact.shortlist.some((s) => s.listing_id === activeBooking.listing_id)
      ? activeBooking
      : null;

  return (
    <div className="mt-3 space-y-3">
      {artifact.shortlist.length > 0 && (
        <div className="space-y-3">
          {artifact.shortlist.map((item, idx) => {
            const isAdded = artifact.diff.added.includes(item.listing_id);
            const isKept = artifact.diff.kept.includes(item.listing_id);
            const isExpanded = expandedSnapId === item.listing_id;
            const osm = item.osm_snapshot;
            const cites = artifact.sources.filter((s) => item.rag_citations.includes(s.chunk_id));
            const safety = cites.filter(
              (s) => s.topic === "safety" || s.excerpt.toLowerCase().includes("safe")
            );

            return (
              <div
                key={item.listing_id}
                data-listing-id={item.listing_id}
                style={{ "--i": idx } as React.CSSProperties}
                className="animate-rise-in rounded-2xl border border-black/[0.08] bg-white p-4 text-xs shadow-2xs space-y-3 transition-shadow duration-300 hover:shadow-[0_8px_24px_-12px_rgba(1,45,29,0.25)]"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    {idx === 0 && (
                      <span className="inline-flex items-center rounded-full bg-[#c1ecd4] px-2.5 py-0.5 text-[10px] font-semibold text-[#0e5138]">
                        Primary Match
                      </span>
                    )}
                    {isAdded && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#c1ecd4] px-2.5 py-0.5 text-[10px] font-semibold text-[#0e5138]">
                        <Plus aria-hidden="true" className="h-2.5 w-2.5" /> Added
                      </span>
                    )}
                    {!isAdded && isKept && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#f0edef] px-2.5 py-0.5 text-[10px] font-medium text-[#414844]">
                        <CheckCircle2 aria-hidden="true" className="h-2.5 w-2.5" /> Kept
                      </span>
                    )}
                    <span className="inline-flex items-center rounded-full border border-black/[0.08] bg-[#f6f3f5] px-2.5 py-0.5 text-[10px] font-medium text-[#414844]">
                      Verified Available
                    </span>
                  </div>
                  <span className="font-mono text-[10px] text-[#717973] uppercase">
                    {item.listing.listing_id}
                  </span>
                </div>

                <div className="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
                      {item.listing.sub_locality && item.listing.sub_locality !== item.listing.neighborhood
                        ? `${item.listing.sub_locality}, ${item.listing.neighborhood}`
                        : item.listing.neighborhood}
                    </p>
                    <h4 className="flex items-center gap-1.5 text-[15px] font-semibold tracking-tight text-[#1b1b1d]">
                      <Building2 aria-hidden="true" className="h-4 w-4 shrink-0 text-[#012d1d]" />
                      <span className="truncate sm:whitespace-nowrap">{item.listing.society_name}</span>
                    </h4>
                    <p className="text-[12px] text-[#414844]">
                      <span className="tabular-nums font-medium">{item.listing.bedrooms_bhk} BHK</span>
                      {item.listing.sqft ? ` · ${item.listing.sqft.toLocaleString("en-IN")} sq.ft` : ""}
                      {` · ${item.listing.furnishing}`}
                    </p>
                  </div>

                  <div className="flex shrink-0 items-baseline gap-2 sm:block sm:text-right">
                    <div className="tabular-nums text-[18px] font-bold tracking-tight text-[#1b1b1d]">
                      ₹{item.listing.rent_inr.toLocaleString("en-IN")}
                      <span className="text-[11px] font-normal text-[#717973]">/mo</span>
                    </div>
                    <div className="tabular-nums text-[11px] text-[#717973]">
                      Deposit: ₹{item.listing.deposit_inr.toLocaleString("en-IN")}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {item.listing.amenities.map((am) => (
                    <span
                      key={am}
                      className="rounded-lg border border-black/[0.06] bg-[#f6f3f5] px-2.5 py-1 text-[11px] font-medium capitalize text-[#414844]"
                    >
                      {am.replace("_", " ")}
                    </span>
                  ))}
                  {item.listing.pet_friendly && (
                    <span className="rounded-lg bg-[#c1ecd4] px-2.5 py-1 text-[11px] font-medium text-[#0e5138]">
                      Pet Friendly
                    </span>
                  )}
                </div>

                <div className="rounded-xl bg-[#f6f3f5] px-3 py-2.5 text-[11px] text-[#414844] flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Train aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-[#012d1d]" />
                    <span className="tabular-nums font-medium text-[#1b1b1d]">
                      {osm.status === "ok" && osm.nearest_metro
                        ? `${osm.nearest_metro.name} (${osm.nearest_metro.distance_m}m · ~${osm.nearest_metro.walk_min} min walk)`
                        : osm.status === "ok"
                        ? "No metro within 2.5 km (OpenStreetMap)"
                        : "OpenStreetMap metro data still loading"}
                    </span>
                  </div>
                  <span className="text-[10px] font-mono text-[#717973]">
                    {osm.status !== "ok"
                      ? "OSM pending"
                      : osm.amenities_within_500m.length > 0
                        ? `${osm.amenities_within_500m.slice(0, 3).join(" · ")}`
                        : "OSM verified"}
                  </span>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-black/[0.06] pt-2.5">
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={() => setExpandedSnapId(isExpanded ? null : item.listing_id)}
                    className="press focus-ring inline-flex min-h-[44px] items-center gap-1 whitespace-nowrap rounded-lg px-2 text-[11px] font-medium text-[#414844] hover:bg-[#f6f3f5] hover:text-[#1b1b1d] sm:min-h-[32px]"
                  >
                    {isExpanded ? (
                      <ChevronUp aria-hidden="true" className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />
                    )}
                    Neighborhood Snapshot
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      setBookingListingId(bookingListingId === item.listing_id ? null : item.listing_id)
                    }
                    className="press focus-ring min-h-[44px] w-full whitespace-nowrap rounded-xl bg-[#012d1d] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1b4332] min-[420px]:w-auto sm:min-h-[34px] sm:text-[11px]"
                  >
                    Select for Site Visit
                  </button>
                </div>

                <div
                  className="collapse-grid !mt-0"
                  data-open={isExpanded}
                  aria-hidden={!isExpanded}
                  {...(isExpanded ? {} : { inert: "" })}
                >
                  <div>
                    <div className="mt-3 rounded-xl border border-black/[0.08] bg-white p-2.5 space-y-1.5 text-[11px] text-[#424245]">
                        <p className="flex items-start gap-1.5">
                          <Train aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1b4332]" />
                          <span className="tabular-nums">
                            <strong className="text-[#1d1d1f]">Transit:</strong>{" "}
                            {osm.status === "ok" && osm.nearest_metro
                              ? `${osm.nearest_metro.name} (${osm.nearest_metro.distance_m}m, ~${osm.nearest_metro.walk_min} min walk)`
                              : osm.status === "ok"
                              ? osm.commute_note || "No metro station within 2.5 km in OpenStreetMap."
                              : osm.error || "OSM transit data unavailable"}
                          </span>
                        </p>
                        <p className="flex items-start gap-1.5">
                          <ShieldCheck aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
                          <span>
                            <strong className="text-[#1d1d1f]">Safety:</strong>{" "}
                            {safety.length > 0
                              ? safety[0].excerpt
                              : `No verified safety notes in retrieved sources for ${item.listing.neighborhood}.`}
                          </span>
                        </p>
                        <p className="flex items-start gap-1.5">
                          <MapPin aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1b4332]" />
                          <span>
                            <strong className="text-[#1d1d1f]">Amenities (500m):</strong>{" "}
                            {osm.amenities_within_500m.length > 0
                              ? osm.amenities_within_500m.join(", ")
                              : "None reported in OSM"}
                          </span>
                        </p>
                    </div>
                  </div>
                </div>

                {bookingListingId === item.listing_id && (
                  <form
                    onSubmit={(e) => submitBooking(e, item.listing_id)}
                    className="animate-message-in rounded-xl border border-black/[0.08] bg-white p-2.5 space-y-2"
                  >
                    <label className="block text-[11px] font-medium text-[#424245]">
                      Visit Slot
                      <input
                        type="datetime-local"
                        value={slotLocal}
                        min={minSlot}
                        onChange={(e) => setSlotLocal(e.target.value)}
                        required
                        className="focus-ring mt-1 min-h-[40px] w-full rounded-lg border border-black/[0.14] px-2.5 py-1 text-xs text-[#1d1d1f]"
                      />
                    </label>
                    <div className="flex gap-1.5">
                      <label htmlFor={`inline-email-${item.listing_id}`} className="sr-only">
                        Email for shortlist PDF (optional)
                      </label>
                      <input
                        id={`inline-email-${item.listing_id}`}
                        type="email"
                        autoComplete="email"
                        inputMode="email"
                        maxLength={254}
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="Email for PDF (optional)"
                        className="focus-ring min-h-[40px] min-w-0 flex-1 rounded-lg border border-black/[0.14] px-2.5 py-1 text-xs text-[#1d1d1f] placeholder-[#6e6e73]"
                      />
                      <button
                        type="submit"
                        disabled={submitting}
                        className="focus-ring inline-flex min-h-[40px] items-center gap-1 rounded-lg bg-[#1b4332] px-3 py-1 text-xs font-medium text-white hover:bg-[#143326] disabled:opacity-50"
                      >
                        <Mail aria-hidden="true" className="h-3.5 w-3.5" /> Confirm
                      </button>
                    </div>
                  </form>
                )}
              </div>
            );
          })}
        </div>
      )}

      {confirmedBooking?.confirmation_code && (
        <div className="animate-message-in rounded-2xl border border-[#bfd6c9] bg-[#eef5f1] p-3.5 text-xs text-[#1b4332] space-y-1">
          <div className="flex items-center gap-1.5 font-semibold">
            <CalendarCheck aria-hidden="true" className="h-4 w-4" />
            <span>Visit Confirmed</span>
            <span className="font-mono">&middot; {confirmedBooking.confirmation_code}</span>
          </div>
          <p className="text-[#2d5a45]">
            <strong>
              {artifact.shortlist.find((s) => s.listing_id === confirmedBooking.listing_id)?.listing.society_name ??
                "Your visit"}
            </strong>{" "}
            · {formatSlot(confirmedBooking.slot_iso)}
          </p>
          {emailDispatched && <p className="text-[#2d5a45]">We'll email your shortlist as a PDF.</p>}
        </div>
      )}

      {artifact.sources.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {artifact.sources.map((s) => (
            <a
              key={s.chunk_id}
              href={s.source_url}
              target="_blank"
              rel="noreferrer"
              title={`[${s.chunk_id}] ${s.excerpt}`}
              aria-label={`Source: ${sourceName(s.source_title)}, ${s.section_heading} (opens in a new tab)`}
              className="press focus-ring inline-flex min-h-[32px] max-w-full items-center gap-1 rounded-full border border-black/[0.08] bg-[#f6f3f5] px-2.5 py-0.5 text-[11px] font-medium text-[#1b1b1d] hover:border-black/20"
            >
              <BookOpen aria-hidden="true" className="h-3 w-3 shrink-0 text-[#012d1d]" />
              <span className="truncate">
                {sourceName(s.source_title)} · {s.section_heading}
              </span>
              <ExternalLink aria-hidden="true" className="h-2.5 w-2.5 text-[#717973]" />
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

type OrbState = "idle" | "listening" | "thinking" | "speaking";

/**
 * The voice control. Its motion is its state: breathing when idle, rings that follow the live
 * mic level while listening, an orbiting arc while thinking, and rings that follow the reply's
 * own audio while speaking. The level arrives as a CSS variable (--level) set per frame on the
 * wrapper, so React never re-renders for it.
 */
const VoiceOrb = forwardRef<
  HTMLDivElement,
  { state: OrbState; size?: "md" | "lg"; disabled?: boolean; label: string; onPress: () => void; className?: string }
>(function VoiceOrb({ state, size = "md", disabled, label, onPress, className = "" }, ref) {
  const iconClass = size === "lg" ? "h-10 w-10" : "h-6 w-6";
  const Icon = state === "listening" ? MicOff : state === "speaking" ? Volume2 : Mic;
  return (
    <div ref={ref} data-state={state} className={`voice-orb voice-orb--${size} ${className}`}>
      <span aria-hidden="true" className="orb-ripple" />
      <span aria-hidden="true" className="orb-ripple" style={{ animationDelay: "0.9s" }} />
      <span aria-hidden="true" className="orb-ring orb-ring--2" />
      <span aria-hidden="true" className="orb-ring orb-ring--1" />
      <span aria-hidden="true" className="orb-arc" />
      <button
        type="button"
        onClick={onPress}
        disabled={disabled}
        aria-pressed={state === "listening"}
        aria-label={label}
        className="orb-core focus-ring"
      >
        {/* keyed so the icon swap cross-fades instead of popping */}
        <span key={state} className="orb-icon">
          <Icon aria-hidden="true" className={iconClass} />
        </span>
      </button>
    </div>
  );
});

/** Data the message components read; passed by context so the components keep a stable identity. */
interface ThreadContextValue {
  turns: TurnRecord[];
  turnArtifacts: Record<number, TurnArtifact>;
  activeBooking?: Booking;
  emailDispatched: boolean;
  onBook: (listingId: string, slotIso: string, email?: string) => Promise<void>;
  speaking: boolean;
  speakText: (text: string) => Promise<boolean>;
  stopSpeaking: () => void;
}

const ThreadContext = createContext<ThreadContextValue | null>(null);

function useThreadContext(): ThreadContextValue {
  const ctx = useContext(ThreadContext);
  if (!ctx) throw new Error("ThreadContext is missing");
  return ctx;
}

// Defined at module level: inline components get a new identity on every render, which made
// React remount (and re-animate) every message whenever the live transcript updated.
function UserMessage() {
  return (
    <MessagePrimitive.Root className="animate-user-in mb-5 flex justify-end">
      <div className="max-w-[82%] rounded-3xl bg-[#1b4332] px-4 py-2.5 text-sm text-white break-words shadow-2xs">
        <MessagePrimitive.Parts components={{ Text: MessagePartPrimitive.Text }} />
      </div>
    </MessagePrimitive.Root>
  );
}

function AssistantMessage() {
  const { turns, turnArtifacts, activeBooking, emailDispatched, onBook, speaking, speakText, stopSpeaking } =
    useThreadContext();
  const msgId = useAuiState((s) => s.message.id);
  const turnIdx = Number(msgId.replace("turn-", ""));
  const artifact = Number.isFinite(turnIdx) ? turnArtifacts[turnIdx] : undefined;
  // The runtime adds an empty placeholder while a reply is pending; the
  // "Scouting…" indicator already covers that state.
  if (!msgId.startsWith("turn-")) return null;
      return (
        <MessagePrimitive.Root className="animate-assistant-in group mb-6 flex gap-3.5">
          <div
            aria-hidden="true"
            className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-black/[0.08] bg-[#f5f5f7] text-[#1b4332]"
          >
            <Compass className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="whitespace-pre-wrap text-sm leading-relaxed text-[#1d1d1f] break-words">
              <MessagePrimitive.Parts components={{ Text: MessagePartPrimitive.Text }} />
            </div>

            {artifact && (
              <InlineTurnExtras
                artifact={artifact}
                activeBooking={activeBooking}
                emailDispatched={emailDispatched}
                onBook={onBook}
              />
            )}

            <ActionBarPrimitive.Root
              hideWhenRunning
              className="flex items-center gap-1 pt-1 text-[#6e6e73]"
            >
              <ActionBarPrimitive.Copy asChild>
                <button
                  type="button"
                  aria-label="Copy message"
                  className="focus-ring inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded-lg hover:bg-[#f5f5f7] hover:text-[#1d1d1f]"
                >
                  <MessagePrimitive.If copied>
                    <Check aria-hidden="true" className="h-3.5 w-3.5 text-[#1b4332]" />
                  </MessagePrimitive.If>
                  <MessagePrimitive.If copied={false}>
                    <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                  </MessagePrimitive.If>
                </button>
              </ActionBarPrimitive.Copy>
              <button
                type="button"
                onClick={() => {
                  const turnText = turns[turnIdx]?.text;
                  if (speaking) stopSpeaking();
                  else if (turnText) void speakText(turnText);
                }}
                aria-label={speaking ? "Stop reading aloud" : "Read reply aloud"}
                className="focus-ring inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded-lg hover:bg-[#f5f5f7] hover:text-[#1b4332]"
              >
                <Volume2 aria-hidden="true" className="h-3.5 w-3.5" />
              </button>
            </ActionBarPrimitive.Root>
          </div>
        </MessagePrimitive.Root>
      );
}

const MESSAGE_COMPONENTS = { UserMessage, AssistantMessage };

export function VoiceRecorder({
  phase,
  turns,
  turnArtifacts,
  activeBooking,
  emailDispatched,
  liveTranscript,
  aiStage,
  stageNote,
  pendingUserText,
  isSessionReady,
  onLiveTranscript,
  onAudioCaptured,
  onTextSubmit,
  onBook,
}: VoiceRecorderProps) {
  const [recording, setRecording] = useState(false);
  const [heardSpeechUi, setHeardSpeechUi] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [autoTts, setAutoTts] = useState(() => isSpeechEnabled());
  const [micNotice, setMicNotice] = useState<string | null>(null);
  // Voice-first: after a spoken reply, listen again automatically (until the user types or goes quiet).
  const [handsFree, setHandsFree] = useState(true);
  const [showKeyboard, setShowKeyboard] = useState(false);
  const [voice, setVoice] = useState<string>(() => getPreferredVoice());
  const [greeting, setGreeting] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const browserTranscriptRef = useRef<string>("");
  const recognitionRef = useRef<{ stop: () => void } | null>(null);
  const lastSpokenIdxRef = useRef<number>(-1);
  const utterRef = useRef<SpeechSynthesisUtterance | null>(null);
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);
  // Bumped by stopSpeaking so an in-progress chunk queue knows it was cancelled.
  const speechGenRef = useRef(0);
  const ttsUrlRef = useRef<string | null>(null);
  const ttsTimerRef = useRef<number | null>(null);
  const rafRef = useRef<number | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const eqContainerRef = useRef<HTMLSpanElement | null>(null);
  // Voice orb wrappers; the live audio level is written to them as the --level CSS variable.
  const micBtnRef = useRef<HTMLDivElement | null>(null);
  const emptyMicBtnRef = useRef<HTMLDivElement | null>(null);
  const handsFreeRef = useRef(true);
  // True once the user has used the mic and has not switched to typing since.
  const voiceModeRef = useRef(false);
  // Set before stopping a recording that must not be sent: nobody spoke, or the renter cancelled.
  const discardRecordingRef = useRef<false | "silence" | "cancel">(false);
  const startListeningRef = useRef<(opts?: { auto?: boolean }) => Promise<void>>(async () => {});
  handsFreeRef.current = handsFree;

  const isBusy = aiStage !== "idle" || !isSessionReady;

  // Smoothed audio level -> --level on both orbs (no React re-render per frame).
  const orbLevelRef = useRef(0);
  const setOrbLevel = useCallback((target: number) => {
    const prev = orbLevelRef.current;
    const next = target === 0 ? 0 : prev + (target - prev) * (target > prev ? 0.5 : 0.18);
    orbLevelRef.current = next;
    const value = next.toFixed(3);
    micBtnRef.current?.style.setProperty("--level", value);
    emptyMicBtnRef.current?.style.setProperty("--level", value);
  }, []);

  // Playback meter: the orb pulses with the reply's own voice. The AudioContext is created and
  // resumed on a user gesture; audio is routed through it only when it is already running, so
  // an unlocked-audio problem can never silence speech.
  const outCtxRef = useRef<AudioContext | null>(null);
  const outRafRef = useRef<number | null>(null);
  useEffect(() => {
    const unlock = () => {
      try {
        if (!outCtxRef.current) outCtxRef.current = new AudioContext();
        if (outCtxRef.current.state === "suspended") void outCtxRef.current.resume();
      } catch {
        // Web Audio unavailable: the orb falls back to its CSS-only speaking ripple
      }
    };
    window.addEventListener("pointerdown", unlock, { passive: true });
    window.addEventListener("keydown", unlock);
    return () => {
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
      if (outRafRef.current !== null) cancelAnimationFrame(outRafRef.current);
      void outCtxRef.current?.close().catch(() => {});
    };
  }, []);

  const meterPlayback = useCallback(
    (audio: HTMLAudioElement) => {
      const ctx = outCtxRef.current;
      if (!ctx || ctx.state !== "running" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      try {
        const source = ctx.createMediaElementSource(audio);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        source.connect(analyser);
        analyser.connect(ctx.destination);
        const buf = new Uint8Array(analyser.fftSize);
        const loop = () => {
          if (audio.paused || audio.ended) {
            setOrbLevel(0);
            outRafRef.current = null;
            return;
          }
          analyser.getByteTimeDomainData(buf);
          let sum = 0;
          for (let i = 0; i < buf.length; i++) {
            const v = (buf[i] - 128) / 128;
            sum += v * v;
          }
          setOrbLevel(Math.min(1, Math.sqrt(sum / buf.length) * 4));
          outRafRef.current = requestAnimationFrame(loop);
        };
        audio.addEventListener("playing", () => {
          if (outRafRef.current !== null) cancelAnimationFrame(outRafRef.current);
          outRafRef.current = requestAnimationFrame(loop);
        });
      } catch {
        // metering is decoration; playback continues without it
      }
    },
    [setOrbLevel]
  );

  const cleanupAudioMeter = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    setOrbLevel(0);
  }, []);

  const stopSpeaking = useCallback(() => {
    speechGenRef.current += 1;
    if (ttsTimerRef.current !== null) {
      window.clearTimeout(ttsTimerRef.current);
      ttsTimerRef.current = null;
    }
    if (ttsAudioRef.current) {
      ttsAudioRef.current.pause();
      ttsAudioRef.current.src = "";
      ttsAudioRef.current = null;
    }
    if (ttsUrlRef.current) {
      URL.revokeObjectURL(ttsUrlRef.current);
      ttsUrlRef.current = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    utterRef.current = null;
    setSpeaking(false);
  }, []);

  const startListening = useCallback(async (opts?: { auto?: boolean }) => {
    if (recorderRef.current && recorderRef.current.state === "recording") return;
    if (!opts?.auto) voiceModeRef.current = true;
    discardRecordingRef.current = false;
    setMicNotice(null);
    setHeardSpeechUi(false);
    stopSpeaking();
    // Unlock Chrome/Edge Web Speech synthesis within the user gesture
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      try {
        window.speechSynthesis.resume();
        const prime = new SpeechSynthesisUtterance("");
        prime.volume = 0;
        window.speechSynthesis.speak(prime);
      } catch {
        // ignore if unsupported
      }
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/mp4";
      const recorder = new MediaRecorder(stream, { mimeType });
      chunksRef.current = [];
      browserTranscriptRef.current = "";

      let heardSpeech = false;
      let silenceStart = 0;
      let speechSilenceTimer: number | null = null;
      const startedAt = performance.now();
      const SPEECH_RMS_THRESHOLD = 0.015;
      const SILENCE_TIMEOUT_MS = 1200;
      // Stop (without sending) if nobody speaks: shorter for hands-free re-listening.
      const NO_SPEECH_TIMEOUT_MS = opts?.auto ? 8000 : 15000;

      const triggerAutoSend = () => {
        if (speechSilenceTimer !== null) {
          window.clearTimeout(speechSilenceTimer);
          speechSilenceTimer = null;
        }
        if (recorder.state === "recording") {
          recorder.stop();
        }
        recognitionRef.current?.stop();
        setRecording(false);
        setHeardSpeechUi(false);
        cleanupAudioMeter();
      };

      const SpeechRec =
        (window as unknown as Record<string, unknown>).SpeechRecognition ||
        (window as unknown as Record<string, unknown>).webkitSpeechRecognition;
      if (typeof SpeechRec === "function") {
        try {
          const rec = new (SpeechRec as new () => {
            lang: string;
            interimResults: boolean;
            continuous: boolean;
            onresult: (e: {
              results: ArrayLike<{ isFinal?: boolean } & ArrayLike<{ transcript: string }>>;
            }) => void;
            start: () => void;
            stop: () => void;
          })();
          rec.lang = "en-IN";
          rec.interimResults = true;
          rec.continuous = true;
          rec.onresult = (e) => {
            const parts: string[] = [];
            let hasFinal = false;
            for (let i = 0; i < e.results.length; i++) {
              parts.push(e.results[i][0].transcript);
              if (e.results[i].isFinal) hasFinal = true;
            }
            const interim = parts.join(" ").trim();
            browserTranscriptRef.current = interim;
            if (interim) {
              heardSpeech = true;
              onLiveTranscript(interim);
              if (speechSilenceTimer !== null) window.clearTimeout(speechSilenceTimer);
              speechSilenceTimer = window.setTimeout(triggerAutoSend, hasFinal ? 900 : 1500);
            }
          };
          rec.start();
          recognitionRef.current = rec;
        } catch {
          recognitionRef.current = null;
        }
      }

      const ctx = new AudioContext();
      audioCtxRef.current = ctx;
      if (ctx.state === "suspended") {
        await ctx.resume();
      }
      const source = ctx.createMediaStreamSource(stream);
      const highpass = ctx.createBiquadFilter();
      highpass.type = "highpass";
      highpass.frequency.setValueAtTime(120, ctx.currentTime);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(highpass);
      highpass.connect(analyser);
      const buf = new Uint8Array(analyser.frequencyBinCount);

      const tick = () => {
        if (recorder.state !== "recording") return;
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / buf.length);
        const level = Math.min(1, rms * 8);
        if (eqContainerRef.current) {
          const bars = eqContainerRef.current.children;
          for (let i = 0; i < bars.length; i++) {
            const bar = bars[i] as HTMLElement;
            const w = Number(bar.dataset.weight || "0.7");
            bar.style.height = `${Math.max(4, Math.round(4 + level * 12 * w))}px`;
          }
        }
        setOrbLevel(level);

        const now = performance.now();
        if (!heardSpeech && now - startedAt > NO_SPEECH_TIMEOUT_MS) {
          discardRecordingRef.current = "silence";
          triggerAutoSend();
          return;
        }
        if (now - startedAt > 200) {
          if (rms > SPEECH_RMS_THRESHOLD) {
            if (!heardSpeech) {
              heardSpeech = true;
              setHeardSpeechUi(true);
            }
            silenceStart = 0;
          } else if (heardSpeech) {
            if (silenceStart === 0) silenceStart = now;
            else if (now - silenceStart >= SILENCE_TIMEOUT_MS) {
              triggerAutoSend();
              return;
            }
          }
        }
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = async () => {
        if (speechSilenceTimer !== null) {
          window.clearTimeout(speechSilenceTimer);
          speechSilenceTimer = null;
        }
        cleanupAudioMeter();
        stream.getTracks().forEach((t) => t.stop());
        if (discardRecordingRef.current) {
          const reason = discardRecordingRef.current;
          discardRecordingRef.current = false;
          setMicNotice(
            reason === "cancel"
              ? "Cancelled. Tap the mic when you're ready."
              : opts?.auto
              ? "Paused listening. Tap the mic when you're ready."
              : "I didn't hear anything. Tap the mic and try again."
          );
          return;
        }
        const blob = new Blob(chunksRef.current, { type: mimeType });
        if (blob.size > 0) {
          try {
            await onAudioCaptured(blob);
            if (!browserTranscriptRef.current && !liveTranscript) {
              setMicNotice("No speech detected. Try speaking closer to your microphone.");
            }
          } catch (err) {
            if (browserTranscriptRef.current) {
              await onTextSubmit(browserTranscriptRef.current);
            } else {
              setMicNotice(err instanceof Error ? err.message : "Transcription failed");
            }
          }
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (err) {
      const name = err instanceof DOMException ? err.name : "";
      setMicNotice(
        name === "NotAllowedError" || name === "SecurityError"
          ? "Microphone access is blocked. Allow it in your browser's site settings, or type instead."
          : name === "NotFoundError" || name === "OverconstrainedError"
          ? "No microphone found. Connect one, or type instead."
          : name === "NotReadableError"
          ? "Your microphone is in use by another app. Close it, or type instead."
          : "The microphone isn't available here (it needs HTTPS or localhost). You can type instead."
      );
      voiceModeRef.current = false;
      setShowKeyboard(true);
    }
  }, [cleanupAudioMeter, liveTranscript, onAudioCaptured, onLiveTranscript, onTextSubmit, stopSpeaking]);

  const stopListening = useCallback(() => {
    if (recorderRef.current && recorderRef.current.state === "recording") {
      recorderRef.current.stop();
    }
    recognitionRef.current?.stop();
    cleanupAudioMeter();
    setRecording(false);
    setHeardSpeechUi(false);
  }, [cleanupAudioMeter]);

  /** Speak a reply. Resolves true if it played to the end, false if stopped or interrupted. */
  const speakText = useCallback(async (text: string): Promise<boolean> => {
    const chunks = splitForSpeech(text);
    if (chunks.length === 0) return true;
    stopSpeaking();
    const gen = speechGenRef.current;
    const cancelled = () => speechGenRef.current !== gen;

    // Pipeline: fetch chunk i+1 while chunk i plays, so speech starts after the first
    // sentence is synthesized instead of the whole reply.
    const pending: Promise<Blob | null>[] = [];
    const fetchChunk = (i: number) => {
      if (i < chunks.length && !pending[i]) pending[i] = synthesizeSpeech(chunks[i]).catch(() => null);
      return pending[i];
    };

    let spoken = 0;
    fetchChunk(0);
    for (; spoken < chunks.length; spoken++) {
      fetchChunk(spoken + 1);
      const blob = await fetchChunk(spoken);
      if (cancelled()) return false;
      if (!blob) break; // neural TTS unavailable: Web Speech reads the rest
      const url = URL.createObjectURL(blob);
      ttsUrlRef.current = url;
      const audio = new Audio(url);
      ttsAudioRef.current = audio;
      meterPlayback(audio);
      const finished = new Promise<boolean>((resolve) => {
        audio.onended = () => resolve(true);
        audio.onerror = () => resolve(false);
        audio.onpause = () => resolve(!cancelled() && audio.ended);
      });
      try {
        await audio.play();
        setSpeaking(true);
      } catch {
        URL.revokeObjectURL(url);
        break;
      }
      const ok = await finished;
      URL.revokeObjectURL(url);
      if (ttsUrlRef.current === url) ttsUrlRef.current = null;
      if (ttsAudioRef.current === audio) ttsAudioRef.current = null;
      if (cancelled()) return false;
      if (!ok) {
        spoken++;
        break;
      }
    }
    if (spoken >= chunks.length) {
      setSpeaking(false);
      return true;
    }

    const remaining = chunks.slice(spoken).join(" ");
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setSpeaking(false);
      return true;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(remaining);
    const voices = window.speechSynthesis.getVoices();
    const preferred =
      voices.find((v) => v.lang.startsWith("en-IN")) ||
      voices.find((v) => v.lang.startsWith("en-GB") || v.lang.startsWith("en-US"));
    if (preferred) {
      utter.voice = preferred;
      utter.lang = preferred.lang;
    } else {
      utter.lang = "en-US";
    }
    utter.rate = 1.02;
    utter.volume = 1;
    return new Promise<boolean>((resolve) => {
      utter.onstart = () => setSpeaking(true);
      utter.onend = () => {
        utterRef.current = null;
        setSpeaking(false);
        resolve(!cancelled());
      };
      utter.onerror = () => {
        utterRef.current = null;
        setSpeaking(false);
        resolve(false);
      };
      utterRef.current = utter;
      ttsTimerRef.current = window.setTimeout(() => {
        try {
          window.speechSynthesis.resume();
          window.speechSynthesis.speak(utter);
        } catch {
          setSpeaking(false);
          resolve(false);
        }
      }, 60);
    });
  }, [stopSpeaking, meterPlayback]);

  startListeningRef.current = startListening;

  // Escape: stop talking over the renter, or cancel listening without sending.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || document.querySelector("dialog[open]")) return;
      if (recorderRef.current?.state === "recording") {
        discardRecordingRef.current = "cancel";
        recorderRef.current.stop();
        recognitionRef.current?.stop();
        setRecording(false);
        setHeardSpeechUi(false);
      } else if (speaking) {
        stopSpeaking();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [speaking, stopSpeaking]);

  /** Hands-free turn-taking: after the assistant has spoken, listen for the user's answer. */
  const continueConversation = useCallback(() => {
    if (handsFreeRef.current && voiceModeRef.current) {
      void startListeningRef.current({ auto: true });
    }
  }, []);

  /** First tap on the big mic: greet by voice, then listen. */
  const startVoiceConversation = useCallback(async () => {
    voiceModeRef.current = true;
    setMicNotice(null);
    const hello = "Hi, I'm Property Scout. What kind of home are you looking for?";
    setGreeting(hello);
    const finished = await speakText(hello);
    if (finished) void startListeningRef.current({ auto: true });
  }, [speakText]);

  useEffect(() => {
    if (!autoTts || turns.length === 0) return;
    const lastIdx = turns.length - 1;
    const last = turns[lastIdx];
    if (last.role === "assistant" && lastIdx !== lastSpokenIdxRef.current) {
      lastSpokenIdxRef.current = lastIdx;
      void speakText(last.text).then((finished) => {
        if (finished) continueConversation();
      });
    }
  }, [turns, autoTts, speakText, continueConversation]);

  // With speech muted, keep the hands-free loop going as soon as a reply arrives.
  useEffect(() => {
    if (autoTts || turns.length === 0) return;
    const lastIdx = turns.length - 1;
    if (turns[lastIdx].role === "assistant" && lastIdx !== lastSpokenIdxRef.current) {
      lastSpokenIdxRef.current = lastIdx;
      continueConversation();
    }
  }, [turns, autoTts, continueConversation]);

  useEffect(() => {
    return () => {
      stopSpeaking();
      stopListening();
    };
  }, [stopListening, stopSpeaking]);

  const threadMessages = useMemo<ThreadMessageLike[]>(() => {
    const messages: ThreadMessageLike[] = turns.map((t, idx) => ({
      id: `turn-${idx}`,
      role: t.role,
      content: [{ type: "text", text: t.text }],
    }));
    if (pendingUserText) {
      messages.push({ id: "pending-user", role: "user", content: [{ type: "text", text: pendingUserText }] });
    }
    return messages;
  }, [turns, pendingUserText]);

  const onNew = useCallback(
    async (message: AppendMessage) => {
      stopSpeaking();
      const textPart = message.content.find((p) => p.type === "text");
      const text = textPart && "text" in textPart ? textPart.text.trim() : "";
      if (!text || isBusy) return;
      voiceModeRef.current = false; // typing: don't open the mic after the reply
      await onTextSubmit(text);
    },
    [isBusy, onTextSubmit, stopSpeaking]
  );

  const runtime = useExternalStoreRuntime({
    isRunning: isBusy,
    messages: threadMessages,
    convertMessage: (m) => m,
    onNew,
  });

  const threadContext = useMemo<ThreadContextValue>(
    () => ({ turns, turnArtifacts, activeBooking, emailDispatched, onBook, speaking, speakText, stopSpeaking }),
    [turns, turnArtifacts, activeBooking, emailDispatched, onBook, speaking, speakText, stopSpeaking]
  );

  const quickChips = getQuickChips(phase);

  const voiceStatus = recording
    ? heardSpeechUi
      ? "Listening… pause when you're done"
      : "Listening… go ahead"
    : aiStage === "transcribing"
    ? "Got it, transcribing…"
    : aiStage === "thinking"
    ? "Thinking…"
    : aiStage === "retrying"
    ? stageNote || "Model busy, retrying…"
    : speaking
    ? "Speaking… tap the mic to interrupt"
    : !isSessionReady
    ? "Connecting…"
    : "Tap the mic and talk";

  const orbState: OrbState = recording ? "listening" : aiStage !== "idle" ? "thinking" : speaking ? "speaking" : "idle";
  const orbLabel = recording ? "Stop listening" : speaking ? "Interrupt and talk" : "Talk";
  // Status text cross-fades when the state category changes, not on every transcript word.
  const statusKey = recording ? (liveTranscript ? "words" : "listening") : `${aiStage}-${speaking}`;

  // Show only the latest words so the single status line never needs to wrap.
  const transcriptTail = liveTranscript.length > 48 ? `…${liveTranscript.slice(-48).replace(/^\S*\s/, "")}` : liveTranscript;

  const onMicPress = () => {
    if (recording) {
      stopListening();
      return;
    }
    if (turns.length === 0 && !greeting) {
      void startVoiceConversation();
      return;
    }
    void startListening();
  };

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ThreadPrimitive.Root className="flex h-full min-h-0 flex-col bg-white">
        <ThreadPrimitive.Viewport
          tabIndex={0}
          aria-label="Conversation thread"
          className="focus-ring flex-1 overflow-y-auto px-4 pt-6 pb-4"
        >
          <div className="mx-auto flex w-full max-w-3xl flex-col">
            <ThreadPrimitive.Empty>
              <div className="my-auto flex flex-col items-center justify-center py-10 text-center">
                <VoiceOrb
                  ref={emptyMicBtnRef}
                  size="lg"
                  state={orbState}
                  disabled={isBusy}
                  label={orbLabel}
                  onPress={onMicPress}
                  className="mb-8"
                />

                <h2 className="text-balance text-2xl font-semibold tracking-[-0.025em] text-[#1b1b1d]">
                  Find your Bengaluru home by voice
                </h2>
                <p aria-live="polite" className="mt-2 flex min-h-[3rem] max-w-md items-start justify-center text-sm leading-relaxed text-[#424245]">
                  {recording && liveTranscript ? (
                    <span key="words" className="animate-status-in italic text-[#1b4332]">“{transcriptTail}”</span>
                  ) : greeting && speaking ? (
                    <span key="greeting" className="animate-status-in">{greeting}</span>
                  ) : (
                    <span key={statusKey} className="animate-status-in">{voiceStatus}</span>
                  )}
                </p>
                {micNotice && !recording && (
                  <p role="alert" className="mt-2 text-xs text-amber-800">
                    {micNotice}
                  </p>
                )}

                <p className="mt-8 text-xs font-medium uppercase tracking-wide text-[#6e6e73]">Or try saying</p>
                <div className="mt-2 flex max-w-xl flex-wrap justify-center gap-2">
                  {WELCOME_SUGGESTIONS.map((s, i) => (
                    <button
                      key={s.title}
                      type="button"
                      disabled={isBusy}
                      onClick={() => onTextSubmit(s.prompt)}
                      style={{ "--i": i } as React.CSSProperties}
                      className="press animate-chip-in focus-ring min-h-[36px] rounded-full border border-black/[0.08] bg-[#f5f5f7] px-3.5 py-1.5 text-xs text-[#1d1d1f] hover:border-[#bfd6c9] hover:bg-[#eef5f1] disabled:opacity-50"
                    >
                      “{s.prompt}”
                    </button>
                  ))}
                </div>
              </div>
            </ThreadPrimitive.Empty>

            <ThreadContext.Provider value={threadContext}>
              <ThreadPrimitive.Messages components={MESSAGE_COMPONENTS} />
            </ThreadContext.Provider>

            {/* Explicit AI States: Transcribing vs Thinking */}
            {(aiStage === "transcribing" || aiStage === "thinking" || aiStage === "retrying") && (
              <div aria-live="polite" className="animate-assistant-in mb-6 flex items-center gap-3.5">
                <div
                  aria-hidden="true"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-black/[0.08] bg-[#f5f5f7] text-[#1b4332]"
                >
                  {aiStage === "transcribing" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Compass className="h-4 w-4" />
                  )}
                </div>
                <div className="flex items-center gap-2 rounded-2xl border border-black/[0.08] bg-[#f5f5f7] px-3.5 py-2 text-xs text-[#424245]">
                  <span>
                    {aiStage === "transcribing"
                      ? "Transcribing your voice"
                      : aiStage === "retrying"
                      ? stageNote || "The language model is busy. Retrying…"
                      : "Scouting listings & neighborhood data"}
                  </span>
                  <span className="inline-flex gap-1" aria-hidden="true">
                    <span className="h-1.5 w-1.5 rounded-full bg-[#1b4332] animate-dot-1" />
                    <span className="h-1.5 w-1.5 rounded-full bg-[#1b4332] animate-dot-2" />
                    <span className="h-1.5 w-1.5 rounded-full bg-[#1b4332] animate-dot-3" />
                  </span>
                </div>
              </div>
            )}
          </div>
        </ThreadPrimitive.Viewport>

        {/* Sticky Bottom Apple-Style Composer + Live AI State Pills */}
        <div className="mx-auto w-full max-w-3xl px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2">
          <ThreadPrimitive.ScrollToBottom asChild>
            <button
              type="button"
              aria-label="Scroll to bottom"
              className="focus-ring mx-auto mb-2 flex h-8 w-8 items-center justify-center rounded-full border border-black/[0.08] bg-white text-[#424245] shadow-sm hover:bg-[#f5f5f7]"
            >
              <ArrowDown aria-hidden="true" className="h-4 w-4" />
            </button>
          </ThreadPrimitive.ScrollToBottom>

          {micNotice && !recording && turns.length > 0 && (
            <p role="alert" className="mb-2 text-center text-xs text-amber-800">
              {micNotice}
            </p>
          )}

          {quickChips.length > 0 && (
            // keyed by phase: a new set of suggestions cascades in when the conversation moves on
            <div
              key={phase}
              className="no-scrollbar -mx-4 mb-3 flex snap-x snap-mandatory scroll-px-4 gap-1.5 overflow-x-auto px-4 sm:mx-0 sm:flex-wrap sm:justify-center sm:overflow-visible sm:px-0"
            >
              <span className="sr-only">Try saying:</span>
              {quickChips.map((chip, i) => (
                <button
                  key={chip}
                  type="button"
                  disabled={isBusy}
                  onClick={() => onTextSubmit(chip)}
                  style={{ "--i": i } as React.CSSProperties}
                  className="press animate-chip-in focus-ring min-h-[34px] shrink-0 snap-start whitespace-nowrap rounded-full border border-black/[0.08] bg-[#f5f5f7] px-3 py-1 text-xs font-medium text-[#1d1d1f] hover:border-[#bfd6c9] hover:bg-[#eef5f1] hover:text-[#1b4332] disabled:opacity-40"
                >
                  “{chip}”
                </button>
              ))}
            </div>
          )}

          {/* Voice dock: the mic is the primary control; typing is optional */}
          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-pressed={handsFree}
                onClick={() => setHandsFree((v) => !v)}
                title="Hands-free: listen again after each reply"
                className={`press focus-ring inline-flex min-h-[40px] items-center gap-1.5 whitespace-nowrap rounded-full px-3 text-xs font-medium ${
                  handsFree ? "bg-[#eef5f1] text-[#1b4332]" : "text-[#6e6e73] hover:bg-[#f5f5f7]"
                }`}
              >
                <Headphones aria-hidden="true" className="h-4 w-4" />
                <span className="hidden lg:inline">Hands-free</span>
              </button>
              <button
                type="button"
                aria-pressed={autoTts}
                aria-label={autoTts ? "Mute spoken replies" : "Speak replies aloud"}
                onClick={() => {
                  if (autoTts) stopSpeaking();
                  setAutoTts((v) => {
                    setSpeechEnabled(!v);
                    return !v;
                  });
                }}
                className={`press focus-ring inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-full ${
                  autoTts ? "text-[#1b4332] hover:bg-[#eef5f1]" : "text-[#6e6e73] hover:bg-[#f5f5f7]"
                }`}
              >
                {autoTts ? <Volume2 aria-hidden="true" className="h-4 w-4" /> : <VolumeX aria-hidden="true" className="h-4 w-4" />}
              </button>
            </div>

            <div className="flex flex-col items-center gap-1">
              {threadMessages.length > 0 && (
                <VoiceOrb ref={micBtnRef} state={orbState} disabled={isBusy} label={orbLabel} onPress={onMicPress} />
              )}
              {threadMessages.length > 0 && (
                <span
                  aria-live="polite"
                  className="flex h-[18px] max-w-[60vw] items-center gap-1.5 overflow-hidden whitespace-nowrap text-xs text-[#424245] sm:max-w-[22rem]"
                >
                  {recording && <AudioEqualizer containerRef={eqContainerRef} />}
                  {/* Live words replace the status in place (single line, latest words) so nothing shifts. */}
                  {recording && liveTranscript ? (
                    <span key={statusKey} className="animate-status-in truncate italic text-[#1b4332]">“{transcriptTail}”</span>
                  ) : (
                    <span key={statusKey} className="animate-status-in truncate">{voiceStatus}</span>
                  )}
                </span>
              )}
            </div>

            <div className="flex items-center justify-end gap-1">
              <label htmlFor="voice-picker" className="sr-only">
                Voice
              </label>
              {/* Phones: a 44px voice icon whose transparent native <select> opens the OS picker.
                  Wider screens: the full labelled dropdown. */}
              <span className="relative inline-flex">
                <span
                  aria-hidden="true"
                  className="pointer-events-none inline-flex h-11 w-11 items-center justify-center rounded-full text-[#414844] sm:hidden"
                >
                  <AudioLines className="h-4 w-4" />
                </span>
              <select
                id="voice-picker"
                title="Voice"
                value={voice}
                onChange={(e) => {
                  const next = e.target.value;
                  setVoice(next);
                  setPreferredVoice(next);
                  void speakText("Hi, this is how I'll sound when I read your shortlist.");
                }}
                className="press focus-ring absolute inset-0 h-full w-full cursor-pointer rounded-full opacity-0 sm:static sm:min-h-[40px] sm:w-auto sm:max-w-[13rem] sm:border sm:border-black/[0.1] sm:bg-white sm:px-2.5 sm:text-xs sm:text-[#1d1d1f] sm:opacity-100"
              >
                {VOICE_OPTIONS.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </select>
              </span>
              <button
                type="button"
                aria-pressed={showKeyboard}
                aria-label={showKeyboard ? "Hide keyboard" : "Type instead"}
                onClick={() => setShowKeyboard((v) => !v)}
                className={`press focus-ring inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-full ${
                  showKeyboard ? "bg-[#eef5f1] text-[#1b4332]" : "text-[#6e6e73] hover:bg-[#f5f5f7]"
                }`}
              >
                <Keyboard aria-hidden="true" className="h-4 w-4" />
              </button>
            </div>
          </div>

          {showKeyboard && (
          <ComposerPrimitive.Root className="mt-3 flex items-center gap-2 rounded-3xl border border-black/[0.14] bg-[#fbfbfd] px-2.5 py-1.5 shadow-xs focus-within:border-[#1b4332] focus-within:bg-white">
            <label htmlFor="scout-prompt-input" className="sr-only">
              Type a message to Property Scout
            </label>
            <ComposerPrimitive.Input
              id="scout-prompt-input"
              autoFocus
              maxLength={MAX_MESSAGE_CHARS}
              placeholder={!isSessionReady ? "Connecting to Property Scout..." : "Type instead of talking..."}
              className="min-h-[40px] min-w-0 flex-1 resize-none bg-transparent px-2 py-2 text-base text-[#1d1d1f] placeholder-[#6e6e73] focus:outline-none sm:text-sm"
            />
            <ComposerPrimitive.Send
              aria-label="Send message"
              disabled={isBusy}
              className="press focus-ring inline-flex min-h-[40px] min-w-[40px] shrink-0 items-center justify-center rounded-full bg-[#1d1d1f] text-white hover:bg-black disabled:opacity-40"
            >
              <ArrowUp aria-hidden="true" className="h-4 w-4" />
            </ComposerPrimitive.Send>
          </ComposerPrimitive.Root>
          )}
        </div>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}
