"""Gemini-backed melody/hum identification service."""
from __future__ import annotations

import asyncio
import json
import re
import time

from app.config import settings
from app.utils.logger import setup_logger

if settings.hum_search_is_available():
    from google import genai
    from google.genai import errors, types

_logger = setup_logger(__name__)

# Circuit breaker: open after 3 consecutive failures, reset after 60 s.
_gemini_fail_count = 0
_gemini_open_until = 0.0

_OVERLOADED = 503

ALLOWED_MIME_TYPES: frozenset[str] = frozenset({
    "audio/wav",
    "audio/x-wav",
    "audio/mpeg",
    "audio/mp4",
    "audio/x-m4a",
    "audio/aac",
    "audio/opus",
    "audio/webm",
    "audio/ogg",
})

_PROMPT = (
    "You are a music identification expert specializing in melody recognition from humming and singing. "
    "Listen carefully to the melodic contour, note intervals, and rhythm in the attached audio clip. "
    "Identify the ONE song that best matches this specific melody. "
    "Be conservative: if the melody is unclear or ambiguous, return a low confidence score or not_found. "
    "Do NOT guess a famous song just because humming is present — only return high confidence "
    "when the melodic pattern is distinctive and unambiguous. "
    'Return ONLY a JSON object: {"artist": "string", "title": "string", "confidence": 0-100}. '
    'If you cannot confidently identify the song, return {"error": "not_found"}.'
)


class GeminiBusyError(Exception):
    """Google is overloaded; the message is meant for the user."""


def forget_failures() -> None:
    """Close the circuit breaker, because earlier failures may come from another key."""
    global _gemini_fail_count, _gemini_open_until  # pylint: disable=global-statement
    _gemini_fail_count = 0
    _gemini_open_until = 0.0


def base_mime(content_type: str) -> str:
    """Strip codec params: 'audio/webm;codecs=opus' → 'audio/webm'."""
    return content_type.split(";")[0].strip().lower()


def _parse_response(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(ln for ln in lines if not ln.startswith("```")).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r'\{[\s\S]*\}', text)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Cannot parse Gemini response as JSON: {text!r}")


def _call_gemini_sync(audio_bytes: bytes, mime_type: str) -> str:
    """Blocking Gemini call — run via asyncio.to_thread."""
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
    response = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=[audio_part, _PROMPT],
    )
    if response.text is None:
        raise ValueError("Gemini returned an empty response")
    return response.text


async def _call_gemini(audio_bytes: bytes, mime_type: str) -> str:
    """Call Gemini, and send the same recording again while Google is overloaded, which often takes only seconds."""
    retries = 0
    while True:
        try:
            return await asyncio.to_thread(_call_gemini_sync, audio_bytes, mime_type)
        except errors.ServerError as exc:
            if exc.code != _OVERLOADED:
                raise
            if retries >= settings.IDENTIFY_BUSY_RETRIES:
                raise GeminiBusyError("Google's service is busy right now. Try again in a minute.") from exc
        delay = settings.IDENTIFY_BUSY_DELAY_SEC * 2**retries
        retries += 1
        _logger.warning("ai_identify: overloaded retry=%s delay_sec=%s", retries, delay)
        await asyncio.sleep(delay)


async def identify_melody(audio_bytes: bytes, mime_type: str) -> dict:
    """
    Send audio inline to Gemini and return parsed identification result.
    Raises RuntimeError if GEMINI_API_KEY is not set or circuit is open, and GeminiBusyError if Google stays overloaded.
    Any Gemini SDK exception propagates to the caller (logged in the router).
    """
    global _gemini_fail_count, _gemini_open_until  # pylint: disable=global-statement

    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    if time.monotonic() < _gemini_open_until:
        raise RuntimeError("Hum to search failed several times. Try again in a minute.")

    try:
        raw_text = await _call_gemini(audio_bytes, mime_type)
        _gemini_fail_count = 0  # reset on success
    except Exception as exc:
        _gemini_fail_count += 1
        if _gemini_fail_count >= 3:
            _gemini_open_until = time.monotonic() + 60.0
            _logger.error(
                "Gemini circuit opened after %d failures; will retry in 60s", _gemini_fail_count
            )
        _logger.error("Gemini API call failed (%s): %s", type(exc).__name__, exc)
        raise

    _logger.info("Gemini raw response: %s", raw_text)
    result = _parse_response(raw_text)
    _logger.info("Gemini parsed result: %s", result)
    if "confidence" in result:
        result["confidence"] = int(result["confidence"])
    return result
