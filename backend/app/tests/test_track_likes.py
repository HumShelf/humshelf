"""Tests for like state in track responses and for opening shared tracks."""

from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.db import get_session
from app.dependencies import get_current_user, get_optional_user
from app.main import app
from app.models import Playlist, PlaylistTrack, SourceType, Track, User
from app.routers import tracks as tracks_router
from app.services import track_service

_VIDEO_ID = "abcdefghijk"
_TRACK_ID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture(name="session")
def session_fixture() -> Iterator[Session]:
    """In-memory database holding one user and one uncached YouTube track."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(id="u1", username="u1", email="u1@example.com"))
        session.add(
            Track(
                id=_TRACK_ID,
                title="Song",
                artist="Band",
                source_type=SourceType.youtube,
                remote_id=_VIDEO_ID,
                thumbnail="http://img",
            )
        )
        session.commit()
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session) -> Iterator[TestClient]:
    """API client logged in as the test user (lifespan not started)."""
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: session.get(User, "u1")
    app.dependency_overrides[get_optional_user] = lambda: session.get(User, "u1")
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_like_by_video_id_returns_both_ids(client: TestClient) -> None:
    """Liking by video id reports the internal id, and the track then reads as liked."""
    body = client.post(f"/api/v1/tracks/{_VIDEO_ID}/like?is_liked=true").json()
    assert (body["track_id"], body["remote_id"], body["is_liked"]) == (_TRACK_ID, _VIDEO_ID, True)
    assert client.get(f"/api/v1/tracks/{_VIDEO_ID}").json()["is_liked"] is True
    assert [t["is_liked"] for t in client.get("/api/v1/tracks/liked").json()] == [True]

    client.post(f"/api/v1/tracks/{_TRACK_ID}/like?is_liked=false")
    assert client.get(f"/api/v1/tracks/{_VIDEO_ID}").json()["is_liked"] is False


def test_playlist_tracks_include_like_state(client: TestClient, session: Session) -> None:
    """Playlist rows carry the user's like state."""
    session.add(Playlist(id="p1", name="P", owner_id="u1"))
    session.add(PlaylistTrack(playlist_id="p1", track_id=_TRACK_ID, position=0))
    session.commit()
    client.post(f"/api/v1/tracks/{_TRACK_ID}/like")
    assert client.get("/api/v1/playlists/p1/tracks").json()[0]["is_liked"] is True


def test_ai_shuffle_includes_like_state(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """AI shuffle suggestions the user already liked are flagged."""

    async def suggestions(_tracks: list) -> list:
        return [{"artist": "Band", "title": "Song"}]

    async def resolved(_suggestions: list) -> list:
        return [
            {"id": _VIDEO_ID, "remote_id": _VIDEO_ID, "title": "Song"},
            {"id": "zyxwvutsrqp", "remote_id": "zyxwvutsrqp", "title": "Other"},
        ]

    monkeypatch.setattr(tracks_router, "get_ai_suggestions", suggestions)
    monkeypatch.setattr(tracks_router, "resolve_suggestions_to_tracks", resolved)
    client.post(f"/api/v1/tracks/{_TRACK_ID}/like")
    response = client.post("/api/v1/tracks/ai-shuffle", json={"track_ids": [_TRACK_ID]})
    assert [t["is_liked"] for t in response.json()] == [True, False]


def test_get_track_indexes_unknown_video_only_when_logged_in(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shared link to a never-played video resolves for users, but not for guests."""

    def get_song(_video_id: str) -> dict[str, Any]:
        return {"videoDetails": {"title": "New", "author": "Band", "lengthSeconds": "10"}}

    monkeypatch.setattr(track_service.ytmusic, "client", lambda: SimpleNamespace(get_song=get_song))

    app.dependency_overrides[get_optional_user] = lambda: None
    assert client.get("/api/v1/tracks/newvideo123").status_code == 404

    app.dependency_overrides[get_optional_user] = app.dependency_overrides[get_current_user]
    response = client.get("/api/v1/tracks/newvideo123")
    assert response.status_code == 200
    assert response.json()["title"] == "New"
