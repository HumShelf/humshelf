"""Track search, metadata, likes, play counts, and audio streaming routes."""

import asyncio
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, NamedTuple, Optional, Set
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import desc
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, func, or_, select

from app.auth_utils import sign_stream_url, verify_stream_params
from app.config import settings
from app.db import engine, get_session
from app.dependencies import get_current_user, get_optional_user
from app.limiter_ext import limiter
from app.models import PlayHistory, SourceType, Track, User, UserActivity
from app.public_api import api_v1_base_url
from app.schemas import AiShuffleBody, StreamGrantBody
from app.services import covers, library_import, streamer
from app.services.ai_shuffle import get_ai_suggestions, resolve_suggestions_to_tracks
from app.services.cache_manager import CACHE_DIR, promote_track_to_cache
from app.services.track_service import (
    apply_is_liked_flags,
    backfill_thumbnails,
    ensure_track_exists,
    is_available,
    matches_words,
    public_track,
)
from app.services.ytmusic import YOUTUBE_OFF, get_related_tracks, search_youtube
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

router = APIRouter(prefix="/tracks", tags=["tracks"])

# Smaller files are damaged or incomplete.
_MIN_LOCAL_BYTES = 256
_MIN_CACHED_BYTES = 100 * 1024


def _valid_stream_track_id(tid: str) -> bool:
    if not tid or len(tid) > 128:
        return False
    return all(c.isalnum() or c in "-_" for c in tid)


def _youtube_video_id_len_ok(rid: str) -> bool:
    """YouTube ids are typically 11 chars; allow a small range for future formats."""
    return 6 <= len(rid) <= 32


def _looks_like_youtube_video_id(tid: str) -> bool:
    """True if this is probably a raw video id (not an internal UUID)."""
    if not tid or len(tid) > 32:
        return False
    # Internal UUIDs are 36 chars with four hyphens; never pass those to yt-dlp as a video id.
    if len(tid) == 36 and tid.count("-") == 4:
        return False
    return all(c.isalnum() or c in "_-" for c in tid)


# Internal Cache for Search — bounded to prevent OOM on long-running instances.
# Evicts the entry with the earliest expiry when the cap is hit.
_SEARCH_CACHE: dict[str, dict[str, Any]] = {}
_SEARCH_CACHE_MAXSIZE = 256
CACHE_TTL = 300  # 5 minutes


def _search_cache_set(q: str, results: list, now: float) -> None:
    if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAXSIZE:
        oldest = min(_SEARCH_CACHE, key=lambda k: _SEARCH_CACHE[k]["expires"])
        del _SEARCH_CACHE[oldest]
    _SEARCH_CACHE[q] = {"results": results, "expires": now + CACHE_TTL}


class _YoutubeMergeParams(NamedTuple):
    needed_from_yt: int
    yt_offset: int
    limit: int
    local_results: List[Track]


def _get_cached_or_fetch_youtube(q: str) -> list:
    """Return cached YouTube search results or fetch (with in-memory TTL cache)."""
    if not settings.YOUTUBE_ENABLED:
        return []
    now = datetime.now().timestamp()
    cached = _SEARCH_CACHE.get(q)
    if cached and cached["expires"] > now:
        return cached["results"]
    try:
        yt_data = search_youtube(q, limit=100)
    except Exception:  # pylint: disable=broad-exception-caught
        # ytmusic / network stack may raise arbitrary exceptions
        _logger.exception("YouTube Search Error")
        return []
    _search_cache_set(q, yt_data, now)
    return yt_data


def _tracks_by_remote_id(session: Session, remote_ids: List[str]) -> dict:
    """Map remote_id -> Track for a batch of YouTube ids."""
    if not remote_ids:
        return {}
    stmt = select(Track).where(col(Track.remote_id).in_(remote_ids))
    return {m.remote_id: m for m in session.exec(stmt).all()}


