import os
import re
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import mutagen
from mutagen.id3 import ID3
from mutagen.mp3 import MP3
from sqlmodel import Session, col, func, or_, select

from app.config import settings
from app.db import engine
from app.models import SourceType, Track
from app.services.covers import find_cover, update_cover
from app.standalone import app_dirs
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

# Formats that browsers can play, so files never need transcoding.
AUDIO_EXTENSIONS = frozenset({".mp3", ".flac", ".m4a", ".ogg", ".oga", ".opus"})
# Folders with these names are the library itself, not an artist or album.
_LIBRARY_FOLDER_NAMES = frozenset({"library", "e-music", "music"})
# Held during a scan of the library, so that only one runs at a time.
_scan_lock = threading.Lock()


def is_audio_file(path: Path) -> bool:
    """True if the file name belongs to a format the library supports."""
    # macOS stores metadata of "song.mp3" on network drives as "._song.mp3".
    return path.suffix.lower() in AUDIO_EXTENSIONS and not path.name.startswith("._")


def _skip_transient_storage_path(file_path: Path) -> bool:
    """
    True if the file lives under disk cache or temp download dirs.

    Those folders hold transcoded YouTube files; indexing them produces junk rows
    (artist = folder name ``temp_cache``, title = video id).
    """
    roots: list[Path] = []
    for raw in (settings.CACHE_DIR, settings.TEMP_DIR):
        p = Path(raw)
        try:
            roots.append(p.resolve(strict=False))
        except OSError:
            roots.append(p)
    try:
        f = file_path.resolve(strict=False)
    except OSError:
        f = file_path
    for root in roots:
        try:
            if f == root or f.is_relative_to(root):
                return True
        except ValueError:
            continue
    return False


# Latin-1 view of the CP1251 letters: А-я, and the Russian, Ukrainian and Belarusian extras.
_CP1251_CORE = "\u00c0-\u00ff"
_CP1251_LETTERS = _CP1251_CORE + "\u00a1\u00a2\u00a5\u00a8\u00aa\u00af\u00b2\u00b3\u00b4\u00b8\u00ba\u00bf"
# A word made only of such letters, or three in a row. Western names have single accents between ASCII letters.
_CP1251_MOJIBAKE = re.compile(
    rf"(?<![A-Za-z{_CP1251_LETTERS}])[{_CP1251_LETTERS}]*[{_CP1251_CORE}]{{2}}[{_CP1251_LETTERS}]*"
    rf"(?![A-Za-z{_CP1251_LETTERS}])"
    rf"|[{_CP1251_CORE}]{{3}}"
)
_MIXED_SCRIPT_WORD = re.compile(r"[A-Za-z][\u0400-\u04ff]|[\u0400-\u04ff][A-Za-z]")
_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC_RUN = re.compile(r"[\u0400-\u04ff]+")


def _tag_text_garbled(val: Optional[str]) -> bool:
    """
    True if metadata should be discarded in favor of folder / re-decode heuristics.
    Catches ID3 decode failures (U+FFFD), all-placeholder artist strings, etc.
    """
    if val is None:
        return True
    s = str(val).strip()
    if not s:
        return True
    if "\ufffd" in s:
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and all(c == "?" for c in letters):
        return True
    if len(s) >= 4 and s.count("?") >= len(s) * 0.5:
        return True
    return False


def _decode_id3_text(val: str) -> str:
    """
    Recover text that was stored as UTF-8 or CP1251 but labeled Latin-1 in the ID3 tag.

    Real Latin-1 names such as "Björk" are returned unchanged.

    Args:
        val: Tag text as decoded by mutagen.

    Returns:
        The repaired text, or `val` if it does not look wrongly decoded.
    """
    try:
        raw = val.encode("latin-1")
    except UnicodeEncodeError:
        return val
    # Accented Latin-1 text is practically never valid UTF-8, so a successful decode is reliable.
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if _CP1251_MOJIBAKE.search(val):
        try:
            return raw.decode("cp1251")
        except UnicodeDecodeError:
            pass
    return val


def _looks_like_damaged_latin(value: Optional[str]) -> bool:
    """
    True if Latin text contains stray Cyrillic letters, as in "Bjцrk" or "Mon Mec А Moi" (Cyrillic "А").

    Versions before 2.9.37 stored accented Latin names this way, so such rows are read from the file again.
    """
    if not value or not _LATIN.search(value):
        return False
    if _MIXED_SCRIPT_WORD.search(value):
        return True
    runs = _CYRILLIC_RUN.findall(value)
    return bool(runs) and all(len(run) == 1 for run in runs)


