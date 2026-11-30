import { useCallback, useEffect, useState } from "react";
import { Compass, Plus } from "lucide-react";
import { bookVisit, createSession, sendChat, synthesizeSpeech, transcribeAudio } from "./api";
import { OwnerPortal } from "./components/OwnerPortal";
import { VoiceRecorder, type AIUiStage, type TurnArtifact } from "./components/VoiceRecorder";
import type { SessionState } from "./types";

export default function App() {
  const [viewMode, setViewMode] = useState<"renter" | "owner">("renter");
  const [state, setState] = useState<SessionState | null>(null);
  const [liveTranscript, setLiveTranscript] = useState("");
  const [turnArtifacts, setTurnArtifacts] = useState<Record<number, TurnArtifact>>({});
  const [emailDispatched, setEmailDispatched] = useState(false);
  const [aiStage, setAiStage] = useState<AIUiStage>("idle");
  const [error, setError] = useState<string | null>(null);
  const [lastFailedText, setLastFailedText] = useState<string | null>(null);

  const startNewSession = useCallback(async () => {
    setError(null);
    setLastFailedText(null);
    setLiveTranscript("");
    setTurnArtifacts({});
    setEmailDispatched(false);
    setAiStage("idle");
    const res = await createSession();
    setState(res.state);
  }, []);

  useEffect(() => {
    let cancelled = false;
    createSession()
      .then((res) => {
        if (!cancelled) setState(res.state);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Backend unreachable");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleTextSubmit = useCallback(
    async (message: string) => {
      if (!state) return;
      setAiStage("thinking");
      setError(null);
      setLastFailedText(null);
      try {
        const res = await sendChat(state.session_id, message);
        // Pre-warm neural TTS audio so text and speech start together
        await Promise.race([
          synthesizeSpeech(res.reply_text).catch(() => null),
          new Promise<null>((resolve) => setTimeout(() => resolve(null), 2500)),
        ]);
        setState(res.state);
        const assistantIdx = res.state.turn_history.length - 1;
        if (assistantIdx >= 0) {
          const showShortlist =
            res.diff.added.length > 0 ||
            res.diff.removed.length > 0 ||
            res.state.turn_history[assistantIdx]?.intent === "REFINE_SHORTLIST";
          setTurnArtifacts((prev) => ({
            ...prev,
            [assistantIdx]: {
              shortlist: showShortlist ? res.state.shortlist : [],
              diff: res.diff,
              sources: res.sources,
              mcpTrace: res.mcp_trace,
              booking:
                res.state.turn_history[assistantIdx]?.intent === "BOOK_VISIT"
                  ? res.state.booking
                  : undefined,
            },
          }));
        }
      } catch (err: unknown) {
        setLastFailedText(message);
        setError(err instanceof Error ? err.message : "Chat failed");
      } finally {
        setAiStage("idle");
      }
    },
    [state]
  );

  const handleAudioCaptured = useCallback(
    async (blob: Blob) => {
      if (!state) return;
      setAiStage("transcribing");
      setError(null);
      try {
        const transcript = await transcribeAudio(blob, state.session_id);
        setLiveTranscript(transcript);
        if (transcript.trim()) {
          await handleTextSubmit(transcript);
        } else {
          setAiStage("idle");
        }
      } catch (err: unknown) {
        setAiStage("idle");
        setError(err instanceof Error ? err.message : "Transcription failed");
        throw err;
      }
    },
    [state, handleTextSubmit]
  );

  const handleBook = useCallback(
    async (listingId: string, slotIso: string, email?: string) => {
      if (!state) return;
      setError(null);
      try {
        const res = await bookVisit(state.session_id, listingId, slotIso, email);
        setState(res.state);
        setEmailDispatched(res.email_dispatched);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Booking failed");
      }
    },
    [state]
  );

  const prefs = state?.preferences;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-[#1b1b1d]">
      {/* Stitch-inspired Left Navigation Rail */}
      <aside className="hidden w-[260px] shrink-0 flex-col border-r border-black/[0.08] bg-[#f6f3f5] p-3.5 md:flex">
        <div className="mb-4 flex items-center gap-2.5 px-1.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#012d1d] text-white shadow-xs">
            <Compass aria-hidden="true" className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-[13px] font-semibold tracking-[-0.015em] text-[#1b1b1d]">
              Property Scout
            </h1>
            <p className="text-[11px] text-[#717973]">Bengaluru Home Finder</p>
          </div>
        </div>

        <button
          type="button"
          onClick={startNewSession}
          className="focus-ring mb-4 flex min-h-[38px] items-center justify-between rounded-xl border border-black/[0.08] bg-white px-3 py-2 text-xs font-medium text-[#1b1b1d] shadow-2xs transition hover:bg-black/[0.02] active:scale-[0.98]"
        >
          <span className="flex items-center gap-2">
            <Plus aria-hidden="true" className="h-3.5 w-3.5 text-[#414844]" />
            New Scout Thread
          </span>
          <span className="rounded bg-[#f0edef] px-1.5 py-0.5 font-mono text-[10px] text-[#717973]">
            ⌘N
          </span>
        </button>

        <nav className="mb-4 space-y-1 text-[12px]" aria-label="Scout sections">
          <button
            type="button"
            onClick={() => setViewMode("renter")}
            className={`w-full rounded-lg px-2.5 py-1.5 text-left font-medium transition-colors ${
              viewMode === "renter"
                ? "bg-white text-[#1b1b1d] shadow-2xs"
                : "text-[#414844] hover:bg-black/[0.04]"
            }`}
          >
            Scout Stream
          </button>
          <div className="px-2.5 py-1 text-[#717973] flex items-center justify-between">
            <span>Shortlisted</span>
            <span className="tabular-nums font-mono text-[11px]">
              {state?.shortlist.length ?? 0}
            </span>
          </div>
          <div className="px-2.5 py-1 text-[#717973] flex items-center justify-between">
            <span>Metro &amp; Commute</span>
            <span className="font-mono text-[11px]">
              {prefs?.max_metro_walk_min ? `≤${prefs.max_metro_walk_min}m` : "OSM"}
            </span>
          </div>
        </nav>

        <div className="flex-1 space-y-3 overflow-y-auto px-0.5 text-xs">
          <div className="rounded-2xl border border-black/[0.08] bg-white p-3.5 space-y-2.5 shadow-2xs">
            <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
              Live Preferences
            </p>
            <div className="space-y-1.5 text-[#414844]">
              <p className="flex justify-between gap-2">
                <span>Neighborhood</span>
                <strong className="text-right font-medium text-[#1b1b1d]">
                  {prefs?.neighborhoods.join(", ") || "Any"}
                </strong>
              </p>
              <p className="flex justify-between gap-2">
                <span>Layout</span>
                <strong className="font-medium text-[#1b1b1d]">
                  {prefs?.bhk ? `${prefs.bhk} BHK` : "Any"}
                </strong>
              </p>
              <p className="flex justify-between gap-2">
                <span>Budget</span>
                <strong className="tabular-nums font-mono font-semibold text-[#1b1b1d]">
                  {prefs?.max_rent_inr ? `₹${prefs.max_rent_inr.toLocaleString("en-IN")}/mo` : "Any"}
                </strong>
              </p>
            </div>
            {prefs && prefs.must_haves.length > 0 && (
              <div className="flex flex-wrap gap-1 border-t border-black/[0.06] pt-2">
                {prefs.must_haves.map((m) => (
                  <span
                    key={m}
                    className="rounded-md bg-[#f6f3f5] px-2 py-0.5 text-[10px] font-medium capitalize text-[#414844]"
                  >
                    {m.replace("_", " ")}
                  </span>
                ))}
              </div>
            )}
          </div>

          {state?.booking.confirmation_code && (
            <div className="rounded-2xl border border-[#95d4b3] bg-white p-3.5 space-y-1.5 shadow-2xs">
              <div className="flex items-center justify-between gap-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
                  Next Site Visit
                </p>
                <span className="rounded-full bg-[#c1ecd4] px-2 py-0.5 text-[10px] font-semibold text-[#0e5138]">
                  Confirmed
                </span>
              </div>
              <p className="font-mono text-xs font-semibold text-[#012d1d]">
                #{state.booking.confirmation_code}
              </p>
              <p className="text-[11px] text-[#414844]">
                {state.booking.listing_id} · {state.booking.slot_iso}
              </p>
            </div>
          )}
        </div>

        {state && (
          <div className="mt-2 border-t border-black/[0.08] pt-3 px-1 text-[11px] font-mono text-[#717973]">
            Stage: <span className="font-medium text-[#012d1d]">{state.phase}</span>
          </div>
        )}
      </aside>

      {/* Main Centered Thread */}
      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex h-13 shrink-0 items-center justify-between border-b border-black/[0.08] px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Compass aria-hidden="true" className="h-4 w-4 text-[#012d1d] md:hidden" />
            <div
              role="tablist"
              aria-label="Workspace mode"
              className="inline-flex rounded-xl bg-[#f0edef] p-1 border border-black/[0.05]"
            >
              <button
                type="button"
                role="tab"
                aria-selected={viewMode === "renter"}
                onClick={() => setViewMode("renter")}
                className={`focus-ring rounded-lg px-3.5 py-1 text-xs font-medium transition-all ${
                  viewMode === "renter"
                    ? "bg-white text-[#1b1b1d] shadow-2xs"
                    : "text-[#717973] hover:text-[#1b1b1d]"
                }`}
              >
                Renter Scout
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={viewMode === "owner"}
                onClick={() => setViewMode("owner")}
                className={`focus-ring rounded-lg px-3.5 py-1 text-xs font-medium transition-all ${
                  viewMode === "owner"
                    ? "bg-white text-[#1b1b1d] shadow-2xs"
                    : "text-[#717973] hover:text-[#1b1b1d]"
                }`}
              >
                Owner Portal
              </button>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className="hidden items-center gap-1.5 rounded-full border border-black/[0.06] bg-[#f6f3f5] px-3 py-1 text-[11px] font-medium text-[#414844] sm:inline-flex">
              <span className="h-1.5 w-1.5 rounded-full bg-[#2c694e]" />
              OSM &amp; RAG Active · Bengaluru Grid
            </span>
            {viewMode === "renter" && (
              <button
                type="button"
                onClick={startNewSession}
                className="focus-ring inline-flex min-h-[34px] items-center gap-1 rounded-lg border border-black/[0.08] bg-[#f6f3f5] px-2.5 text-xs font-medium text-[#1b1b1d] hover:bg-black/[0.06] md:hidden"
              >
                <Plus aria-hidden="true" className="h-3.5 w-3.5" /> New
              </button>
            )}
          </div>
        </header>

        {viewMode === "owner" ? (
          <OwnerPortal />
        ) : (
          <>
            {error && (
              <div role="alert" className="mx-auto mt-3 w-full max-w-3xl px-4">
                <div className="flex items-center justify-between gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800">
                  <span>{error}</span>
                  {lastFailedText && (
                    <button
                      type="button"
                      onClick={() => handleTextSubmit(lastFailedText)}
                      className="focus-ring shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1 font-medium text-red-700 hover:bg-red-100"
                    >
                      Retry
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="min-h-0 flex-1">
              <VoiceRecorder
                phase={state?.phase || "PREFERENCE_COLLECTION"}
                turns={state?.turn_history || []}
                turnArtifacts={turnArtifacts}
                activeBooking={state?.booking}
                emailDispatched={emailDispatched}
                liveTranscript={liveTranscript}
                aiStage={aiStage}
                isSessionReady={Boolean(state)}
                onLiveTranscript={setLiveTranscript}
                onAudioCaptured={handleAudioCaptured}
                onTextSubmit={handleTextSubmit}
                onBook={handleBook}
              />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
