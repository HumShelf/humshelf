"""
Save YouTube tracks from the cache to MUSIC_PATH (Artist/Album/title.ext), with tags, cover art and
album_meta.json (who saved which track). Existing files in the library are never changed.

The audio is copied into a container that can hold tags, without transcoding: AAC becomes .m4a,
Opus becomes .opus and MP3 stays .mp3.

Artist and album folders are resolved case-insensitively so case-sensitive hosts
(e.g. Linux on Raspberry Pi) do not split the same act across ``Smokie`` vs ``SMOKIE``.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from mutagen.flac import Picture
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1  # pyright: ignore[reportPrivateImportUsage]
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from sqlmodel import Session, col, select

from app.config import settings
from app.db import engine
from app.models import Track
from app.services import cache_manager
from app.services.ytmusic import get_track_thumbnail
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

_META_VERSION = 1
_FFMPEG_TIMEOUT_SEC = 120
# Cached extension -> (library extension, ffmpeg container)
_LIBRARY_FORMATS: Dict[str, tuple[str, str]] = {
    ".mp3": (".mp3", "mp3"),
    ".aac": (".m4a", "mp4"),
    ".m4a": (".m4a", "mp4"),
    ".webm": (".opus", "ogg"),
}
_ALBUM_LOCKS: Dict[str, threading.Lock] = {}
_ALBUM_LOCKS_GUARD = threading.Lock()
_REMOTE_IMPORT_LOCKS: Dict[str, threading.Lock] = {}
_REMOTE_IMPORT_GUARD = threading.Lock()

_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class LibraryImportError(Exception):
    """A track could not be saved to the library; the message is meant for the user."""


@dataclass(frozen=True)
class _Tags:
    """Metadata written into a saved file."""

    title: str
    artist: str
    album: str
    cover: Optional[bytes] = None

    @property
    def cover_mime(self) -> str:
        """MIME type of the cover, read from its first bytes."""
        return "image/png" if self.cover and self.cover.startswith(b"\x89PNG") else "image/jpeg"


def _lock_for_remote(remote_id: str) -> threading.Lock:
    with _REMOTE_IMPORT_GUARD:
        if remote_id not in _REMOTE_IMPORT_LOCKS:
            _REMOTE_IMPORT_LOCKS[remote_id] = threading.Lock()
        return _REMOTE_IMPORT_LOCKS[remote_id]


def _lock_for_album_dir(album_dir: str) -> threading.Lock:
    with _ALBUM_LOCKS_GUARD:
        if album_dir not in _ALBUM_LOCKS:
            _ALBUM_LOCKS[album_dir] = threading.Lock()
        return _ALBUM_LOCKS[album_dir]


def sanitize_segment(name: Optional[str], max_len: int = 80) -> str:
    if not name or not str(name).strip():
        return "Unknown"
    s = str(name).strip()
    for c in '<>:"/\\|?*':
        s = s.replace(c, "_")
    s = re.sub(r"[\x00-\x1f]", "_", s)
    s = s.rstrip(". ")
    key = s.upper()
    if key in _WIN_RESERVED:
        s = f"_{s}"
    s = s[:max_len].rstrip(". ") or "Unknown"
    return s


def _resolve_library_subdir(parent: Path, segment: str) -> Path:
    """
    Pick a child directory under ``parent`` that matches ``segment`` case-insensitively,
    or ``parent / segment`` if none exists. Linux (e.g. Raspberry Pi ext4) treats
    ``Smokie`` and ``SMOKIE`` as different paths; this reuses the folder that is
    already on disk so imports stay under one artist/album tree.
    """
    if not segment:
        segment = "Unknown"
    key = segment.casefold()
    try:
        if parent.is_dir():
            for child in parent.iterdir():
                if child.is_dir() and child.name.casefold() == key:
                    if child.name != segment:
                        _logger.info(
                            "Library path: using existing %s (matched sanitized %r)",
                            child,
                            segment,
                        )
                    return child
    except OSError:
        _logger.warning(
            "Could not scan %s for case-insensitive directory match",
            parent,
            exc_info=True,
        )
    return parent / segment


def is_cache_file(file_path: str) -> bool:
    """True if the app itself stored the file in its cache. All other files belong to the user."""
    path = Path(os.path.abspath(file_path))
    return any(
        path.is_relative_to(os.path.abspath(folder)) for folder in (cache_manager.CACHE_DIR, cache_manager.TEMP_DIR)
    )


def _rel_to_music(dest_file: Path) -> str:
    root = Path(settings.MUSIC_PATH).resolve()
    try:
        return dest_file.resolve().relative_to(root).as_posix()
    except ValueError:
        return dest_file.name


def _album_cover(album_dir: Path, remote_id: str, thumb_url: Optional[str]) -> Optional[bytes]:
    """Return the cover of an album folder, downloading and storing it if there is none."""
    for name in ("album.png", "album.jpg"):
        path = album_dir / name
        if path.is_file() and path.stat().st_size > 1000:
            return path.read_bytes()
    if not settings.YOUTUBE_ENABLED:
        return None
    url = thumb_url or get_track_thumbnail(remote_id)
    if not url:
        return None
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        _logger.warning("library_import: no album art track=%s err=%s", remote_id, exc)
        return None
    cover = response.content
    if not cover.startswith((b"\x89PNG", b"\xff\xd8")):
        return None  # Players do not show WebP covers from tags.
    path = album_dir / ("album.png" if cover.startswith(b"\x89PNG") else "album.jpg")
    path.write_bytes(cover)
    _logger.info("Saved album art: %s", path)
    return cover


def _append_album_meta(
    album_dir: Path,
    entry: Dict[str, Any],
) -> None:
    meta_path = album_dir / "album_meta.json"
    lock = _lock_for_album_dir(str(album_dir.resolve()))
    with lock:
        data: Dict[str, Any] = {"version": _META_VERSION, "entries": []}
        if meta_path.exists():
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("entries"), list):
                    data = raw
                    data.setdefault("version", _META_VERSION)
            except (json.JSONDecodeError, OSError):
                _logger.warning("Replacing corrupt album_meta.json at %s", meta_path)

        entries: List[Dict[str, Any]] = list(data["entries"])
        tid = entry.get("track_id")
        uid = entry.get("saved_by_user_id")
        if tid and uid and any(
            e.get("track_id") == tid and e.get("saved_by_user_id") == uid for e in entries
        ):
            return
        entries.append(entry)
        data["entries"] = entries
        tmp = meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(meta_path)


def _remux_argv(source: Path, dest: Path, container: str) -> List[str]:
    """Build the ffmpeg command that copies audio into another container without transcoding."""
    argv = [
        settings.ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(source), "-vn", "-c:a", "copy",
    ]
    if container == "mp4":
        argv += ["-movflags", "+faststart"]
    return argv + ["-f", container, str(dest)]


def _remux(source: Path, dest: Path, container: str) -> None:
    """
    Copy the audio of a cached file into a library file.

    Raises:
        LibraryImportError: If ffmpeg is missing or fails.
    """
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        subprocess.run(
            _remux_argv(source, dest, container),
            check=True, capture_output=True, timeout=_FFMPEG_TIMEOUT_SEC, creationflags=flags,
        )
    except subprocess.CalledProcessError as exc:
        _logger.error("library_import: ffmpeg failed source=%s err=%s", source, exc.stderr.decode(errors="replace"))
        raise LibraryImportError("The audio file could not be converted") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        _logger.error("library_import: ffmpeg failed source=%s err=%s", source, exc)
        raise LibraryImportError("The audio file could not be converted") from exc


def _write_tags(path: Path, container: str, tags: _Tags) -> None:
    """Write title, artist, album and cover into a new library file."""
    if container == "mp3":
        mp3 = MP3(path, ID3=ID3)
        if mp3.tags is None:
            mp3.add_tags()
        assert mp3.tags is not None
        mp3.tags.setall("TIT2", [TIT2(encoding=3, text=tags.title)])
        mp3.tags.setall("TPE1", [TPE1(encoding=3, text=tags.artist)])
        mp3.tags.setall("TALB", [TALB(encoding=3, text=tags.album)])
        if tags.cover:
            mp3.tags.setall("APIC", [APIC(encoding=3, mime=tags.cover_mime, type=3, desc="Cover", data=tags.cover)])
        mp3.save(v2_version=3)
    elif container == "mp4":
        mp4 = MP4(path)
        if mp4.tags is None:
            mp4.add_tags()
        mp4["\xa9nam"], mp4["\xa9ART"], mp4["\xa9alb"] = [tags.title], [tags.artist], [tags.album]
        if tags.cover:
            image_format = MP4Cover.FORMAT_PNG if tags.cover_mime == "image/png" else MP4Cover.FORMAT_JPEG
            mp4["covr"] = [MP4Cover(tags.cover, imageformat=image_format)]
        mp4.save()
    else:
        opus = OggOpus(path)
        opus["title"], opus["artist"], opus["album"] = [tags.title], [tags.artist], [tags.album]
        if tags.cover:
            picture = Picture()
            picture.type, picture.mime, picture.data = 3, tags.cover_mime, tags.cover
            opus["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
        opus.save()


def is_in_library(track: Track) -> bool:
    """True if the track already has a file in the music library."""
    return bool(track.local_path and not is_cache_file(track.local_path) and os.path.isfile(track.local_path))


def cached_file(remote_id: str) -> Optional[Path]:
    """Return the cached audio of a YouTube video id, or None."""
    return cache_manager.find_artifact(cache_manager.CACHE_DIR, remote_id) or cache_manager.find_artifact(
        cache_manager.TEMP_DIR, remote_id
    )


def save_to_library(user_id: str, remote_id: str) -> Path:
    """
    Copy a cached YouTube track into the music library. Does nothing if it is already there.

    Args:
        user_id: Who saves the track; recorded in album_meta.json.
        remote_id: YouTube video id.

    Returns:
        The path of the library file.

    Raises:
        LibraryImportError: If the track cannot be saved.
    """
    with _lock_for_remote(remote_id), Session(engine) as session:
        track = session.exec(select(Track).where(col(Track.remote_id) == remote_id)).first()
        if track is None:
            raise LibraryImportError("Track not found")
        if is_in_library(track):
            return Path(str(track.local_path))
        source = cached_file(remote_id)
        if source is None:
            raise LibraryImportError("The track has not been downloaded yet")
        try:
            dest = _import_file(source, track, user_id)
        except LibraryImportError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught  # mutagen and disk errors
            _logger.exception("library_import: failed track=%s", remote_id)
            raise LibraryImportError(
                "The track could not be written to the music library; check its permissions and free space"
            ) from exc
        track.local_path = str(dest)
        track.is_cached = True
        session.add(track)
        session.commit()
        _logger.info("library_import: saved track=%s path=%s", remote_id, dest)

    for directory in (cache_manager.TEMP_DIR, cache_manager.CACHE_DIR):
        leftover = cache_manager.find_artifact(directory, remote_id)
        if leftover:
            try:
                leftover.unlink()
            except OSError:  # Being played right now; the size limit removes it later.
                _logger.debug("library_import: cached copy stays path=%s", leftover)
    return dest


def _import_file(source: Path, track: Track, user_id: str) -> Path:
    """Create the tagged library file for a track and return its path."""
    artist = track.artist or "Unknown Artist"
    album = track.album or "Unknown Album"
    title = track.title or "Unknown Title"
    extension, container = _LIBRARY_FORMATS[source.suffix.lower()]

    lib_root = Path(settings.MUSIC_PATH)
    lib_root.mkdir(parents=True, exist_ok=True)
    artist_dir = _resolve_library_subdir(lib_root, sanitize_segment(artist))
    album_dir = _resolve_library_subdir(artist_dir, sanitize_segment(album))
    album_dir.mkdir(parents=True, exist_ok=True)

    cover = _album_cover(album_dir, str(track.remote_id), track.thumbnail)
    # The watcher ignores this name, so the file is indexed only once it is complete.
    partial = album_dir / f".{uuid.uuid4().hex}.part"
    try:
        _remux(source, partial, container)
        _write_tags(partial, container, _Tags(title, artist, album, cover))
        with _lock_for_album_dir(str(album_dir)):
            base_name = sanitize_segment(title)
            dest = album_dir / f"{base_name}{extension}"
            number = 2
            while dest.exists():
                dest = album_dir / f"{base_name} ({number}){extension}"
                number += 1
            partial.rename(dest)
    finally:
        partial.unlink(missing_ok=True)

    _append_album_meta(
        album_dir,
        {
            "track_id": track.id,
            "remote_id": track.remote_id,
            "saved_by_user_id": user_id,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "library_rel_path": _rel_to_music(dest),
        },
    )
    return dest
