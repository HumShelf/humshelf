"""Turn YouTube on and off in the desktop app. On a server, the ``YOUTUBE_ENABLED`` setting decides."""

import threading
from pathlib import Path

from app.config import settings
from app.standalone import preferences
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)


class YoutubeSwitchError(Exception):
    """The setting cannot be changed; the message is meant for the user."""


def describe() -> dict:
    """Return the current setting, and whether the environment decides it."""
    return {"enabled": settings.YOUTUBE_ENABLED, "fixed": settings.youtube_is_fixed()}


def change(enabled: bool) -> None:
    """
    Store the choice and use it immediately.

    Raises:
        YoutubeSwitchError: If the choice cannot be changed or stored.
    """
    if not settings.youtube_is_available():
        raise YoutubeSwitchError("This version of HumShelf plays only your own music")
    if settings.youtube_is_fixed():
        raise YoutubeSwitchError("This is set by the YOUTUBE_ENABLED environment variable")
    try:
        preferences.save(Path(settings.DATA_DIR), **{preferences.YOUTUBE: enabled})
    except OSError as exc:
        raise YoutubeSwitchError("The choice could not be saved") from exc
    settings.YOUTUBE_ENABLED = enabled
    _logger.info("YouTube: %s", "on" if enabled else "off")
    if enabled:
        # Not part of every build. Skipped at the start while YouTube was off.
        from app.standalone.ytdlp_updater import prepare_ytdlp

        threading.Thread(target=prepare_ytdlp, args=(settings.DATA_DIR,), name="yt-dlp", daemon=True).start()
