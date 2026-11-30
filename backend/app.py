"""FastAPI application entrypoint for The Property Scout."""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal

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
from backend.n8n_client import send_shortlist_email
from backend.orchestrator import PropertyScoutOrchestrator
from backend.rag_retriever import NeighborhoodRAG
from backend.storage import SQLiteStorage
from scripts.clean_listings import assert_no_pii

NEIGHBORHOOD_CENTERS: dict[str, tuple[float, float]] = {
    "Koramangala": (12.9352, 77.6245),
    "Indiranagar": (12.9784, 77.6408),
    "HSR Layout": (12.9116, 77.6389),
}


class OwnerListingCreate(BaseModel):
    neighborhood: Literal["Koramangala", "Indiranagar", "HSR Layout"]
    sub_locality: str = Field(min_length=2, max_length=80)
    society_name: str = Field(min_length=2, max_length=100)
    rent_inr: int = Field(ge=5000, le=500000)
    deposit_inr: int = Field(ge=0, le=2000000)
    bedrooms_bhk: int = Field(ge=1, le=6)
    sqft: int | None = Field(default=None, ge=200, le=10000)
    furnishing: Literal["Unfurnished", "Semi-Furnished", "Fully Furnished"] = "Semi-Furnished"
    amenities: list[str] = Field(default_factory=list)
    pet_friendly: bool = False


class OwnerListingToggle(BaseModel):
    is_active: bool


class OwnerBookingStatusUpdate(BaseModel):
    status: Literal["pending", "confirmed", "cancelled"]


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

logger = logging.getLogger("property_scout")

MAX_AUDIO_BYTES = 5 * 1024 * 1024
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


async def _dispatch_n8n_placeholder(session_id: str, confirmation_code: str, has_email: bool) -> None:
    """Placeholder async task until Phase 4 wires backend/n8n_client.py."""
    logger.info("n8n dispatch queued session_id=%s code=%s has_email=%s", session_id, confirmation_code, has_email)


