"""Merge library entries that point to the same audio file."""

from collections import defaultdict

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, delete, func, select, update

from app.db import engine
from app.models import PlayHistory, PlaylistTrack, Track, UserActivity
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)


def merge_duplicate_tracks() -> int:
    """
    Merge all entries that share a file, in one transaction. Music files are not touched.

    Entries that belong to different YouTube videos stay separate.

    Returns:
        The number of entries that were removed; 0 if the merge failed and nothing was changed.
    """
    with Session(engine) as session:
        try:
            removed = _merge_all(session)
            session.commit()
        except SQLAlchemyError:
            # The app works with duplicates too, so this must not stop the start.
            session.rollback()
            _logger.exception("track_merge: failed, nothing was changed")
            return 0
    if removed:
        _logger.info("track_merge: removed=%d", removed)
    return removed


def _merge_all(session: Session) -> int:
    """Merge every group of entries with the same file and return how many were removed."""
    shared_paths = (
        select(Track.local_path)
        .where(col(Track.local_path).is_not(None), Track.local_path != "")
        .group_by(col(Track.local_path))
        .having(func.count() > 1)
    )
    groups: dict[str, list[Track]] = defaultdict(list)
    for track in session.exec(select(Track).where(col(Track.local_path).in_(shared_paths))).all():
        groups[str(track.local_path)].append(track)

    removed = 0
    for tracks in groups.values():
        # Only the entry of a YouTube video knows which video it is, so it is kept.
        tracks.sort(key=lambda track: (track.remote_id is None, track.added_at, track.id))
        keeper = tracks[0]
        for duplicate in tracks[1:]:
            if duplicate.remote_id is None:
                _merge(session, keeper, duplicate)
                removed += 1
    return removed


def _merge(session: Session, keeper: Track, duplicate: Track) -> None:
    """Move everything that belongs to ``duplicate`` to ``keeper`` and delete ``duplicate``."""
    for field in ("artist", "album", "duration", "thumbnail"):
        if getattr(keeper, field) is None:
            setattr(keeper, field, getattr(duplicate, field))
    _move_playlist_entries(session, keeper.id, duplicate.id)
    _move_activities(session, keeper.id, duplicate.id)
    session.execute(update(PlayHistory).where(col(PlayHistory.track_id) == duplicate.id).values(track_id=keeper.id))
    session.flush()
    session.execute(delete(Track).where(col(Track.id) == duplicate.id))


def _move_playlist_entries(session: Session, keeper_id: str, duplicate_id: str) -> None:
    """Replace the duplicate in all playlists. A playlist with both keeps the earlier position."""
    for entry in session.exec(select(PlaylistTrack).where(PlaylistTrack.track_id == duplicate_id)).all():
        kept = session.get(PlaylistTrack, (entry.playlist_id, keeper_id))
        if kept is None:
            kept = PlaylistTrack(playlist_id=entry.playlist_id, track_id=keeper_id, position=entry.position)
        kept.position = min(kept.position, entry.position)
        session.add(kept)
        session.delete(entry)
    session.flush()


def _move_activities(session: Session, keeper_id: str, duplicate_id: str) -> None:
    """Combine likes, play counts and the time of the last play, for each user."""
    for activity in session.exec(select(UserActivity).where(UserActivity.track_id == duplicate_id)).all():
        kept = session.get(UserActivity, (activity.user_id, keeper_id))
        if kept is None:
            kept = UserActivity(user_id=activity.user_id, track_id=keeper_id)
        kept.play_count += activity.play_count
        kept.is_liked = kept.is_liked or activity.is_liked
        kept.last_played = max((when for when in (kept.last_played, activity.last_played) if when), default=None)
        session.add(kept)
        session.delete(activity)
    session.flush()