@dataclass(frozen=True)
class _FileTags:
    """Metadata read from an audio file."""

    title: Optional[str]
    artist: Optional[str]
    album: Optional[str]
    duration: Optional[int]


def _read_tags(file_path: Path) -> _FileTags:
    """
    Read the metadata of an audio file.

    Raises:
        ValueError: If the content is not audio that mutagen knows.
    """
    if file_path.suffix.lower() == ".mp3":
        audio = MP3(file_path, ID3=ID3)
        names = (("TIT2",), ("TPE1", "TPE2"), ("TALB",))
        decode = _decode_id3_text
    else:
        # Tags of these formats are UTF-8 by specification and need no repair.
        audio = mutagen.File(file_path, easy=True)
        if audio is None:
            raise ValueError(f"Unknown audio format: {file_path.name}")
        names = (("title",), ("artist", "albumartist"), ("album",))
        decode = str

    def first(keys: tuple[str, ...]) -> Optional[str]:
        for key in keys:
            values = audio.get(key)
            if values and str(values[0]).strip():
                return decode(str(values[0]))
        return None

    duration = int(audio.info.length) if audio.info else None
    return _FileTags(first(names[0]), first(names[1]), first(names[2]), duration)


def _needs_reading(track: Track) -> bool:
    """True if the stored metadata is missing or damaged and should be read from the file again."""
    for value in (track.title, track.artist, track.album):
        if value is None or _tag_text_garbled(str(value)) or _looks_like_damaged_latin(value):
            return True
    return False


def _describe(file_path: Path, tags: _FileTags) -> _FileTags:
    """Fill missing or garbled tags from the file and folder names (Artist/Album/Title.ext)."""

    def usable(value: Optional[str]) -> Optional[str]:
        return None if not value or _tag_text_garbled(value) else value

    def folder(path: Path) -> Optional[str]:
        return None if path.name.lower() in _LIBRARY_FOLDER_NAMES else path.name

    parent = file_path.parent
    return _FileTags(
        title=usable(tags.title) or file_path.stem,
        artist=usable(tags.artist) or folder(parent.parent) or folder(parent) or "Unknown Artist",
        album=usable(tags.album) or folder(parent) or "Unknown Album",
        duration=tags.duration,
    )


def _find_lost_track(session: Session, tags: _FileTags) -> Optional[Track]:
    """
    Find the entry of a library track whose file had disappeared and is now back or moved.

    Reusing it keeps the track in playlists and likes.
    """
    return session.exec(
        select(Track).where(
            Track.source_type == SourceType.local,
            col(Track.local_path).is_(None),
            Track.title == tags.title,
            Track.artist == tags.artist,
            Track.album == tags.album,
            Track.duration == tags.duration,
        )
    ).first()


def scan_file(file_path: Path, session: Session) -> bool:
    """
    Read the metadata of an audio file and add it to the database. The file is never changed.

    Args:
        file_path: Absolute path to the audio file.
        session: Active database session.

    Returns:
        False if the file could not be read or saved, True if it was indexed or needs no indexing.
    """
    try:
        if not is_audio_file(file_path) or _skip_transient_storage_path(file_path):
            return True
        track = session.exec(select(Track).where(Track.local_path == str(file_path))).first()
        if track and not _needs_reading(track):
            if update_cover(track):
                session.add(track)
                session.commit()
            return True

        tags = _describe(file_path, _read_tags(file_path))
        track = track or _find_lost_track(session, tags)
        action = "Updated" if track else "Indexed new"
        if track is None:
            track = Track(id=str(uuid.uuid4()), title="", source_type=SourceType.local)
        track.title = str(tags.title)
        track.artist = tags.artist
        track.album = tags.album
        track.duration = tags.duration
        track.local_path = str(file_path)
        track.is_cached = True
        track.cover = find_cover(file_path)
        session.add(track)
        session.commit()
        _logger.info("%s track: %s - %s", action, tags.artist, tags.title)
        return True
    except Exception:  # pylint: disable=broad-exception-caught  # one bad file must not stop the scan
        # Without this, every later file in the same scan fails too.
        session.rollback()
        _logger.exception("Error indexing file: %s", file_path)
        return False


