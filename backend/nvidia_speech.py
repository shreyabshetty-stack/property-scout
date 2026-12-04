"""NVIDIA hosted speech (build.nvidia.com) over Riva gRPC: Parakeet ASR with word boosting, Magpie TTS.

Both use NVIDIA_API_KEY and the function IDs from each model's "Try API" page. Calls are
blocking gRPC, so callers run them in a worker thread (asyncio.to_thread).
"""

from __future__ import annotations

import io
import logging
import os
import wave

logger = logging.getLogger("property_scout.speech")

SERVER = os.getenv("NVIDIA_SPEECH_SERVER", "grpc.nvcf.nvidia.com:443")
ASR_FUNCTION_ID = os.getenv("NVIDIA_ASR_FUNCTION_ID", "2b940e91-a70e-4483-a958-d50408b96589")  # parakeet-tdt-0.6b
TTS_FUNCTION_ID = os.getenv("NVIDIA_TTS_FUNCTION_ID", "877104f7-e885-42b9-8de8-f6e4c6303969")  # magpie-tts-multilingual
# The hosted Parakeet model serves European locales only (en-US is rejected); en-GB handles Indian English well.
ASR_LANGUAGE = os.getenv("NVIDIA_ASR_LANGUAGE", "en-GB")
# Boost local place names. Scores above ~4 made Parakeet invent repeated words in testing.
ASR_BOOST_WORDS = [
    w.strip()
    for w in os.getenv("NVIDIA_ASR_BOOST_WORDS", "Koramangala,Indiranagar,HSR,HSR Layout,BHK").split(",")
    if w.strip()
]
ASR_BOOST_SCORE = float(os.getenv("NVIDIA_ASR_BOOST_SCORE", "3"))
TTS_VOICE = os.getenv("NVIDIA_TTS_VOICE", "Magpie-Multilingual.EN-US.Aria")
TTS_SAMPLE_RATE = int(os.getenv("NVIDIA_TTS_SAMPLE_RATE", "44100"))
ASR_SAMPLE_RATE = 16000

_asr_service = None
_tts_service = None


def _api_key() -> str:
    return os.getenv("NVIDIA_API_KEY", "").strip()


def is_configured() -> bool:
    return bool(_api_key())


def _auth(function_id: str):
    import riva.client

    return riva.client.Auth(
        uri=SERVER,
        use_ssl=True,
        metadata_args=[["function-id", function_id], ["authorization", f"Bearer {_api_key()}"]],
    )


def _tts_language(voice: str) -> str:
    """'Magpie-Multilingual.EN-US.Aria' -> 'en-US'."""
    parts = voice.split(".")
    if len(parts) >= 2 and "-" in parts[1]:
        lang, region = parts[1].split("-", 1)
        return f"{lang.lower()}-{region.upper()}"
    return "en-US"


def decode_to_pcm16(audio_bytes: bytes, rate: int = ASR_SAMPLE_RATE) -> bytes:
    """Decode any browser recording (webm/opus, ogg, wav, mp3) to mono 16-bit PCM."""
    import av

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=rate)
    chunks: list[bytes] = []
    with av.open(io.BytesIO(audio_bytes), mode="r") as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().tobytes())
    for out in resampler.resample(None):
        chunks.append(out.to_ndarray().tobytes())
    return b"".join(chunks)


def transcribe(audio_bytes: bytes) -> str | None:
    """Parakeet offline ASR. Returns None when not configured or on failure (caller falls back)."""
    global _asr_service
    if not is_configured():
        return None
    import riva.client

    try:
        pcm = decode_to_pcm16(audio_bytes)
    except Exception as exc:
        logger.warning("Could not decode audio for Parakeet: %s", type(exc).__name__)
        return None
    if not pcm:
        return ""

    config = riva.client.RecognitionConfig(
        encoding=riva.client.AudioEncoding.LINEAR_PCM,
        sample_rate_hertz=ASR_SAMPLE_RATE,
        audio_channel_count=1,
        language_code=ASR_LANGUAGE,
        max_alternatives=1,
        enable_automatic_punctuation=True,
    )
    if ASR_BOOST_WORDS and ASR_BOOST_SCORE > 0:
        riva.client.add_word_boosting_to_config(config, ASR_BOOST_WORDS, ASR_BOOST_SCORE)

    # The hosted function sometimes needs a moment to attach a worker on the first call.
    for attempt in range(2):
        try:
            if _asr_service is None:
                _asr_service = riva.client.ASRService(_auth(ASR_FUNCTION_ID))
            resp = _asr_service.offline_recognize(pcm, config)
            return " ".join(r.alternatives[0].transcript.strip() for r in resp.results if r.alternatives).strip()
        except Exception as exc:
            logger.warning("Parakeet ASR failed (attempt %d): %s", attempt + 1, _grpc_detail(exc))
            _asr_service = None
    return None


def synthesize(text: str, voice: str | None = None) -> bytes | None:
    """Magpie TTS to a WAV file. Returns None when not configured or on failure (caller falls back)."""
    global _tts_service
    if not is_configured() or not text.strip():
        return None
    import riva.client

    voice_name = voice or TTS_VOICE

    for attempt in range(2):
        try:
            if _tts_service is None:
                _tts_service = riva.client.SpeechSynthesisService(_auth(TTS_FUNCTION_ID))
            resp = _tts_service.synthesize(
                text,
                voice_name=voice_name,
                language_code=_tts_language(voice_name),
                sample_rate_hz=TTS_SAMPLE_RATE,
                encoding=riva.client.AudioEncoding.LINEAR_PCM,
            )
            if not resp.audio:
                return None
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(TTS_SAMPLE_RATE)
                wav.writeframes(resp.audio)
            return buf.getvalue()
        except Exception as exc:
            logger.warning("Magpie TTS failed (attempt %d): %s", attempt + 1, _grpc_detail(exc))
            _tts_service = None
    return None


def _grpc_detail(exc: Exception) -> str:
    details = getattr(exc, "details", None)
    if callable(details):
        try:
            return f"{type(exc).__name__}: {details()}"[:200]
        except Exception:
            pass
    return f"{type(exc).__name__}: {str(exc)[:200]}"
