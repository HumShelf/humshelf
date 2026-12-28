"""Helpers for track rows shared by several routers."""

import uuid
from typing import Any, List, Optional

from sqlalchemy import ColumnElement, and_
from sqlmodel import Session, col, or_, select

from app.api_constants import API_V1_PREFIX
from app.config import settings
from app.db import engine
from app.models import SourceType, Track, User, UserActivity
from app.services import ytmusic
from app.utils.logger import setup_logger
from app.utils.search_text import like_patterns

_logger = setup_logger(__name__)


def _looks_like_youtube_video_id(tid: str) -> bool:
    """Match routers/tracks.py heuristic: raw video id, not an internal UUID."""
    if not tid or len(tid) > 32:
        return False
    if len(tid) == 36 and tid.count("-") == 4:
        return False
    return all(c.isalnum() or c in "_-" for c in tid)


def _album_from_get_song(yt_info: dict) -> Optional[str]:
    alb = yt_info.get("album")
    if isinstance(alb, dict):
        name = alb.get("name")
        return str(name).strip() if name else None
    if isinstance(alb, str) and alb.strip():
        return alb.strip()
    return None


def public_track(track: Track, **extra: Any) -> dict:
    """
    Return the fields of a track that clients may see.

    Args:
        track: The track row.
        extra: More fields to add, such as ``is_liked``.
    """
    public = {**track.model_dump(exclude={"local_path", "search_text", "cover"}), **extra}
    if track.cover and track.local_path:
        # Relative, because clients reach the server under different addresses. The key changes with the picture.
        public["thumbnail"] = f"{API_V1_PREFIX}/tracks/{track.id}/cover?v={track.cover}"
    elif track.source_type == SourceType.youtube and not settings.YOUTUBE_ENABLED:
        public["thumbnail"] = None  # Otherwise the browser would load it from Google.
    return public


def is_available() -> ColumnElement[bool]:
    """
    SQL condition for tracks that can be played.

    A local track without a path lost its file. It stays in playlists and likes, and gets its path
    back when the file returns, but it must not show up in lists and search. The same applies to YouTube
    tracks that are not on disk while YouTube is turned off.
    """
    if not settings.YOUTUBE_ENABLED:
        return col(Track.local_path).is_not(None)
    return or_(col(Track.source_type) != SourceType.local, col(Track.local_path).is_not(None))


def matches_words(query: str) -> ColumnElement[bool]:
    """SQL condition for playable tracks that contain every word of the query."""
    words = [col(Track.search_text).like(pattern, escape="\\") for pattern in like_patterns(query)]
    return and_(is_available(), *words)


def find_in_library(queries: List[str]) -> List[dict]:
    """Return the first playable track for each query that has one, without duplicates."""
    found: dict[str, dict] = {}
    with Session(engine) as session:
        for query in queries:
            track = session.exec(select(Track).where(matches_words(query)).order_by(col(Track.id))).first()
            if track:
                found.setdefault(track.id, public_track(track))
    return list(found.values())


def backfill_thumbnails(remote_ids: List[str]) -> None:
    """Fetch and store missing thumbnails of YouTube tracks (runs as a background task)."""
    for remote_id in remote_ids:
        thumbnail = ytmusic.get_track_thumbnail(remote_id)
        if not thumbnail:
            continue
        with Session(engine) as session:
            track = session.exec(select(Track).where(Track.remote_id == remote_id)).first()
            if track and not track.thumbnail:
                track.thumbnail = thumbnail
                session.add(track)
                session.commit()


def apply_is_liked_flags(session: Session, user: User, items: List[dict]) -> None:
    """
    Set ``is_liked`` on each track dict according to the user's likes.

    Args:
        session: Database session.
        user: User whose likes are looked up.
        items: Track dicts to update in place, keyed by internal ``id``.
    """
    likes_stmt = select(UserActivity.track_id).where(
        UserActivity.user_id == user.id,
        UserActivity.is_liked,
    )
    likes = set(session.exec(likes_stmt).all())
    for item in items:
        item["is_liked"] = item.get("id") in likes


def ensure_track_exists(session: Session, track_id: str) -> Optional[Track]:
    """
    Ensure a track exists in the database.
    If not found, attempts to index it from YouTube metadata if it looks like a YT ID.
    Returns the Track object if found/created, else None.
    """
    track = session.exec(select(Track).where(or_(Track.id == track_id, Track.remote_id == track_id))).first()
    if track:
        return track

    if settings.YOUTUBE_ENABLED and _looks_like_youtube_video_id(track_id):
        _logger.info("Track %s not found in DB. Attempting auto-indexing.", track_id)
        try:
            yt_info = ytmusic.client().get_song(track_id)
            if yt_info and "videoDetails" in yt_info:
                details = yt_info["videoDetails"]
                thumbnails = details.get("thumbnail", {}).get("thumbnails", [])
                thumb_url = thumbnails[-1].get("url") if thumbnails else None
                duration = None
                ls = details.get("lengthSeconds")
                if ls is not None:
                    try:
                        duration = int(ls)
                    except (TypeError, ValueError):
                        pass
                album_name = _album_from_get_song(yt_info)

                new_track = Track(
                    id=str(uuid.uuid4()),
                    title=details.get("title", "Unknown Title"),
                    artist=details.get("author", "Unknown Artist"),
                    album=album_name,
                    remote_id=track_id,
                    source_type=SourceType.youtube,
                    thumbnail=thumb_url,
                    duration=duration,
                )
                session.add(new_track)
                session.commit()
                session.refresh(new_track)
                return new_track
        except Exception:
            _logger.exception("Failed to auto-index track: %s", track_id)

    return None