def move_file(old_path: Path, new_path: Path, session: Session) -> bool:
    """
    Follow a file that was moved or renamed, so its track keeps its likes and playlists.

    Returns:
        True if the track was found.
    """
    track = session.exec(select(Track).where(Track.local_path == str(old_path))).first()
    if track is None:
        return False
    track.local_path = str(new_path)
    session.add(track)
    session.commit()
    _logger.info("Track moved: %s", new_path)
    return True


def forget_missing_files(removed: Path, session: Session) -> int:
    """
    Mark tracks as unavailable after a file or folder was deleted.

    The entries stay, so playlists and likes work again when the files return.

    Args:
        removed: The deleted file or folder.
        session: Active database session.

    Returns:
        The number of tracks that lost their file.
    """
    prefix = str(removed)
    candidates = session.exec(
        select(Track).where(
            or_(Track.local_path == prefix, col(Track.local_path).startswith(prefix + os.sep, autoescape=True))
        )
    ).all()
    missing = [track for track in candidates if not os.path.exists(str(track.local_path))]
    for track in missing:
        track.local_path = None
        track.is_cached = False
        session.add(track)
    session.commit()
    return len(missing)


def own_library() -> Path:
    """Return the desktop app's own library folder, for users without a music folder."""
    return app_dirs.own_library(Path(settings.DATA_DIR))


def hide_other_folders(session: Session) -> int:
    """
    Hide local tracks that are neither in the current music folder nor in the app's own one.

    The entries stay, so likes and playlists work again when the user returns to that folder.

    Returns:
        The number of tracks that were hidden.
    """
    folders = (Path(settings.MUSIC_PATH), own_library())
    tracks = session.exec(
        select(Track).where(Track.source_type == SourceType.local, col(Track.local_path).is_not(None))
    ).all()
    hidden = [t for t in tracks if not any(Path(str(t.local_path)).is_relative_to(folder) for folder in folders)]
    for track in hidden:
        track.local_path = None
        track.is_cached = False
        session.add(track)
    session.commit()
    return len(hidden)


def is_scanning() -> bool:
    """True while the library is being read."""
    return _scan_lock.locked()


def scan_library(library_path: str, keep_going: Callable[[], bool] = lambda: True) -> None:
    """
    Recursively scan a directory for audio files and index them.

    Args:
        library_path: Path to the music library directory.
        keep_going: Asked before each file; the scan stops when it returns False.
    """
    library_dir = Path(library_path)
    if not library_dir.exists():
        _logger.error("Library path does not exist: %s", library_path)
        return

    _logger.info("Starting library scan at %s", library_path)

    with Session(engine) as session:
        for file_path in library_dir.rglob("*"):
            if not keep_going():
                _logger.info("Library scan stopped, because the music folder has changed")
                return
            if is_audio_file(file_path):
                scan_file(file_path, session)
    _logger.info("Library scan complete")


def count_songs(session: Session) -> int:
    """Return the number of songs whose file is available."""
    songs = select(func.count()).where(Track.source_type == SourceType.local, col(Track.local_path).is_not(None))
    return session.exec(songs).one()


def _forget_deleted_songs(folder: Path) -> None:
    """Mark tracks whose file is gone, before a scan finds the files that were only moved."""
    # An empty folder is most likely a drive that is not connected.
    if not folder.is_dir() or not any(folder.iterdir()):
        return
    with Session(engine) as session:
        count = forget_missing_files(folder, session)
    if count:
        _logger.info("Files deleted from the library: %d", count)


def rescan() -> None:
    """
    Read the music folder again: find new, moved and deleted files.

    The watcher does this by itself, but network drives and Docker on Windows or macOS do not report changes.
    """
    run_indexer(forget_deleted=True)


def run_indexer(forget_deleted: bool = False) -> None:
    """
    Read the music folder. In the desktop app, tracks of folders that were used before are hidden first.

    Args:
        forget_deleted: Also mark songs whose file is gone. At startup, ``repair_stale_tracks`` does that.
    """
    with _scan_lock:
        folder = settings.MUSIC_PATH
        if settings.is_standalone():
            with Session(engine) as session:
                hidden = hide_other_folders(session)
            if hidden:
                _logger.info("Tracks in other folders hidden: %d", hidden)
        if forget_deleted:
            _forget_deleted_songs(Path(folder))
        scan_library(folder, lambda: settings.MUSIC_PATH == folder)
