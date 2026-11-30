import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { synthesizeSpeech } from "../api";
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
  Loader2,
  Mail,
  MapPin,
  Mic,
  MicOff,
  Plus,
  ShieldCheck,
  Square,
  Train,
  Volume2,
  VolumeX,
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

export type AIUiStage = "idle" | "transcribing" | "thinking";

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
  isSessionReady: boolean;
  onLiveTranscript: (text: string) => void;
  onAudioCaptured: (blob: Blob) => Promise<void>;
  onTextSubmit: (text: string) => Promise<void>;
  onBook: (listingId: string, slotIso: string, email?: string) => Promise<void>;
}

const WELCOME_SUGGESTIONS = [
  {
    title: "2BHK in Koramangala",
    subtitle: "Budget 45k, need parking",
    prompt: "I'm looking for a 2BHK in Koramangala, budget 45k, need parking.",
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
      "Drop anything above 40k",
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
  const [slotLocal, setSlotLocal] = useState("2026-09-18T16:00");
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submitBooking(e: React.FormEvent, listingId: string) {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    try {
      await onBook(listingId, `${slotLocal}:00+05:30`, email.trim() || undefined);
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
                className="rounded-2xl border border-black/[0.08] bg-white p-4 text-xs shadow-2xs space-y-3"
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

                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
                      {item.listing.sub_locality}, {item.listing.neighborhood}
                    </p>
                    <h4 className="flex items-center gap-1.5 text-[15px] font-semibold tracking-tight text-[#1b1b1d]">
                      <Building2 aria-hidden="true" className="h-4 w-4 shrink-0 text-[#012d1d]" />
                      <span className="truncate">{item.listing.society_name}</span>
                    </h4>
                    <p className="text-[12px] text-[#414844]">
                      <span className="tabular-nums font-medium">{item.listing.bedrooms_bhk} BHK</span>
                      {item.listing.sqft ? ` · ${item.listing.sqft.toLocaleString("en-IN")} sq.ft` : ""}
                      {` · ${item.listing.furnishing}`}
                    </p>
                  </div>

                  <div className="shrink-0 text-right">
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
                        : "OpenStreetMap metro data unavailable"}
                    </span>
                  </div>
                  <span className="text-[10px] font-mono text-[#717973]">
                    {osm.amenities_within_500m.length > 0
                      ? `${osm.amenities_within_500m.slice(0, 3).join(" · ")}`
                      : "OSM verified"}
                  </span>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-black/[0.06] pt-2.5">
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={() => setExpandedSnapId(isExpanded ? null : item.listing_id)}
                    className="focus-ring inline-flex min-h-[44px] sm:min-h-[32px] items-center gap-1 rounded-lg px-2 text-[11px] font-medium text-[#414844] hover:bg-[#f6f3f5] hover:text-[#1b1b1d]"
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
                    className="focus-ring min-h-[44px] sm:min-h-[34px] rounded-xl bg-[#012d1d] px-4 py-1.5 text-[11px] font-semibold text-white transition hover:bg-[#1b4332] active:scale-[0.98]"
                  >
                    Select for Site Visit
                  </button>
                </div>

                {isExpanded && (
                  <div className="animate-message-in rounded-xl border border-black/[0.08] bg-white p-2.5 space-y-1.5 text-[11px] text-[#424245]">
                    <p className="flex items-start gap-1.5">
                      <Train aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1b4332]" />
                      <span className="tabular-nums">
                        <strong className="text-[#1d1d1f]">Transit:</strong>{" "}
                        {osm.status === "ok" && osm.nearest_metro
                          ? `${osm.nearest_metro.name} (${osm.nearest_metro.distance_m}m, ~${osm.nearest_metro.walk_min} min walk)`
                          : osm.commute_note
                          ? `${osm.commute_note} (Metro distance unavailable)`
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
                )}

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
            Slot: <strong>{formatSlot(confirmedBooking.slot_iso)}</strong> (Listing:{" "}
            {confirmedBooking.listing_id})
          </p>
          {emailDispatched && (
            <p className="text-[#2d5a45]">Shortlist PDF email queued via n8n.</p>
          )}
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
              title={s.excerpt}
              className="focus-ring inline-flex min-h-[32px] items-center gap-1 rounded-full border border-black/[0.08] bg-[#f6f3f5] px-2.5 py-0.5 text-[11px] font-medium text-[#1b1b1d] hover:border-black/20"
            >
              <BookOpen aria-hidden="true" className="h-3 w-3 text-[#012d1d]" />
              [{s.chunk_id}] {s.section_heading}
              <ExternalLink aria-hidden="true" className="h-2.5 w-2.5 text-[#717973]" />
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

export function VoiceRecorder({
  phase,
  turns,
  turnArtifacts,
  activeBooking,
  emailDispatched,
  liveTranscript,
  aiStage,
  isSessionReady,
  onLiveTranscript,
  onAudioCaptured,
  onTextSubmit,
  onBook,
}: VoiceRecorderProps) {
  const [recording, setRecording] = useState(false);
  const [heardSpeechUi, setHeardSpeechUi] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [autoTts, setAutoTts] = useState(true);
  const [micNotice, setMicNotice] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const browserTranscriptRef = useRef<string>("");
  const recognitionRef = useRef<{ stop: () => void } | null>(null);
  const lastSpokenIdxRef = useRef<number>(-1);
  const utterRef = useRef<SpeechSynthesisUtterance | null>(null);
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);
  const ttsUrlRef = useRef<string | null>(null);
  const ttsTimerRef = useRef<number | null>(null);
  const rafRef = useRef<number | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const eqContainerRef = useRef<HTMLSpanElement | null>(null);
  const micBtnRef = useRef<HTMLButtonElement | null>(null);
  const emptyMicBtnRef = useRef<HTMLButtonElement | null>(null);

  const isBusy = aiStage !== "idle" || !isSessionReady;

  const cleanupAudioMeter = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (micBtnRef.current) micBtnRef.current.style.boxShadow = "";
    if (emptyMicBtnRef.current) emptyMicBtnRef.current.style.boxShadow = "";
  }, []);

  const stopSpeaking = useCallback(() => {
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

  const startListening = useCallback(async () => {
    if (recorderRef.current && recorderRef.current.state === "recording") return;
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
        if (micBtnRef.current) {
          micBtnRef.current.style.boxShadow = `0 0 ${10 + Math.round(level * 18)}px rgba(220,38,38,0.45)`;
        }
        if (emptyMicBtnRef.current) {
          emptyMicBtnRef.current.style.boxShadow = `0 0 ${16 + Math.round(level * 28)}px rgba(220,38,38,0.45)`;
        }

        const now = performance.now();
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
    } catch {
      setMicNotice("Microphone unavailable (HTTPS or localhost required). Use prompts or type below.");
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

  const speakText = useCallback(async (text: string) => {
    const cleaned = text.replace(/\[[^\]]+\]/g, "").trim();
    if (!cleaned) return;
    stopSpeaking();

    try {
      const wavBlob = await synthesizeSpeech(cleaned);
      if (wavBlob) {
        const url = URL.createObjectURL(wavBlob);
        ttsUrlRef.current = url;
        const audio = new Audio(url);
        ttsAudioRef.current = audio;
        audio.onplay = () => setSpeaking(true);
        audio.onended = () => {
          stopSpeaking();
        };
        audio.onerror = () => {
          stopSpeaking();
        };
        await audio.play();
        return;
      }
    } catch {
      // Fall back to browser Web Speech API if /api/tts is unavailable
    }

    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(cleaned);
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
    utter.onstart = () => setSpeaking(true);
    utter.onend = () => {
      utterRef.current = null;
      setSpeaking(false);
    };
    utter.onerror = () => {
      utterRef.current = null;
      setSpeaking(false);
    };
    utterRef.current = utter;
    ttsTimerRef.current = window.setTimeout(() => {
      try {
        window.speechSynthesis.resume();
        window.speechSynthesis.speak(utter);
      } catch {
        setSpeaking(false);
      }
    }, 60);
  }, [stopSpeaking]);

  useEffect(() => {
    if (!autoTts || turns.length === 0) return;
    const lastIdx = turns.length - 1;
    const last = turns[lastIdx];
    if (last.role === "assistant" && lastIdx !== lastSpokenIdxRef.current) {
      lastSpokenIdxRef.current = lastIdx;
      speakText(last.text);
    }
  }, [turns, autoTts, speakText]);

  useEffect(() => {
    return () => {
      stopSpeaking();
      stopListening();
    };
  }, [stopListening, stopSpeaking]);

  const threadMessages = useMemo<ThreadMessageLike[]>(
    () =>
      turns.map((t, idx) => ({
        id: `turn-${idx}`,
        role: t.role,
        content: [{ type: "text", text: t.text }],
      })),
    [turns]
  );

  const onNew = useCallback(
    async (message: AppendMessage) => {
      stopSpeaking();
      const textPart = message.content.find((p) => p.type === "text");
      const text = textPart && "text" in textPart ? textPart.text.trim() : "";
      if (!text || isBusy) return;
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

  const quickChips = getQuickChips(phase);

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
                <button
                  ref={emptyMicBtnRef}
                  type="button"
                  onClick={() => (recording ? stopListening() : startListening())}
                  disabled={isBusy}
                  aria-pressed={recording}
                  className={`focus-ring mb-6 flex h-16 w-16 items-center justify-center rounded-full border transition active:scale-[0.96] ${
                    recording
                      ? "border-red-600 bg-red-600 text-white"
                      : "border-[#012d1d] bg-[#012d1d] text-white shadow-sm hover:bg-[#1b4332]"
                  }`}
                  aria-label={recording ? "Stop listening" : "Tap microphone to speak"}
                >
                  {recording ? (
                    <MicOff aria-hidden="true" className="h-6 w-6" />
                  ) : (
                    <Mic aria-hidden="true" className="h-6 w-6" />
                  )}
                </button>

                <h2 className="text-2xl font-semibold tracking-[-0.025em] text-[#1b1b1d]">
                  Where in Bengaluru would you like to live?
                </h2>
                <p className="mt-2 max-w-md text-sm leading-relaxed text-[#717973]">
                  {recording
                    ? heardSpeechUi
                      ? "Hearing you... pause naturally when done to send automatically."
                      : "Listening... Speak now."
                    : speaking
                    ? "Speaking response... tap microphone to interrupt."
                    : "Tap the microphone and speak naturally — I'll detect your pause and send automatically."}
                </p>

                <div className="mt-8 grid w-full gap-2.5 sm:grid-cols-2 text-left">
                  {WELCOME_SUGGESTIONS.map((s) => (
                    <button
                      key={s.title}
                      type="button"
                      disabled={isBusy}
                      onClick={() => onTextSubmit(s.prompt)}
                      className="focus-ring flex min-h-[64px] flex-col justify-center rounded-2xl border border-black/[0.08] bg-[#f5f5f7] px-4 py-3 transition duration-150 hover:border-black/[0.15] hover:bg-[#ebebef] active:scale-[0.98] disabled:opacity-50"
                    >
                      <span className="text-sm font-medium text-[#1d1d1f]">{s.title}</span>
                      <span className="text-xs text-[#6e6e73]">{s.subtitle}</span>
                    </button>
                  ))}
                </div>
              </div>
            </ThreadPrimitive.Empty>

            <ThreadPrimitive.Messages
              components={{
                UserMessage: () => (
                  <MessagePrimitive.Root className="animate-message-in mb-5 flex justify-end">
                    <div className="max-w-[82%] rounded-3xl bg-[#1b4332] px-4 py-2.5 text-sm text-white break-words shadow-2xs">
                      <MessagePrimitive.Parts components={{ Text: MessagePartPrimitive.Text }} />
                    </div>
                  </MessagePrimitive.Root>
                ),
                AssistantMessage: () => {
                  const msgId = useAuiState((s) => s.message.id);
                  const turnIdx = Number(msgId.replace("turn-", ""));
                  const artifact = Number.isFinite(turnIdx) ? turnArtifacts[turnIdx] : undefined;
                  return (
                    <MessagePrimitive.Root className="animate-message-in group mb-6 flex gap-3.5">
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
                              else if (turnText) speakText(turnText);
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
                },
              }}
            />

            {/* Explicit AI States: Transcribing vs Thinking */}
            {(aiStage === "transcribing" || aiStage === "thinking") && (
              <div aria-live="polite" className="animate-message-in mb-6 flex items-center gap-3.5">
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
                      ? "Transcribing voice with faster-whisper"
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
        <div className="mx-auto w-full max-w-3xl px-4 pb-4 pt-2">
          <ThreadPrimitive.ScrollToBottom asChild>
            <button
              type="button"
              aria-label="Scroll to bottom"
              className="focus-ring mx-auto mb-2 flex h-8 w-8 items-center justify-center rounded-full border border-black/[0.08] bg-white text-[#424245] shadow-sm hover:bg-[#f5f5f7]"
            >
              <ArrowDown aria-hidden="true" className="h-4 w-4" />
            </button>
          </ThreadPrimitive.ScrollToBottom>

          {/* Live AI Voice State Bar */}
          {(recording || speaking || aiStage !== "idle" || micNotice) && (
            <div aria-live="polite" className="mb-2 flex flex-wrap items-center justify-between gap-2 px-1 text-xs">
              <div className="flex items-center gap-2">
                {recording && (
                  <span className="inline-flex items-center gap-2 rounded-full border border-red-200 bg-red-50 px-3 py-1 font-medium text-red-700">
                    <AudioEqualizer containerRef={eqContainerRef} />
                    {heardSpeechUi ? "Hearing you... (auto-sends on pause)" : "Listening... Speak now"}
                  </span>
                )}
                {!recording && aiStage === "transcribing" && (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-black/[0.08] bg-[#f5f5f7] px-3 py-1 font-medium text-[#424245]">
                    <Loader2 aria-hidden="true" className="h-3 w-3 animate-spin" /> Transcribing...
                  </span>
                )}
                {!recording && aiStage === "thinking" && (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-[#bfd6c9] bg-[#eef5f1] px-3 py-1 font-medium text-[#1b4332]">
                    <Loader2 aria-hidden="true" className="h-3 w-3 animate-spin" /> Thinking...
                  </span>
                )}
                {speaking && (
                  <button
                    type="button"
                    onClick={stopSpeaking}
                    className="focus-ring inline-flex items-center gap-1.5 rounded-full border border-[#bfd6c9] bg-[#eef5f1] px-3 py-1 font-medium text-[#1b4332] hover:bg-[#e1efe7]"
                  >
                    <Square aria-hidden="true" className="h-2.5 w-2.5 fill-current" /> Speaking (tap to stop)
                  </button>
                )}
                {micNotice && !recording && (
                  <span role="alert" className="text-amber-800">
                    {micNotice}
                  </span>
                )}
              </div>
            </div>
          )}

          {liveTranscript && (
            <div
              aria-live="polite"
              className="mb-2 rounded-xl border border-[#bfd6c9] bg-[#eef5f1] px-3 py-1.5 text-xs text-[#1b4332] break-words"
            >
              <span className="font-semibold">Live Transcript: </span>
              {liveTranscript}
            </div>
          )}

          {quickChips.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {quickChips.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  disabled={isBusy}
                  onClick={() => onTextSubmit(chip)}
                  className="focus-ring min-h-[34px] rounded-full border border-black/[0.08] bg-[#f5f5f7] px-3 py-1 text-xs font-medium text-[#1d1d1f] transition hover:border-[#bfd6c9] hover:bg-[#eef5f1] hover:text-[#1b4332] active:scale-[0.98] disabled:opacity-40"
                >
                  {chip}
                </button>
              ))}
            </div>
          )}

          <ComposerPrimitive.Root className="flex items-center gap-2 rounded-3xl border border-black/[0.14] bg-[#fbfbfd] px-2.5 py-1.5 shadow-xs focus-within:border-[#1b4332] focus-within:bg-white">
            <button
              ref={micBtnRef}
              type="button"
              onClick={() => (recording ? stopListening() : startListening())}
              disabled={isBusy}
              aria-pressed={recording}
              aria-label={recording ? "Stop voice recording" : "Tap microphone to speak (auto-sends on pause)"}
              className={`focus-ring inline-flex min-h-[40px] min-w-[40px] shrink-0 items-center justify-center rounded-full transition ${
                recording
                  ? "bg-red-600 text-white"
                  : "bg-[#f6f3f5] text-[#414844] hover:bg-[#012d1d] hover:text-white disabled:opacity-40"
              }`}
            >
              {recording ? (
                <MicOff aria-hidden="true" className="h-4 w-4" />
              ) : (
                <Mic aria-hidden="true" className="h-4 w-4" />
              )}
            </button>

            <label htmlFor="scout-prompt-input" className="sr-only">
              Message Property Scout
            </label>
            <ComposerPrimitive.Input
              id="scout-prompt-input"
              placeholder={
                !isSessionReady
                  ? "Connecting to Property Scout..."
                  : recording
                  ? "Listening..."
                  : aiStage === "transcribing"
                  ? "Transcribing speech..."
                  : aiStage === "thinking"
                  ? "Thinking..."
                  : "Message Property Scout..."
              }
              className="min-h-[40px] min-w-0 flex-1 resize-none bg-transparent px-2 py-2 text-sm text-[#1d1d1f] placeholder-[#6e6e73] focus:outline-none"
            />

            <button
              type="button"
              aria-pressed={autoTts}
              aria-label={autoTts ? "Mute voice replies" : "Enable voice replies"}
              onClick={() => {
                if (autoTts) stopSpeaking();
                setAutoTts((v) => !v);
              }}
              className={`focus-ring inline-flex min-h-[36px] min-w-[36px] shrink-0 items-center justify-center rounded-full ${
                autoTts ? "text-[#1b4332] hover:bg-[#eef5f1]" : "text-[#6e6e73] hover:bg-[#f5f5f7]"
              }`}
            >
              {autoTts ? (
                <Volume2 aria-hidden="true" className="h-4 w-4" />
              ) : (
                <VolumeX aria-hidden="true" className="h-4 w-4" />
              )}
            </button>

            <ComposerPrimitive.Send
              aria-label="Send message"
              disabled={isBusy}
              className="focus-ring inline-flex min-h-[40px] min-w-[40px] shrink-0 items-center justify-center rounded-full bg-[#1d1d1f] text-white transition hover:bg-black disabled:opacity-40 active:scale-[0.96]"
            >
              <ArrowUp aria-hidden="true" className="h-4 w-4" />
            </ComposerPrimitive.Send>
          </ComposerPrimitive.Root>
        </div>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}