def create_app(
    storage: SQLiteStorage | None = None,
    mcp_client: OpenStreetMapMCPClient | None = None,
    rag: NeighborhoodRAG | None = None,
) -> FastAPI:
    store = storage or SQLiteStorage()
    mcp = mcp_client or OpenStreetMapMCPClient(store)
    retriever = rag or NeighborhoodRAG()
    orchestrator = PropertyScoutOrchestrator(store, mcp, retriever)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        import asyncio

        await mcp.start()
        prewarm_task = asyncio.create_task(mcp.prewarm_listings(orchestrator.listings))
        yield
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
        transcript = await _transcribe_bytes_deepgram(content, file.content_type or "audio/webm")
        if transcript is None:
            transcript = await _transcribe_bytes_groq(content, file.filename or f"audio{suffix}")
        if transcript is None:
            transcript = await asyncio.to_thread(_transcribe_bytes_local, content, suffix)
        return TranscribeResponse(transcript=transcript)

    @app.post("/api/tts")
    async def text_to_speech(req: TTSRequest) -> Response:
        import re

        clean_text = re.sub(r"\[[^\]]+\]", "", req.text)
        clean_text = re.sub(r"[*#_`]", "", clean_text).strip()
        if not clean_text:
            return Response(status_code=204)

        wav_bytes = await _synthesize_smallest_ai(clean_text)
        if wav_bytes:
            return Response(content=wav_bytes, media_type="audio/wav")

        try:
            import edge_tts

            voice = os.getenv("EDGE_TTS_VOICE", "en-IN-NeerjaNeural")
            comm = edge_tts.Communicate(clean_text, voice=voice, rate="+4%")
            chunks: list[bytes] = []
            async for chunk in comm.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            if chunks:
                return Response(content=b"".join(chunks), media_type="audio/mpeg")
        except Exception as exc:
            logger.warning("Edge Neural TTS failed: %s", exc)

        return Response(status_code=204)

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        _check_rate_limit(f"chat:{req.session_id}", MAX_CHAT_TURNS_PER_HOUR)
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session not found or expired")
        return await orchestrator.handle_turn(state, req.message)

    @app.post("/api/book", response_model=BookResponse)
    async def book_visit(req: BookRequest, background_tasks: BackgroundTasks) -> BookResponse:
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session not found or expired")
        matched_item = next((item for item in state.shortlist if item.listing_id == req.listing_id), None)
        if matched_item is None:
            raise HTTPException(status_code=400, detail="Listing is not in active shortlist")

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

    @app.get("/api/owner/listings")
    async def get_owner_listings() -> dict[str, object]:
        owner_rows = {row["listing_id"]: row for row in store.list_owner_listings()}
        combined: list[dict[str, object]] = []
        seen: set[str] = set()
        for item in orchestrator.listings:
            lid = item.listing_id
            seen.add(lid)
            if lid in owner_rows:
                row = dict(owner_rows[lid])
                is_active = bool(row.pop("_is_active", row.get("is_active", True)))
                row["is_active"] = is_active
                combined.append(row)
            else:
                d = item.model_dump()
                d["is_active"] = True
                d["source"] = "scraped"
                combined.append(d)
        for lid, raw_row in owner_rows.items():
            if lid not in seen:
                row = dict(raw_row)
                is_active = bool(row.pop("_is_active", row.get("is_active", True)))
                row["is_active"] = is_active
                combined.append(row)
        return {"listings": combined, "total_active": len(orchestrator.listings), "max_listings": 15}

    @app.post("/api/owner/listings")
    async def create_owner_listing(req: OwnerListingCreate) -> dict[str, object]:
        if len(orchestrator.listings) >= 15:
            raise HTTPException(status_code=400, detail="Maximum 15 active listings allowed by scope")
        lat, lon = NEIGHBORHOOD_CENTERS[req.neighborhood]
        listing_id = f"owner-{uuid.uuid4().hex[:8]}"
        listing_dict: dict[str, object] = {
            "listing_id": listing_id,
            "source_pin_id": f"owner-portal-{listing_id}",
            "source_url": "owner-portal://direct",
            "availability_status": "available",
            "neighborhood": req.neighborhood,
            "sub_locality": req.sub_locality.strip(),
            "latitude": lat,
            "longitude": lon,
            "rent_inr": req.rent_inr,
            "deposit_inr": req.deposit_inr,
            "bedrooms_bhk": req.bedrooms_bhk,
            "sqft": req.sqft,
            "furnishing": req.furnishing,
            "society_name": req.society_name.strip(),
            "amenities": [a.strip() for a in req.amenities if a.strip()],
            "pet_friendly": req.pet_friendly,
            "scraped_at": datetime.now(timezone.utc).isoformat(),
            "pii_verified_clean": True,
        }
        try:
            assert_no_pii(listing_dict)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"PII check failed: {exc}") from exc
        store.save_owner_listing(listing_id, listing_dict, is_active=True)
        orchestrator.reload_listings()
        return {"listing": {**listing_dict, "is_active": True, "source": "owner"}, "total_active": len(orchestrator.listings)}

    @app.patch("/api/owner/listings/{listing_id}")
    async def toggle_owner_listing(listing_id: str, req: OwnerListingToggle) -> dict[str, object]:
        owner_rows = {row["listing_id"]: row for row in store.list_owner_listings()}
        base_match = next((l for l in orchestrator.listings if l.listing_id == listing_id), None)
        if listing_id in owner_rows:
            listing_dict = {
                k: v for k, v in owner_rows[listing_id].items() if k not in {"is_active", "_is_active", "source"}
            }
            currently_active = bool(owner_rows[listing_id].get("_is_active", owner_rows[listing_id].get("is_active", True)))
        elif base_match is not None:
            listing_dict = base_match.model_dump()
            currently_active = True
        else:
            raise HTTPException(status_code=404, detail="Listing not found")

        if req.is_active and not currently_active and len(orchestrator.listings) >= 15:
            raise HTTPException(status_code=400, detail="Maximum 15 active listings allowed by scope")

        listing_dict["availability_status"] = "available"
        store.save_owner_listing(listing_id, listing_dict, is_active=req.is_active)
        orchestrator.reload_listings()
        return {"listing": {**listing_dict, "is_active": req.is_active}, "total_active": len(orchestrator.listings)}

    @app.get("/api/owner/bookings")
    async def get_owner_bookings() -> dict[str, object]:
        return {"bookings": store.list_bookings()}

    @app.patch("/api/owner/bookings/{confirmation_code}")
    async def update_owner_booking(confirmation_code: str, req: OwnerBookingStatusUpdate) -> dict[str, object]:
        updated = store.update_booking_status(confirmation_code, req.status)
        if updated is None:
            raise HTTPException(status_code=404, detail="Booking not found")
        return {"booking": updated}

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            listings_loaded=len(orchestrator.listings),
            rag_chunks_loaded=len(retriever.chunks),
            mcp_tools=mcp.available_tools,
        )

    return app


app = create_app()