def _merge_youtube_with_dedup(  # pylint: disable=too-many-locals
    session: Session,
    yt_data: list,
    params: _YoutubeMergeParams,
) -> List[dict]:
    """Append YouTube rows to local results, substituting DB rows when already indexed."""
    needed_from_yt = params.needed_from_yt
    yt_offset = params.yt_offset
    limit = params.limit
    local_results = params.local_results

    local_ids_in_results: Set[str] = {t.id for t in local_results}
    final_results: List[dict] = []
    final_results.extend(public_track(t) for t in local_results)

    if needed_from_yt <= 0 or not yt_data:
        return final_results

    yt_window = needed_from_yt * 3  # over-fetch factor for deduplication skips
    scan_pos = yt_offset

    while len(final_results) < limit and scan_pos < len(yt_data):
        window = yt_data[scan_pos : scan_pos + yt_window]
        scan_pos += len(window)

        window_remote_ids = [
            item["remote_id"] for item in window if item.get("remote_id")
        ]
        db_matches = _tracks_by_remote_id(session, window_remote_ids)

        for yt_item in window:
            if len(final_results) >= limit:
                break
            remote_id = yt_item.get("remote_id")
            if remote_id in db_matches:
                db_track = db_matches[remote_id]
                if db_track.id not in local_ids_in_results:
                    final_results.append(public_track(db_track))
                    local_ids_in_results.add(db_track.id)
            else:
                final_results.append(yt_item)

    return final_results


@dataclass(frozen=True)
class _StreamSource:
    """Where the audio of a track comes from: a file on disk, or a YouTube video id."""

    path: Optional[str] = None
    video_id: str = ""


def _find_stream_source(track_id: str, user_id: str) -> _StreamSource:
    """
    Decide where to stream a track from.

    Uses its own short session: a session from ``Depends`` stays open until the last byte has been
    sent, so a few paused players would use up all database connections.

    Raises:
        HTTPException: If the user or track does not exist or cannot be played.
    """
    with Session(engine) as session:
        if not session.get(User, user_id):
            raise HTTPException(status_code=403, detail="Invalid stream subject")
        track = session.exec(
            select(Track).where(or_(Track.id == track_id, Track.remote_id == track_id))
        ).first()
        if not track:
            if _looks_like_youtube_video_id(track_id):
                return _StreamSource(video_id=track_id)
            raise HTTPException(status_code=404, detail="Track not found")

        is_local = track.source_type == SourceType.local
        if track.local_path:
            min_bytes = _MIN_LOCAL_BYTES if is_local else _MIN_CACHED_BYTES
            try:
                size = os.path.getsize(track.local_path)
            except OSError:
                size = 0
            if size >= min_bytes and (is_local or track.is_cached):
                return _StreamSource(path=track.local_path)
        if is_local:
            raise HTTPException(status_code=404, detail="Local audio file not found on server")

        if track.is_cached or track.local_path:
            _logger.warning("Cached file missing or damaged, using YouTube: %s", track.local_path)
            track.is_cached = False
            track.local_path = None
            session.add(track)
            session.commit()
        if not track.remote_id or not _youtube_video_id_len_ok(track.remote_id):
            raise HTTPException(
                status_code=503,
                detail=(
                    "YouTube track is missing a valid video id (remote_id); "
                    "re-add or re-index the track"
                ),
            )
        return _StreamSource(video_id=track.remote_id)


def _search_tracks_core(
    session: Session, q: str, offset: int, limit: int, start_time: float
) -> List[dict]:
    """Load local + YouTube rows for one search page (no liked flags)."""
    where = matches_words(q)

    # COUNT query so we can calculate yt_offset without loading all rows.
    local_count: int = session.exec(
        select(func.count()).select_from(Track).where(where)
    ).one()

    _logger.info(
        "Local search complete in %.3fs: %s matches.",
        time.time() - start_time,
        local_count,
    )

    local_results: List[Track] = []
    if offset < local_count:
        # Cached (on-disk) tracks first, then metadata-only DB rows. Secondary sort
        # on id keeps pagination stable across pages.
        local_order = (col(Track.is_cached).desc(), col(Track.id))
        local_results = list(
            session.exec(
                select(Track).where(where).order_by(*local_order).offset(offset).limit(limit)
            ).all()
        )

    needed_from_yt = limit - len(local_results)
    yt_offset = max(0, offset - local_count)

    yt_data: list = []
    if needed_from_yt > 0:
        session.close()  # Give the connection back while waiting for YouTube.
        yt_data = _get_cached_or_fetch_youtube(q)

    merge_params = _YoutubeMergeParams(
        needed_from_yt=needed_from_yt,
        yt_offset=yt_offset,
        limit=limit,
        local_results=local_results,
    )
    return _merge_youtube_with_dedup(session, yt_data, merge_params)


