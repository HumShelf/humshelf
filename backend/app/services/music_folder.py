"""Choice of the music folder in the desktop app."""

import os
import threading
from pathlib import Path
from typing import Callable, Optional

from sqlmodel import Session, col, func, select

from app import indexer
from app.config import settings
from app.models import SourceType, Track
from app.standalone import preferences
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

# Opens a folder dialog that starts in the given folder, and returns the choice or None.
FolderPicker = Callable[[str], Optional[str]]
_picker: Optional[FolderPicker] = None


class MusicFolderError(Exception):
    """The folder cannot be used; the message is meant for the user."""


def set_folder_picker(picker: Optional[FolderPicker]) -> None:
    """Register the folder dialog of the desktop window. Without a window, users type the path."""
    global _picker  # pylint: disable=global-statement
    _picker = picker


def is_fixed() -> bool:
    """True if the ``MUSIC_PATH`` environment variable sets the folder, so that it cannot be changed in the app."""
    return bool(os.environ.get("MUSIC_PATH"))


def describe(session: Session) -> dict:
    """Return the current folder and what the user can do with it."""
    own = indexer.own_library()
    songs = select(func.count()).where(Track.source_type == SourceType.local, col(Track.local_path).is_not(None))
    return {
        "path": settings.MUSIC_PATH,
        "own_path": str(own),
        "is_own": Path(settings.MUSIC_PATH) == own,
        "available": os.path.isdir(settings.MUSIC_PATH),
        "chosen": preferences.MUSIC_FOLDER in preferences.load(Path(settings.DATA_DIR)),
        "fixed": is_fixed(),
        "can_browse": _picker is not None,
        "scanning": indexer.is_scanning(),
        "songs": session.exec(songs).one(),
    }


def browse() -> Optional[str]:
    """Let the user pick a folder in a dialog on this computer. Blocks until it is closed."""
    if _picker is None:
        raise MusicFolderError("There is no folder window here. Type the path instead.")
    return _picker(settings.MUSIC_PATH)


def _checked(path: str) -> str:
    """Return the full path of a folder that can be read, or raise ``MusicFolderError``."""
    # Windows puts quotes around a path that is copied in the Explorer.
    text = path.strip().strip('"').strip()
    folder = Path(text).expanduser()
    if not text or not folder.is_absolute():
        raise MusicFolderError("Enter the full path of the folder, for example " + _example())
    folder = Path(os.path.abspath(folder))
    if folder.drive:
        folder = Path(folder.drive.upper() + str(folder)[len(folder.drive):])
    if not folder.is_dir():
        raise MusicFolderError("This folder does not exist")
    try:
        with os.scandir(folder):
            pass
    except OSError as exc:
        raise MusicFolderError("HumShelf is not allowed to read this folder") from exc
    return str(folder)


def _example() -> str:
    return r"D:\Music" if os.name == "nt" else "/home/me/Music"


def change(path: Optional[str]) -> None:
    """
    Use another music folder from now on, and read it in the background. No music file is touched.

    Args:
        path: The new folder, or None for the app's own one.

    Raises:
        MusicFolderError: If the folder cannot be used.
    """
    if is_fixed():
        raise MusicFolderError("The folder is set by the MUSIC_PATH environment variable")
    chosen = _checked(path) if path is not None else None
    try:
        preferences.save(Path(settings.DATA_DIR), **{preferences.MUSIC_FOLDER: chosen})
    except OSError as exc:
        raise MusicFolderError("The choice could not be saved") from exc
    # The watcher follows this setting, and a running scan of the former folder stops.
    settings.MUSIC_PATH = chosen or str(indexer.own_library())
    _logger.info("Music folder: %s", settings.MUSIC_PATH)
    threading.Thread(target=indexer.run_indexer, name="indexer", daemon=True).start()
