"""Audio cache on disk: finding files, size limits and promotion to the persistent cache."""

import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from sqlmodel import Session, col, select

from app.config import settings
from app.db import engine
from app.models import Track
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

CACHE_DIR = Path(settings.CACHE_DIR)
TEMP_DIR = Path(settings.TEMP_DIR)

# Cached files are named <video id><extension>. .mp3 comes from the transcode fallback.
CACHE_EXTENSIONS: tuple[str, ...] = (".mp3", ".webm", ".aac", ".m4a")

_BYTES_PER_GB = 1024**3
_cleanup_lock = threading.Lock()


def find_artifact(directory: Path, track_id: str) -> Optional[Path]:
    """Return the cached file of a YouTube video id in a directory, or None."""
    for ext in CACHE_EXTENSIONS:
        candidate = directory / f"{track_id}{ext}"
        if candidate.exists():
            return candidate
    return None


def mark_used(path: str) -> None:
    """
    Record that a cached file was played, so that the cleanup removes it last.

    Many systems do not record access times (``noatime``), so the modification time is used.
    """
    try:
        os.utime(path, None)
    except OSError:
        _logger.debug("cache: could not touch path=%s", path)


def enforce_cache_limits() -> None:
    """Remove the least recently played files until both caches are within their size limits."""
    with _cleanup_lock:
        for directory, limit_gb in (
            (CACHE_DIR, settings.CACHE_MAX_SIZE_GB),
            (TEMP_DIR, settings.TEMP_MAX_SIZE_GB),
        ):
            if limit_gb > 0:
                _shrink(directory, int(limit_gb * _BYTES_PER_GB))


def _shrink(directory: Path, limit_bytes: int) -> None:
    """Delete the oldest cached files in a directory until it fits the limit."""
    files: list[tuple[float, int, Path]] = []
    try:
        for path in directory.iterdir():
            if path.suffix in CACHE_EXTENSIONS:
                stat = path.stat()
                files.append((stat.st_mtime, stat.st_size, path))
    except OSError as exc:
        _logger.debug("cache: cannot list dir=%s err=%s", directory, exc)
        return

    total = sum(size for _, size, _ in files)
    if total <= limit_bytes:
        return
    removed: list[Path] = []
    # The newest file always stays: it was just played or downloaded.
    for _, size, path in sorted(files)[:-1]:
        if total <= limit_bytes:
            break
        try:
            path.unlink()
        except OSError as exc:  # On Windows a file that is being played cannot be deleted.
            _logger.info("cache: could not remove path=%s err=%s", path, exc)
            continue
        total -= size
        removed.append(path)
    _forget(removed)
    _logger.info("cache: cleaned dir=%s removed=%d bytes_left=%d", directory, len(removed), total)


def _forget(paths: list[Path]) -> None:
    """Clear the cached state of tracks whose files were removed."""
    if not paths:
        return
    names = {str(path) for path in paths}
    with Session(engine) as session:
        statement = select(Track).where(col(Track.remote_id).in_([path.stem for path in paths]))
        for track in session.exec(statement).all():
            if track.local_path in names:
                track.is_cached = False
                track.local_path = None
                session.add(track)
        session.commit()


def promote_track_to_cache(track_id: str) -> None:
    """
    Move a popular track from the temporary to the persistent cache.

    Args:
        track_id: YouTube video id.
    """
    persistent = find_artifact(CACHE_DIR, track_id)
    if persistent is not None:
        mark_used(str(persistent))
        return
    temp_path = find_artifact(TEMP_DIR, track_id)
    if temp_path is None:
        _logger.info("cache: nothing to promote track=%s", track_id)
        return

    target = CACHE_DIR / temp_path.name
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # The caches are usually on different disks: copy under another name, so that a
        # half-copied file is never played.
        partial = target.with_name(f"{target.name}.download")
        shutil.copyfile(temp_path, partial)
        partial.replace(target)
        with Session(engine) as session:
            track = session.exec(select(Track).where(Track.remote_id == track_id)).first()
            if track:
                track.is_cached = True
                track.local_path = str(target)
                session.add(track)
                session.commit()
        temp_path.unlink(missing_ok=True)
        _logger.info("cache: promoted track=%s path=%s", track_id, target)
    except OSError:
        _logger.exception("cache: promotion failed track=%s", track_id)
    enforce_cache_limits()
