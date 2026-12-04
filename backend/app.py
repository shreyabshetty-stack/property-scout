"""FastAPI application entrypoint for The Property Scout."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import math
import re
import os
import tempfile
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager

from dotenv import load_dotenv
import httpx
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

load_dotenv()

from backend.mcp_client import OpenStreetMapMCPClient
from backend.models import (
    Booking,
    BookRequest,
    BookResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
    SessionCreateResponse,
    SessionPhase,
    SessionState,
    TranscribeResponse,
)
from backend import nvidia_speech
from backend.speech_text import to_speech_text
from backend.n8n_client import send_shortlist_email
from backend.agent import PropertyScoutAgent
from backend.orchestrator import LLMUnavailableError, PropertyScoutOrchestrator
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    # "magpie:Magpie-Multilingual.EN-US.Sofia" or "edge:en-IN-NeerjaNeural"; empty uses the server default.
    voice: str | None = Field(default=None, max_length=80)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("property_scout")

MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_BOOKING_DAYS_AHEAD = 60
IST = timezone(timedelta(hours=5, minutes=30))
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
MAGPIE_VOICE_RE = re.compile(r"^Magpie-Multilingual\.[A-Z]{2}-[A-Z]{2}\.[A-Za-z]+(?:\.[A-Za-z]+)?$")
EDGE_VOICE_RE = re.compile(r"^[a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural$")
MAX_CHAT_TURNS_PER_HOUR = 120
MAX_STT_CALLS_PER_HOUR = 120

_rate_buckets: dict[str, list[float]] = defaultdict(list)
_whisper_model = None
_groq_stt_client = None

BENGALURU_STT_PROMPT = "Koramangala, Indiranagar, HSR Layout, BHK."


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel

        model_name = os.getenv("WHISPER_MODEL", "base.en")
        _whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _whisper_model


def _transcribe_bytes_local(audio_bytes: bytes, suffix: str = ".webm") -> str:
    import av
    import numpy as np

    model = _get_whisper_model()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name
    try:
        resampler = av.audio.resampler.AudioResampler(format="flt", layout="mono", rate=16000)
        chunks: list[np.ndarray] = []
        with av.open(tmp_path, mode="r") as container:
            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    chunks.append(resampled.to_ndarray().reshape(-1))
        for resampled in resampler.resample(None):
            chunks.append(resampled.to_ndarray().reshape(-1))
        if not chunks:
            return ""
        audio_np = np.concatenate(chunks).astype(np.float32)
        segments, _ = model.transcribe(audio_np, language="en")
        return " ".join(seg.text.strip() for seg in segments).strip()
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


async def _transcribe_bytes_deepgram(audio_bytes: bytes, content_type: str) -> str | None:
    dg_key = os.getenv("DEEPGRAM_API_KEY", "").strip()
    if not dg_key or dg_key == "your_deepgram_api_key_here":
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true&language=en-IN",
                headers={
                    "Authorization": f"Token {dg_key}",
                    "Content-Type": content_type or "audio/webm",
                },
                content=audio_bytes,
            )
            resp.raise_for_status()
            data = resp.json()
            transcript = (
                data.get("results", {})
                .get("channels", [{}])[0]
                .get("alternatives", [{}])[0]
                .get("transcript", "")
            )
            return transcript.strip()
    except Exception as exc:
        logger.warning("Deepgram nova-2 STT failed, falling back: %s", exc)
        return None


async def _synthesize_smallest_ai(text: str) -> bytes | None:
    sa_key = os.getenv("SMALLEST_AI_API_KEY", "").strip()
    if not sa_key or sa_key == "your_smallest_ai_api_key_here":
        return None
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                "https://api.smallest.ai/waves/v1/tts",
                headers={
                    "Authorization": f"Bearer {sa_key}",
                    "Content-Type": "application/json",
                    "Accept": "audio/wav",
                },
                json={
                    "text": text,
                    "voice_id": os.getenv("SMALLEST_AI_VOICE_ID", "meher"),
                    "model": os.getenv("SMALLEST_AI_TTS_MODEL", "lightning_v3.1_pro"),
                    "sample_rate": 16000,
                    "output_format": "wav",
                },
            )
            resp.raise_for_status()
            return resp.content if resp.content else None
    except Exception as exc:
        logger.warning("Smallest AI Waves TTS failed: %s", exc)
        return None


async def _transcribe_bytes_groq(audio_bytes: bytes, filename: str) -> str | None:
    global _groq_stt_client
    api_key = os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    if "groq.com" not in base_url and not os.getenv("GROQ_API_KEY"):
        return None
    try:
        from openai import AsyncOpenAI

        if _groq_stt_client is None:
            _groq_stt_client = AsyncOpenAI(
                api_key=os.getenv("GROQ_API_KEY") or api_key,
                base_url="https://api.groq.com/openai/v1",
                timeout=8.0,
            )
        stt_model = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3")
        resp = await _groq_stt_client.audio.transcriptions.create(
            model=stt_model,
            file=(filename or "audio.webm", audio_bytes),
            language="en",
            prompt=BENGALURU_STT_PROMPT,
        )
        return (resp.text or "").strip()
    except Exception as exc:
        logger.warning("Groq Whisper STT failed, falling back to local faster-whisper: %s", exc)
        return None


def _check_rate_limit(key: str, limit: int) -> None:
    now = time.time()
    window = [ts for ts in _rate_buckets[key] if now - ts < 3600]
    if len(window) >= limit:
        raise HTTPException(status_code=429, detail="Per-session rate limit exceeded")
    window.append(now)
    _rate_buckets[key] = window




def create_app(
    storage: SQLiteStorage | None = None,
    mcp_client: OpenStreetMapMCPClient | None = None,
    rag: NeighborhoodRAG | None = None,
) -> FastAPI:
    store = storage or SQLiteStorage()
    mcp = mcp_client or OpenStreetMapMCPClient(store)
    retriever = rag or NeighborhoodRAG()
    orchestrator = PropertyScoutOrchestrator(store, mcp, retriever)
    agent = PropertyScoutAgent(orchestrator)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await mcp.start()
        prewarm_task = asyncio.create_task(mcp.prewarm_listings(orchestrator.listings))

        def warm_rag() -> None:
            # Embed guide chunks (or load the cache) and the shortlist's standard query per area.
            if retriever.warm():
                for area in {c["neighborhood"] for c in retriever.chunks}:
                    retriever.retrieve(area, "transit safety amenities character", top_k=2)

        rag_task = asyncio.create_task(asyncio.to_thread(warm_rag))
        yield
        rag_task.cancel()
        prewarm_task.cancel()
        await mcp.stop()

    app = FastAPI(title="The Property Scout API", lifespan=lifespan)

    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.storage = store
    app.state.mcp = mcp
    app.state.rag = retriever
    app.state.orchestrator = orchestrator
    app.state.agent = agent

    @app.post("/api/session", response_model=SessionCreateResponse)
    async def create_session() -> SessionCreateResponse:
        sid = str(uuid.uuid4())
        state = SessionState(session_id=sid)
        store.save_session(state)
        return SessionCreateResponse(session_id=sid, state=state)

    @app.post("/api/transcribe", response_model=TranscribeResponse)
    async def transcribe_audio(file: UploadFile = File(...), session_id: str = "anon") -> TranscribeResponse:
        _check_rate_limit(f"stt:{session_id}", MAX_STT_CALLS_PER_HOUR)
        content = await file.read()
        if len(content) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Audio file exceeds 5 MB limit")
        if not content:
            return TranscribeResponse(transcript="")

        suffix = os.path.splitext(file.filename or "audio.webm")[1] or ".webm"
        # Order: NVIDIA Parakeet (word-boosted) -> Deepgram -> Groq Whisper -> local faster-whisper.
        provider = "nvidia-parakeet"
        transcript = await asyncio.to_thread(nvidia_speech.transcribe, content)
        if transcript is None:
            provider = "deepgram-nova-2"
            transcript = await _transcribe_bytes_deepgram(content, file.content_type or "audio/webm")
        if transcript is None:
            provider = "groq-whisper"
            transcript = await _transcribe_bytes_groq(content, file.filename or f"audio{suffix}")
        if transcript is None:
            provider = "local-faster-whisper"
            transcript = await asyncio.to_thread(_transcribe_bytes_local, content, suffix)
        logger.info("STT provider=%s chars=%d", provider, len(transcript))
        return TranscribeResponse(transcript=transcript, provider=provider)

    async def _synthesize_edge(text: str, voice_override: str | None = None) -> bytes | None:
        try:
            import edge_tts

            voice = voice_override or os.getenv("EDGE_TTS_VOICE", "en-IN-NeerjaNeural")
            comm = edge_tts.Communicate(text, voice=voice, rate="+4%")
            chunks: list[bytes] = []
            async for chunk in comm.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            return b"".join(chunks) or None
        except Exception as exc:
            logger.warning("Edge Neural TTS failed: %s", exc)
            return None

    @app.post("/api/tts")
    async def text_to_speech(req: TTSRequest) -> Response:
        import re

        clean_text = to_speech_text(req.text)
        if not clean_text:
            return Response(status_code=204)

        requested = (req.voice or "").strip()
        magpie_voice = requested.split(":", 1)[1] if requested.startswith("magpie:") else None
        edge_voice = requested.split(":", 1)[1] if requested.startswith("edge:") else None
        if magpie_voice and not MAGPIE_VOICE_RE.match(magpie_voice):
            raise HTTPException(status_code=400, detail="Unknown Magpie voice")
        if edge_voice and not EDGE_VOICE_RE.match(edge_voice):
            raise HTTPException(status_code=400, detail="Unknown edge-tts voice")

        async def magpie() -> tuple[bytes | None, str]:
            return await asyncio.to_thread(nvidia_speech.synthesize, clean_text, magpie_voice), "audio/wav"

        async def smallest() -> tuple[bytes | None, str]:
            return await _synthesize_smallest_ai(clean_text), "audio/wav"

        async def edge() -> tuple[bytes | None, str]:
            return await _synthesize_edge(clean_text, edge_voice), "audio/mpeg"

        # TTS_PROVIDER=edge (default): edge-tts Neerja (Indian English) -> NVIDIA Magpie -> Smallest AI.
        # TTS_PROVIDER=magpie: NVIDIA Magpie -> Smallest AI -> edge-tts Neerja.
        chain = [("nvidia-magpie", magpie), ("smallest-ai", smallest), ("edge-tts", edge)]
        if edge_voice or (not magpie_voice and os.getenv("TTS_PROVIDER", "edge").strip().lower() == "edge"):
            chain = [("edge-tts", edge), ("nvidia-magpie", magpie), ("smallest-ai", smallest)]
        for name, synth in chain:
            audio, media_type = await synth()
            if audio:
                return Response(content=audio, media_type=media_type, headers={"X-TTS-Provider": name})
        return Response(status_code=204)

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        _check_rate_limit(f"chat:{req.session_id}", MAX_CHAT_TURNS_PER_HOUR)
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session not found or expired")
        try:
            if orchestrator.openai is None and not orchestrator.llm_required:
                # Offline test mode only: no LLM configured, rule-based path.
                return await orchestrator.handle_turn(state, req.message)
            return await agent.handle_turn(state, req.message)
        except LLMUnavailableError as exc:
            # The turn was not applied (session state is only saved on success).
            retry_after = exc.retry_after
            raise HTTPException(
                status_code=503,
                detail={"code": exc.code, "message": exc.message, "retry_after": retry_after},
                headers={"Retry-After": str(max(1, math.ceil(retry_after)))} if retry_after is not None else None,
            ) from exc

    @app.post("/api/book", response_model=BookResponse)
    async def book_visit(req: BookRequest, background_tasks: BackgroundTasks) -> BookResponse:
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session not found or expired")
        matched_item = next((item for item in state.shortlist if item.listing_id == req.listing_id), None)
        if matched_item is None:
            raise HTTPException(
                status_code=400, detail="That home isn't on your shortlist anymore. Ask for a fresh shortlist first."
            )
        try:
            slot = datetime.fromisoformat(req.slot_iso)
        except ValueError:
            raise HTTPException(status_code=400, detail="Pick a valid date and time for the visit.") from None
        if slot.tzinfo is None:
            slot = slot.replace(tzinfo=IST)
        now = datetime.now(IST)
        if slot < now - timedelta(minutes=5):
            raise HTTPException(status_code=400, detail="That visit time has already passed. Pick a time in the future.")
        if slot > now + timedelta(days=MAX_BOOKING_DAYS_AHEAD):
            raise HTTPException(
                status_code=400, detail=f"Visits can be booked up to {MAX_BOOKING_DAYS_AHEAD} days ahead. Pick an earlier date."
            )
        if req.recipient_email and not EMAIL_RE.fullmatch(req.recipient_email.strip()):
            raise HTTPException(status_code=400, detail="That email address doesn't look right. Check it and try again.")

        code = orchestrator.generate_confirmation_code(req.session_id, req.listing_id, req.slot_iso)
        state.booking = Booking(listing_id=req.listing_id, slot_iso=req.slot_iso, confirmation_code=code)
        state.phase = SessionPhase.BOOKED
        store.save_session(state)
        store.save_booking(
            confirmation_code=code,
            session_id=req.session_id,
            listing_id=req.listing_id,
            society_name=matched_item.listing.society_name,
            neighborhood=matched_item.listing.neighborhood,
            slot_iso=req.slot_iso,
            status="pending",
        )

        dispatched = bool(req.recipient_email)
        if req.recipient_email:
            # Never store recipient_email in SessionState or logs
            cite_ids = [cid for item in state.shortlist for cid in item.rag_citations]
            citations = retriever.get_by_ids(list(dict.fromkeys(cite_ids)))
            background_tasks.add_task(send_shortlist_email, state, req.recipient_email, citations)

        return BookResponse(state=state, confirmation_code=code, email_dispatched=dispatched)

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            listings_loaded=len(orchestrator.listings),
            rag_chunks_loaded=len(retriever.chunks),
            mcp_tools=mcp.available_tools,
            llm_model=orchestrator.model if orchestrator.openai is not None else None,
            llm_required=orchestrator.llm_required,
            rag_mode=retriever.mode,
        )

    return app


app = create_app()