@router.get("/search", response_model=List[dict])
@limiter.limit("90/minute")
def search(
    request: Request,
    response: Response,
    q: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
) -> List[dict]:
    """
    Search for tracks across local library and YouTube Music.
    Uses in-memory caching to optimize paginated requests.
    """
    if not q or not q.strip():
        _logger.info("Empty search query received, returning empty list")
        response.headers["X-Has-More"] = "false"
        return []

    start_time = time.time()
    _logger.info("Searching for: %s (offset: %s, limit: %s)", q, offset, limit)

    final_results = _search_tracks_core(session, q, offset, limit, start_time)

    if current_user:
        apply_is_liked_flags(session, current_user, final_results)

    response.headers["X-Has-More"] = "true" if len(final_results) >= limit else "false"

    _logger.info(
        "Search returned %s total results in %.3fs for: %s",
        len(final_results),
        time.time() - start_time,
        q,
    )
    return final_results


@router.get("/popular")
def get_popular_tracks(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
) -> List[dict]:
    """
    Fetch popular tracks from the local library based on global play counts.
    """
    # Query tracks and sum their play counts across all users
    statement = (
        select(Track, func.sum(UserActivity.play_count).label("total_plays"))
        .where(is_available())
        .outerjoin(UserActivity, col(UserActivity.track_id) == col(Track.id))
        .group_by(Track.id)
        .order_by(
            desc(func.sum(UserActivity.play_count)),
            desc(col(Track.added_at)),
        )
        .offset(offset)
        .limit(limit)
    )
    results = session.exec(statement).all()

    final_results = []

    # Get user likes if logged in
    likes = set()
    if current_user:
        likes_stmt = select(UserActivity.track_id).where(
            UserActivity.user_id == current_user.id,
            UserActivity.is_liked,
        )
        likes = set(session.exec(likes_stmt).all())

    for track, total_plays in results:
        final_results.append(
            public_track(track, is_liked=track.id in likes, total_plays=int(total_plays or 0))
        )

    return final_results


