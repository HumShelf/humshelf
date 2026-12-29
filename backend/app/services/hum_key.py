"""The Google Gemini key for hum to search, entered in the desktop app. On a server, ``GEMINI_API_KEY`` sets it."""

import os
from pathlib import Path
from typing import Optional

from app.config import GEMINI_KEY_FILE, settings
from app.services import ai_identify
from app.utils.logger import setup_logger

if settings.hum_search_is_available():
    from google import genai
    from google.genai import errors, types

_logger = setup_logger(__name__)

_CHECK_TIMEOUT_MS = 15_000
_NOT_ACCEPTED = "Google does not accept this key. Copy it again, without anything before or after it."


class HumKeyError(Exception):
    """The key cannot be used; the message is meant for the user."""


def describe() -> dict:
    """Return whether there is a key, and whether the environment sets it. The key itself is never returned."""
    return {"configured": bool(settings.GEMINI_API_KEY), "fixed": settings.gemini_key_is_fixed()}


def change(key: Optional[str]) -> None:
    """
    Check and store a key and use it immediately, or remove it.

    Args:
        key: The new key, or None to remove the current one.

    Raises:
        HumKeyError: If the key is wrong or cannot be stored.
    """
    if not settings.hum_search_is_available():
        raise HumKeyError("This version of HumShelf has no hum to search")
    if settings.gemini_key_is_fixed():
        raise HumKeyError("This is set by the GEMINI_API_KEY environment variable")
    file = Path(settings.DATA_DIR) / GEMINI_KEY_FILE
    value = (key or "").strip().strip('"')
    if key is not None:
        _check(value)
    try:
        if value:
            _write_private(file, value)
        else:
            file.unlink(missing_ok=True)
    except OSError as exc:
        raise HumKeyError("The key could not be saved") from exc
    settings.GEMINI_API_KEY = value or None
    ai_identify.forget_failures()
    _logger.info("Hum to search key: %s", "stored" if value else "removed")


def _write_private(file: Path, value: str) -> None:
    """Write a file that other users of this computer cannot read."""
    partial = file.with_suffix(".tmp")
    partial.unlink(missing_ok=True)
    with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as output:
        output.write(value)
    partial.replace(file)


def _check(key: str) -> None:
    """Ask Google about the model, which costs nothing, to find a mistyped key now and not while humming."""
    if not key or not key.isascii() or any(char.isspace() for char in key):
        raise HumKeyError(_NOT_ACCEPTED)
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=_CHECK_TIMEOUT_MS))
        client.models.get(model=settings.GEMINI_MODEL)
    except errors.ClientError as exc:
        # Only the code, because the text of the error may contain the key.
        _logger.warning("Hum to search key refused: code=%s", exc.code)
        if exc.code in (400, 401, 403):
            raise HumKeyError(_NOT_ACCEPTED) from exc
        raise HumKeyError(f"Google answered with error {exc.code}. Try again later.") from exc
    except Exception as exc:  # pylint: disable=broad-exception-caught  # many kinds of network errors
        _logger.warning("Hum to search key not checked: %s", type(exc).__name__)
        raise HumKeyError("Google could not be reached to check the key. Is this computer online?") from exc
