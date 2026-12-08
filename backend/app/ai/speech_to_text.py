"""Server-side speech-to-text through an OpenAI-compatible /audio/transcriptions endpoint.

Not configured (STT_URL / STT_API_KEY empty) -> status says so and the browser falls back to its own recogniser.
Kannada accuracy is a property of the provider you choose; it is NOT verified by this code. Audio is sent to the provider, transcribed
and discarded: raw audio is never stored here, only the text the farmer confirms by sending it."""
from __future__ import annotations

from typing import Optional

import httpx

from ..config import settings

ALLOWED = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/mp3": "mp3", "audio/x-m4a": "m4a"}


class STTError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def configured() -> bool:
    return bool(settings.stt_url and settings.stt_api_key)


def status() -> dict:
    return {"configured": configured(), "model": settings.stt_model if configured() else None, "max_mb": settings.stt_max_mb,
            "kannada_verified": False,
            "note": "Kannada accuracy depends on the speech provider and has not been verified by AgriAgent. Check the text before sending."}


def _client() -> httpx.Client:
    return httpx.Client(timeout=settings.stt_timeout)


def base_mime(m: Optional[str]) -> str:
    return (m or "").split(";")[0].strip().lower()


def transcribe(data: bytes, mime: str, lang: str) -> dict:
    if not configured():
        raise STTError("not_configured", "Server speech recognition is not configured.")
    mt = base_mime(mime)
    if mt not in ALLOWED:
        raise STTError("bad_type", "Unsupported audio type.")
    if not data or len(data) < 800:
        raise STTError("too_short", "The recording is too short.")
    if len(data) > settings.stt_max_mb * 1024 * 1024:
        raise STTError("too_large", f"The recording is larger than {settings.stt_max_mb} MB.")
    form = {"model": settings.stt_model, "response_format": "json"}
    if lang in ("en", "kn"):
        form["language"] = lang
    try:
        with _client() as c:
            r = c.post(settings.stt_url, headers={"Authorization": f"Bearer {settings.stt_api_key}"}, data=form,
                       files={"file": (f"speech.{ALLOWED[mt]}", data, mt)})
        if r.status_code >= 400:
            raise STTError("provider_error", f"The speech service returned HTTP {r.status_code}.")
        text = (r.json().get("text") or "").strip()
    except STTError:
        raise
    except httpx.TimeoutException:
        raise STTError("timeout", "The speech service took too long.")
    except Exception:
        raise STTError("provider_error", "The speech service could not be reached.")
    if not text:
        raise STTError("no_speech", "No speech was recognised.")
    return {"text": text[:500], "language": lang}