@router.post("/{track_id}/like")
def like_track(
    track_id: str,
    is_liked: bool = True,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Toggle 'liked' status for a specific track.
    """
    _logger.info("User %s liking track %s: %s", current_user.id, track_id, is_liked)
    track = ensure_track_exists(session, track_id)

    if not track:
        raise HTTPException(
            status_code=404, detail="Track not found and could not be indexed."
        )

    # Update user activity
    activity_statement = select(UserActivity).where(
        UserActivity.user_id == current_user.id, UserActivity.track_id == track.id
    )
    activity = session.exec(activity_statement).first()

    if not activity:
        activity = UserActivity(
            user_id=current_user.id, track_id=track.id, is_liked=is_liked
        )
        session.add(activity)
    else:
        activity.is_liked = is_liked
        session.add(activity)

    session.commit()
    return {
        "status": "success",
        "is_liked": is_liked,
        "track_id": track.id,
        "remote_id": track.remote_id,
    }


@router.get("/recent")
def get_recent_tracks(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
) -> List[dict]:
    """
    Fetch recently added or modified tracks.
    """
    statement = (
        select(Track).where(is_available()).order_by(col(Track.added_at).desc()).offset(offset).limit(limit)
    )
    results = session.exec(statement).all()

    final_results = []
    likes = set()
    if current_user:
        likes_stmt = select(UserActivity.track_id).where(
            UserActivity.user_id == current_user.id,
            UserActivity.is_liked,
        )
        likes = set(session.exec(likes_stmt).all())

    for track in results:
        final_results.append(public_track(track, is_liked=track.id in likes))

    return final_results


def _is_stored_permanently(track: Track) -> bool:
    """True if the file is in the persistent cache or the library, not just the temporary cache."""
    if not track.local_path:
        return False
    return library_import.is_in_library(track) or Path(track.local_path).parent == CACHE_DIR


@router.post("/{track_id}/play")
def track_played(
    track_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
) -> dict:
    """
    Record a play event for a track and increment play count.
    """
    if not current_user:
        _logger.debug("Guest play event for track %s (not recorded)", track_id)
        return {"status": "ignored"}

    _logger.info("User %s played track %s", current_user.id, track_id)
    track = ensure_track_exists(session, track_id)

    if not track:
        return {"status": "ignored"}

    activity_statement = select(UserActivity).where(
        UserActivity.user_id == current_user.id, UserActivity.track_id == track.id
    )
    activity = session.exec(activity_statement).first()

    if not activity:
        activity = UserActivity(
            user_id=current_user.id,
            track_id=track.id,
            play_count=1,
            last_played=datetime.now(timezone.utc),
        )
        session.add(activity)
    else:
        activity.play_count += 1
        activity.last_played = datetime.now(timezone.utc)
        session.add(activity)

    # Promote to the persistent cache once TOTAL plays across all users reach the
    # threshold (YouTube sources only). Using a global sum means popular tracks cache
    # even when many users each play them once, while still covering a single user's
    # replays. Autoflush makes the pending play_count change visible to the aggregate query.
    if track.remote_id and not _is_stored_permanently(track):
        total_plays = session.exec(
            select(func.coalesce(func.sum(col(UserActivity.play_count)), 0)).where(
                UserActivity.track_id == track.id
            )
        ).one()
        if total_plays >= settings.CACHE_PROMOTE_PLAY_THRESHOLD:
            _logger.info(
                "Track %s reached global cache threshold (%s plays). Promoting to persistent cache.",
                track.id,
                total_plays,
            )
            # After the response: it copies a file, and needs this transaction to be finished.
            background_tasks.add_task(promote_track_to_cache, track.remote_id)

    session.add(PlayHistory(user_id=current_user.id, track_id=track.id))
    session.commit()
    return {"status": "success", "play_count": activity.play_count}


@router.post("/{track_id}/prefetch")
@limiter.limit("120/minute")
async def prefetch_track(
    request: Request,
    track_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Warm the temp cache for ``track_id`` in the background (Feature 2).

    Safe to call while another play is in flight; dedup is handled inside the streamer.
    Returns a short status string: ``cached`` | ``in_progress`` | ``started`` | ``skipped``.
    Local tracks and non-YouTube rows are a no-op (``skipped``).
    """
    if not _valid_stream_track_id(track_id):
        raise HTTPException(status_code=400, detail="Invalid track_id")

    statement = select(Track).where(
        or_(Track.id == track_id, Track.remote_id == track_id)
    )
    track = session.exec(statement).first()

    remote_key: Optional[str] = None
    if track is None:
        if _looks_like_youtube_video_id(track_id):
            remote_key = track_id
    elif track.source_type == "youtube" and track.remote_id and _youtube_video_id_len_ok(track.remote_id):
        remote_key = track.remote_id

    if remote_key is None:
        return {"status": "skipped"}

    session.close()  # Resolving takes seconds; give the connection back first.
    status = await streamer.prefetch_youtube(remote_key)
    return {"status": status}


@router.get("/liked")
def get_liked_tracks(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> List[dict]:
    """Fetch all liked tracks; missing thumbnails are backfilled asynchronously."""
    statement = (
        select(Track)
        .join(UserActivity)
        .where(
            UserActivity.user_id == current_user.id,
            UserActivity.is_liked,
        )
    )
    liked_tracks = session.exec(statement).all()
    results = [public_track(t, is_liked=True) for t in liked_tracks]

    missing = [
        t.remote_id for t in liked_tracks
        if t.source_type == "youtube" and not t.thumbnail and t.remote_id
    ]
    if missing:
        background_tasks.add_task(backfill_thumbnails, missing)

    return results


@router.post("/stream/grant")
@limiter.limit("120/minute")
def grant_stream_url(
    request: Request,
    body: StreamGrantBody,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Issue a short-lived signed URL for /tracks/stream/{track_id} (no JWT in query).
    """
    tid = body.track_id.strip()
    if not _valid_stream_track_id(tid):
        raise HTTPException(status_code=400, detail="Invalid track_id")
    statement = select(Track).where(or_(Track.id == tid, Track.remote_id == tid))
    if not session.exec(statement).first() and not _looks_like_youtube_video_id(tid):
        raise HTTPException(status_code=404, detail="Track not found")
    exp = int(time.time()) + settings.STREAM_URL_TTL_SECONDS
    sig = sign_stream_url(tid, exp, current_user.id)
    base = api_v1_base_url(request)
    uid_q = quote(current_user.id, safe="")
    stream_url = f"{base}/tracks/stream/{tid}?exp={exp}&sig={sig}&uid={uid_q}"
    return {
        "stream_url": stream_url,
        "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat(),
    }


@router.get("/stream/{track_id}")
@limiter.limit("200/minute")
async def stream_track(
    request: Request,
    track_id: str,
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None),
    uid: Optional[str] = Query(None),
) -> Any:
    """
    Stream a track's audio data. Requires a short-lived signed URL from POST /tracks/stream/grant.
    """
    if exp is None or not sig or not uid:
        raise HTTPException(
            status_code=401,
            detail=(
                "Valid stream credentials required; obtain a signed URL via "
                "POST .../tracks/stream/grant"
            ),
        )
    if not _valid_stream_track_id(track_id):
        raise HTTPException(status_code=400, detail="Invalid track_id")
    if not verify_stream_params(track_id, exp, uid, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired stream link")
    source = await asyncio.to_thread(_find_stream_source, track_id, uid)
    if source.path:
        return streamer.get_local_stream(source.path)
    _logger.info("Streaming from YouTube: %s", source.video_id)
    # A healthy cached file is used even when the DB does not know about it yet.
    return await streamer.stream_youtube(source.video_id)


async def _download_and_save(user_id: str, remote_id: str) -> None:
    """Background task: fetch a track that is not cached yet, then save it to the library."""
    if not await streamer.download_to_cache(remote_id):
        _logger.warning("Save to library: download failed track=%s", remote_id)
        return
    try:
        await asyncio.to_thread(library_import.save_to_library, user_id, remote_id)
    except library_import.LibraryImportError as exc:
        _logger.warning("Save to library failed track=%s err=%s", remote_id, exc)


@router.post("/{track_id}/save-to-library")
@limiter.limit("30/minute")
def save_to_library(
    request: Request,
    track_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Save a YouTube track permanently to the music library.

    Returns ``saved`` once the file is in the library, ``queued`` if the track has to be
    downloaded first, or ``skipped`` for tracks that come from the library anyway.
    """
    track = ensure_track_exists(session, track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Track not found")
    if track.source_type != SourceType.youtube:
        return {"status": "skipped", "reason": "local tracks are already in the library"}
    if not track.remote_id:
        raise HTTPException(status_code=422, detail="Track has no remote_id")
    if library_import.is_in_library(track):
        return {"status": "saved"}

    user_id, remote_id = current_user.id, track.remote_id
    session.close()  # The import uses its own session.
    if library_import.cached_file(remote_id) is None:
        if not settings.YOUTUBE_ENABLED:
            raise HTTPException(status_code=403, detail=YOUTUBE_OFF)
        background_tasks.add_task(_download_and_save, user_id, remote_id)
        return {"status": "queued"}
    try:
        library_import.save_to_library(user_id, remote_id)
    except library_import.LibraryImportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"status": "saved"}


def _shuffle_context(session: Session, track_ids: List[str], user_id: str) -> List[dict]:
    """Return title and artist of the given tracks, filled up from the play history if there are few."""
    context: List[dict] = []
    ids = [tid for tid in track_ids if tid][:50]
    if ids:
        found = session.exec(
            select(Track).where(or_(col(Track.id).in_(ids), col(Track.remote_id).in_(ids)))
        ).all()
        # Clients use either the internal id or the YouTube id.
        by_id = {key: track for track in found for key in (track.id, track.remote_id) if key}
        context = [{"title": by_id[tid].title, "artist": by_id[tid].artist or ""} for tid in ids if tid in by_id]

    if len(context) < 2:
        history = session.exec(
            select(Track)
            .join(PlayHistory, col(PlayHistory.track_id) == col(Track.id))
            .where(col(PlayHistory.user_id) == user_id)
            .order_by(col(PlayHistory.played_at).desc())
            .limit(10)
        ).all()
        titles = {entry["title"] for entry in context}
        for track in reversed(history):
            if track.title not in titles:
                context.insert(0, {"title": track.title, "artist": track.artist or ""})
                titles.add(track.title)
    return context


def _store_suggestions(session: Session, tracks: List[dict], user: User) -> None:
    """Add suggested tracks to the database, so later requests can refer to them, and set their ids."""
    for item in tracks:
        if item.get("source_type") == SourceType.local:
            continue  # From the library, so it is stored already.
        remote_id = item.get("remote_id") or item.get("id")
        if not remote_id:
            continue
        existing = session.exec(select(Track).where(Track.remote_id == remote_id)).first()
        if existing is None:
            existing = Track(
                id=str(uuid4()),
                title=item.get("title") or "Unknown",
                artist=item.get("artist"),
                album=item.get("album"),
                source_type=SourceType.youtube,
                remote_id=remote_id,
                thumbnail=item.get("thumbnail"),
                duration=item.get("duration"),
            )
            session.add(existing)
        item["id"] = existing.id
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        _logger.exception("Failed to store AI shuffle tracks")
    apply_is_liked_flags(session, user, tracks)


@router.post("/ai-shuffle")
@limiter.limit("10/minute")
async def ai_shuffle(
    request: Request,
    body: AiShuffleBody,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> List[dict]:
    """
    Return up to 10 AI-suggested tracks based on the provided playback context.
    Uses Groq to infer genre/mood, then resolves each suggestion via YouTube Music.
    """
    context = await asyncio.to_thread(_shuffle_context, session, body.track_ids, current_user.id)
    session.close()  # The next calls take seconds; give the connection back.
    if not context:
        raise HTTPException(status_code=400, detail="No context tracks — play something first")

    suggestions = await get_ai_suggestions(context)
    if not suggestions:
        raise HTTPException(status_code=503, detail="AI shuffle unavailable — check GROQ_API_KEY")
    tracks = await resolve_suggestions_to_tracks(suggestions)
    await asyncio.to_thread(_store_suggestions, session, tracks, current_user)
    return tracks


@router.get("/{track_id}")
# Intentionally no rate limit (metadata fetches are lightweight; search is limited).
def get_track(
    track_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
) -> dict:
    """
    Fetch metadata for a single track by ID (internal or remote).

    For logged-in users, an unknown YouTube video id is indexed first, so shared links
    work for tracks nobody has played on this server yet.
    """
    statement = select(Track).where(
        or_(Track.id == track_id, Track.remote_id == track_id)
    )
    track = session.exec(statement).first()
    if not track and current_user:
        track = ensure_track_exists(session, track_id)

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    if track.source_type == "youtube" and not track.thumbnail and track.remote_id:
        background_tasks.add_task(backfill_thumbnails, [track.remote_id])

    result = public_track(track)
    if current_user:
        apply_is_liked_flags(session, current_user, [result])
    return result


@router.get("/{track_id}/cover")
def get_cover(track_id: str, session: Session = Depends(get_session)) -> FileResponse:
    """
    Get the cover of a track from the library. Like the metadata, it needs no login: image tags cannot send one.
    """
    track = session.get(Track, track_id)
    path = covers.servable_file(track) if track else None
    if path is None:
        raise HTTPException(status_code=404, detail="No cover")
    # The address contains the key of the picture, so browsers may keep it.
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    return FileResponse(path, media_type="image/jpeg", headers=headers)


@router.get("/{track_id}/related", dependencies=[Depends(get_optional_user)])
@limiter.limit("30/minute")
def get_related(
    request: Request,
    track_id: str,
    session: Session = Depends(get_session),
) -> List[dict]:
    """
    Radio Mode: Fetch related tracks based on a track ID.
    """
    _logger.info("Radio Mode requested for track: %s", track_id)
    statement = select(Track).where(
        or_(Track.id == track_id, Track.remote_id == track_id)
    )
    track = session.exec(statement).first()
    remote_key: str = track.remote_id if track and track.remote_id else track_id
    if not _looks_like_youtube_video_id(remote_key):
        return []
    session.close()  # Give the connection back while waiting for YouTube.
    related = get_related_tracks(remote_key)
    return related
