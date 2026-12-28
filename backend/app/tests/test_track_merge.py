"""Merging of library entries that point to the same file."""

from datetime import datetime, timezone
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.models import PlayHistory, Playlist, PlaylistTrack, SourceType, Track, User, UserActivity
from app.services import track_merge
from app.services.track_merge import merge_duplicate_tracks


def _day(month: int, day: int) -> datetime:
    """Return a UTC date in 2026."""
    return datetime(2026, month, day, tzinfo=timezone.utc)


def _track(track_id: str, path: str | None, remote_id: str | None = None, day: int = 1, **fields: Any) -> Track:
    """Build a track; those with a remote id come from YouTube."""
    source = SourceType.youtube if remote_id else SourceType.local
    return Track(id=track_id, title=track_id, source_type=source, remote_id=remote_id, local_path=path,
                 added_at=_day(1, day), **fields)


def _ids(db: Session) -> list[str]:
    """Return the ids of all tracks that are left."""
    db.expire_all()
    return sorted(track.id for track in db.exec(select(Track)).all())


def test_merge_keeps_youtube_entry_and_user_data(db: Session) -> None:
    db.add_all([User(id=name, username=name, email=f"{name}@example.com") for name in ("u1", "u2")])
    db.add_all([_track("local", "/a.mp3", day=1, duration=60), _track("yt", "/a.mp3", "vid", day=2)])
    db.commit()
    db.add_all([Playlist(id=name, name=name, owner_id="u1") for name in ("both", "one")])
    db.commit()
    db.add_all([
        PlaylistTrack(playlist_id="both", track_id="local", position=1),
        PlaylistTrack(playlist_id="both", track_id="yt", position=4),
        PlaylistTrack(playlist_id="one", track_id="local", position=3),
        UserActivity(user_id="u1", track_id="local", play_count=2, is_liked=True, last_played=_day(5, 1)),
        UserActivity(user_id="u1", track_id="yt", play_count=3, last_played=_day(4, 1)),
        UserActivity(user_id="u2", track_id="local", play_count=1),
        PlayHistory(user_id="u1", track_id="local"),
        PlayHistory(user_id="u1", track_id="yt"),
    ])
    db.commit()

    assert merge_duplicate_tracks() == 1

    assert _ids(db) == ["yt"]
    track = db.exec(select(Track)).one()
    assert (track.remote_id, track.duration) == ("vid", 60)
    entries = db.exec(select(PlaylistTrack)).all()
    assert {(e.playlist_id, e.track_id, e.position) for e in entries} == {("both", "yt", 1), ("one", "yt", 3)}
    activities = {a.user_id: a for a in db.exec(select(UserActivity)).all()}
    first = activities["u1"]
    assert (first.track_id, first.play_count, first.is_liked, first.last_played) == ("yt", 5, True, _day(5, 1))
    assert (activities["u2"].track_id, activities["u2"].play_count, activities["u2"].last_played) == ("yt", 1, None)
    assert [play.track_id for play in db.exec(select(PlayHistory)).all()] == ["yt", "yt"]
    assert merge_duplicate_tracks() == 0


def test_merge_keeps_oldest_local_entry(db: Session) -> None:
    db.add_all([_track("b", "/a.mp3", day=2), _track("a", "/a.mp3", day=3), _track("c", "/a.mp3", day=1)])
    db.commit()
    assert merge_duplicate_tracks() == 2
    assert _ids(db) == ["c"]


def test_merge_leaves_other_entries_alone(db: Session) -> None:
    """Different files, different videos and entries without a file are not duplicates."""
    db.add_all([
        _track("a", "/a.mp3"), _track("b", "/b.mp3"),
        _track("v1", "/v.mp3", "vid1"), _track("v2", "/v.mp3", "vid2"),
        _track("gone1", None), _track("gone2", None), _track("empty1", ""), _track("empty2", ""),
    ])
    db.commit()
    before = _ids(db)
    assert merge_duplicate_tracks() == 0
    assert _ids(db) == before


def test_failed_merge_changes_nothing(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    db.add_all([_track("a", "/a.mp3"), _track("b", "/a.mp3"), _track("c", "/c.mp3"), _track("d", "/c.mp3")])
    db.commit()
    merge, calls = track_merge._merge, []

    def fail_second(session: Session, keeper: Track, duplicate: Track) -> None:
        calls.append(duplicate.id)
        if len(calls) == 2:
            raise OperationalError("delete", {}, Exception("database is locked"))
        merge(session, keeper, duplicate)

    monkeypatch.setattr(track_merge, "_merge", fail_second)
    assert merge_duplicate_tracks() == 0
    assert len(calls) == 2
    assert _ids(db) == ["a", "b", "c", "d"]
