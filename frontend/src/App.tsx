import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Compass, Plus, WifiOff, X } from "lucide-react";
import {
  bookVisit,
  ChatError,
  createSession,
  isSpeechEnabled,
  sendChat,
  splitForSpeech,
  synthesizeSpeech,
  transcribeAudio,
} from "./api";
import { MobileSummarySheet, Sidebar } from "./components/Sidebar";
import { VoiceRecorder, type AIUiStage, type TurnArtifact } from "./components/VoiceRecorder";
import type { ChatResponse, SessionState } from "./types";

const MAX_AUTO_RETRIES = 1;
// Longest we hold a reply's text waiting for its voice before showing it anyway.
const MAX_VOICE_WAIT_MS = 6000;
const MAX_RETRY_WAIT_SEC = 30;

export default function App() {
  const [state, setState] = useState<SessionState | null>(null);
  const [liveTranscript, setLiveTranscript] = useState("");
  const [turnArtifacts, setTurnArtifacts] = useState<Record<number, TurnArtifact>>({});
  const [emailDispatched, setEmailDispatched] = useState(false);
  const [aiStage, setAiStage] = useState<AIUiStage>("idle");
  const [stageNote, setStageNote] = useState<string | null>(null);
  // Shown in the thread as soon as it is sent, until the server echoes it back with the reply.
  const [pendingUserText, setPendingUserText] = useState<string | null>(null);
  const [error, setErrorState] = useState<{ message: string; code: string | null } | null>(null);
  const [lastFailedText, setLastFailedText] = useState<string | null>(null);
  const [online, setOnline] = useState(() => (typeof navigator === "undefined" ? true : navigator.onLine));

  /** Show an error in plain language; ChatError carries a code that picks the recovery action. */
  const setError = useCallback((err: unknown) => {
    if (err === null) {
      setErrorState(null);
      return;
    }
    if (err instanceof ChatError) setErrorState({ message: err.message, code: err.code });
    else setErrorState({ message: "Something went wrong. Try again.", code: null });
  }, []);

  const connect = useCallback(async () => {
    try {
      const res = await createSession();
      setState(res.state);
      setErrorState(null);
    } catch (err) {
      setError(err);
    }
  }, [setError]);

  const startNewSession = useCallback(async () => {
    setErrorState(null);
    setLastFailedText(null);
    setLiveTranscript("");
    setTurnArtifacts({});
    setEmailDispatched(false);
    setAiStage("idle");
    await connect();
  }, [connect]);

  useEffect(() => {
    void connect();
  }, [connect]);

  // Connection changes: say so immediately, and reconnect on return if we never got a session.
  useEffect(() => {
    const goOnline = () => setOnline(true);
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, []);
  useEffect(() => {
    if (online && !state) void connect();
  }, [online, state, connect]);

  const handleTextSubmit = useCallback(
    async (message: string) => {
      if (!state) return;
      setAiStage("thinking");
      setError(null);
      setLastFailedText(null);
      setPendingUserText(message);
      try {
        let res: ChatResponse;
        for (let attempt = 0; ; attempt++) {
          try {
            res = await sendChat(state.session_id, message);
            break;
          } catch (err: unknown) {
            // The backend never falls back to keyword rules: when the LLM is busy, wait and retry once.
            if (err instanceof ChatError && err.retryable && attempt < MAX_AUTO_RETRIES) {
              const waitSec = Math.min(Math.max(err.retryAfterSec ?? 3, 1), MAX_RETRY_WAIT_SEC);
              setStageNote(`${err.message} Retrying in ${Math.ceil(waitSec)}s…`);
              setAiStage("retrying");
              await new Promise((resolve) => setTimeout(resolve, waitSec * 1000));
              setStageNote(null);
              setAiStage("thinking");
              continue;
            }
            throw err;
          }
        }
        // Voice-first: keep the reply behind "Thinking…" until its first sentence of audio is
        // ready, so the text appears and the voice starts together. All clips are fetched in
        // parallel (cached for playback); a slow or failed voice never holds text past the cap.
        if (isSpeechEnabled()) {
          const clips = splitForSpeech(res.reply_text).map((chunk) => synthesizeSpeech(chunk).catch(() => null));
          if (clips.length > 0) {
            await Promise.race([
              clips[0],
              new Promise<null>((resolve) => setTimeout(() => resolve(null), MAX_VOICE_WAIT_MS)),
            ]);
          }
        }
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
        setError(err);
      } finally {
        setPendingUserText(null);
        setStageNote(null);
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
        setError(err);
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
        setError(err);
      }
    },
    [state]
  );

  /** Scroll the conversation to a listing's most recent card and briefly highlight it. */
  const focusListing = useCallback((listingId: string) => {
    const cards = document.querySelectorAll<HTMLElement>(`[data-listing-id="${CSS.escape(listingId)}"]`);
    const card = cards[cards.length - 1];
    if (!card) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    card.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
    card.classList.remove("card-flash");
    void card.offsetWidth; // restart the highlight if clicked again
    card.classList.add("card-flash");
  }, []);

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-white text-[#1b1b1d]">
      <Sidebar state={state} onNewSearch={startNewSession} onFocusListing={focusListing} />

      {/* Main Centered Thread */}
      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex min-h-13 shrink-0 items-center justify-between border-b border-black/[0.08] px-4 pt-[env(safe-area-inset-top)] sm:px-6">
          <div className="flex items-center gap-3">
            <Compass aria-hidden="true" className="h-4 w-4 text-[#012d1d] rail:hidden" />
            <h1 className="text-sm font-semibold tracking-[-0.01em] text-[#1b1b1d] rail:sr-only">Property Scout</h1>
          </div>
          <div className="flex items-center gap-2">
            <MobileSummarySheet state={state} onFocusListing={focusListing} />
            <button
              type="button"
              onClick={startNewSession}
              className="press focus-ring inline-flex min-h-[40px] items-center gap-1 rounded-lg border border-black/[0.08] bg-[#f6f3f5] px-2.5 text-xs font-medium text-[#1b1b1d] hover:bg-black/[0.06] rail:hidden"
            >
              <Plus aria-hidden="true" className="h-3.5 w-3.5" /> New
            </button>
          </div>
        </header>

        <>
            {!online && (
              <div role="status" className="animate-status-in mx-auto mt-3 w-full max-w-3xl px-4">
                <div className="flex items-center gap-2 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
                  <WifiOff aria-hidden="true" className="h-4 w-4 shrink-0" />
                  <span>You're offline. Property Scout will reconnect when your connection is back.</span>
                </div>
              </div>
            )}
            {error && online && (
              <div role="alert" className="animate-status-in mx-auto mt-3 w-full max-w-3xl px-4">
                <div className="flex items-center gap-2 rounded-2xl border border-red-200 bg-red-50 py-1.5 pl-4 pr-1.5 text-xs text-red-800">
                  <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
                  <span className="min-w-0 flex-1 py-1">{error.message}</span>
                  {error.code === "session_expired" ? (
                    <button
                      type="button"
                      onClick={() => void startNewSession()}
                      className="press focus-ring shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1.5 font-medium text-red-700 hover:bg-red-100"
                    >
                      Start new search
                    </button>
                  ) : !state ? (
                    <button
                      type="button"
                      onClick={() => void connect()}
                      className="press focus-ring shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1.5 font-medium text-red-700 hover:bg-red-100"
                    >
                      Reconnect
                    </button>
                  ) : lastFailedText ? (
                    <button
                      type="button"
                      onClick={() => handleTextSubmit(lastFailedText)}
                      className="press focus-ring shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1.5 font-medium text-red-700 hover:bg-red-100"
                    >
                      Try again
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => setErrorState(null)}
                    aria-label="Dismiss"
                    className="press focus-ring inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-red-700 hover:bg-red-100"
                  >
                    <X aria-hidden="true" className="h-4 w-4" />
                  </button>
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
                stageNote={stageNote}
                pendingUserText={pendingUserText}
                isSessionReady={Boolean(state)}
                onLiveTranscript={setLiveTranscript}
                onAudioCaptured={handleAudioCaptured}
                onTextSubmit={handleTextSubmit}
                onBook={handleBook}
              />
            </div>
        </>
      </div>
    </div>
  );
}
