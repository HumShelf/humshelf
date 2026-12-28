"""Covers of the user's own files: read from the file or its folder, and stored in a small size in the cache."""

import base64
import hashlib
import io
import os
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Optional

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4
from PIL import Image

from app.config import settings
from app.models import Track
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

# Stored for a track whose file and folder have no cover, unlike None: not looked for yet.
NO_COVER = ""
# Pictures next to the music, best first.
_FOLDER_NAMES = ("cover", "folder", "front", "album", "albumart")
_FOLDER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
_FRONT_COVER = 3  # Picture type in ID3, FLAC and Ogg
# Pillow reads many rare formats that no cover needs. Fewer decoders mean fewer ways to attack the app.
_PICTURE_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
_SIZE_PX = 600
_JPEG_QUALITY = 85
# Larger pictures need too much memory on a Raspberry Pi.
_MAX_BYTES = 30 * 1024 * 1024
_MAX_PIXELS = 50_000_000


def _covers_dir() -> Path:
    return Path(settings.CACHE_DIR) / "covers"


def cover_file(key: str) -> Path:
    """Return where the small version of a cover is stored."""
    return _covers_dir() / f"{key}.jpg"


def _embedded_pictures(audio: Any) -> Iterator[tuple[int, bytes]]:
    """Yield type and content of all pictures in an audio file."""
    if isinstance(audio, FLAC):
        yield from ((picture.type, picture.data) for picture in audio.pictures)
    elif isinstance(audio, MP4):
        yield from ((_FRONT_COVER, bytes(cover)) for cover in (audio.tags or {}).get("covr", []))
    elif hasattr(audio.tags, "getall"):  # ID3
        yield from ((frame.type, frame.data) for frame in audio.tags.getall("APIC"))
    elif audio.tags is not None:  # Ogg Vorbis and Opus
        for text in audio.tags.get("metadata_block_picture", []):
            picture = Picture(base64.b64decode(text))
            yield picture.type, picture.data


def _embedded_cover(path: Path) -> Optional[bytes]:
    """Return the front cover inside an audio file, or its first picture."""
    try:
        audio = mutagen.File(path)
        pictures = [] if audio is None else [picture for picture in _embedded_pictures(audio) if picture[1]]
    except Exception as exc:  # pylint: disable=broad-exception-caught  # damaged files raise many types
        _logger.debug("covers: cannot read path=%s err=%s", path, exc)
        return None
    return min(pictures, key=lambda picture: picture[0] != _FRONT_COVER)[1] if pictures else None


@lru_cache(maxsize=64)
def _folder_picture(folder: str, _changed_ns: int) -> Optional[str]:
    """Return the path of the cover in a folder. The time of the last change makes a new cover count."""
    found: dict[tuple[int, int], str] = {}
    with os.scandir(folder) as entries:
        for entry in entries:
            name, extension = os.path.splitext(entry.name.lower())
            if name in _FOLDER_NAMES and extension in _FOLDER_EXTENSIONS and entry.is_file():
                found[_FOLDER_NAMES.index(name), _FOLDER_EXTENSIONS.index(extension)] = entry.path
    return found[min(found)] if found else None


def _folder_cover(path: Path) -> Optional[bytes]:
    """Return the picture next to an audio file."""
    try:
        picture = _folder_picture(str(path.parent), path.parent.stat().st_mtime_ns)
        if picture is None or os.path.getsize(picture) > _MAX_BYTES:
            return None
        return Path(picture).read_bytes()
    except OSError as exc:
        _logger.debug("covers: cannot read folder of path=%s err=%s", path, exc)
        return None


def _store(picture: Optional[bytes]) -> Optional[str]:
    """Store a small version of a picture and return its key, or None if it is not usable."""
    if not picture or len(picture) > _MAX_BYTES:
        return None
    key = hashlib.sha256(picture).hexdigest()[:20]
    target = cover_file(key)
    if target.exists():
        return key  # Usually all tracks of an album have the same cover.
    partial = target.with_name(f"{uuid.uuid4().hex}.tmp")
    try:
        with Image.open(io.BytesIO(picture), formats=_PICTURE_FORMATS) as image:
            if image.width * image.height > _MAX_PIXELS:
                return None
            image.draft("RGB", (_SIZE_PX, _SIZE_PX))  # Decodes large JPEG files faster.
            small = image.convert("RGB")
            small.thumbnail((_SIZE_PX, _SIZE_PX))
        target.parent.mkdir(parents=True, exist_ok=True)
        small.save(partial, "JPEG", quality=_JPEG_QUALITY)
        partial.replace(target)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # damaged pictures raise many types
        partial.unlink(missing_ok=True)
        _logger.warning("covers: unusable picture key=%s err=%s", key, exc)
        return None
    return key


def find_cover(path: Path) -> str:
    """
    Find the cover of an audio file and store a small version. The music folder is only read.

    Args:
        path: The audio file.

    Returns:
        The key of the cover, or ``NO_COVER``.
    """
    return _store(_embedded_cover(path)) or _store(_folder_cover(path)) or NO_COVER


def update_cover(track: Track) -> bool:
    """
    Look for the cover of an indexed track, unless it is known already.

    Returns:
        True if the track was changed.
    """
    if track.cover or not track.local_path:
        return False
    path = Path(track.local_path)
    # The file was searched before, but a picture may have been put next to it since.
    cover = find_cover(path) if track.cover is None else _store(_folder_cover(path)) or NO_COVER
    changed = cover != track.cover
    track.cover = cover
    return changed


def servable_file(track: Track) -> Optional[Path]:
    """Return the stored cover of a track. If the cache was emptied, the cover is read from the music again."""
    if not track.cover or not track.local_path:
        return None
    if not cover_file(track.cover).is_file() and find_cover(Path(track.local_path)) != track.cover:
        return None
    return cover_file(track.cover)
