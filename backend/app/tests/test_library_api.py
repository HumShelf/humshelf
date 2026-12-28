"""Search, lists, playlists, streaming and saving, through the API."""

import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth_utils import sign_stream_url
from app.config import settings
from app.db import engine
from app.models import PlaylistTrack, SourceType, Track, UserActivity
from app.routers import tracks as tracks_router
from app.services import library_import

_API = "/api/v1"
_VIDEO = "abcdefghijk"


@pytest.fixture(autouse=True)
def _no_youtube(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tracks_router, "search_youtube", lambda _q, limit=100: [])


def _add(db: Session, track_id: str, title: str, artist: str = "Band", **values: Any) -> Track:
    values.setdefault("source_type", SourceType.local)
    values.setdefault("local_path", f"/library/{track_id}.mp3")
    track = Track(id=track_id, title=title, artist=artist, **values)
    db.add(track)
    db.commit()
    return track


def _search(client: TestClient, query: str) -> list[str]:
    response = client.get(f"{_API}/tracks/search", params={"q": query})
    assert response.status_code == 200
    return sorted(item["id"] for item in response.json())


def test_search_ignores_case_and_accents(user_client: TestClient, db: Session) -> None:
    _add(db, "kino", "Группа крови", "Кино")
    _add(db, "elka", "Прованс", "Ёлка")
    _add(db, "bjork", "Jóga", "Björk")
    for query in ("Кино", "кино", "КИНО", "группа", "кино группа крови"):
        assert _search(user_client, query) == ["kino"], query
    assert _search(user_client, "елка") == ["elka"]
    assert _search(user_client, "BJORK joga") == ["bjork"]


def test_search_finds_artist_and_title_with_a_dash(user_client: TestClient, db: Session) -> None:
    """Hum to search looks for "Artist - Title"."""
    _add(db, "orbit", "Slow Orbit", "Mira Solane")
    for query in ("Mira Solane - Slow Orbit", "slow orbit – mira", "Mira & Orbit"):
        assert _search(user_client, query) == ["orbit"], query


def test_search_treats_wildcards_as_text(user_client: TestClient, db: Session) -> None:
    _add(db, "percent", "100% Pure")
    _add(db, "under", "snake_case")
    _add(db, "plain", "Something")
    assert _search(user_client, "%") == ["percent"]
    assert _search(user_client, "_") == ["under"]


def test_search_follows_changes(user_client: TestClient, db: Session) -> None:
    track = _add(db, "t", "Old name")
    track.title = "New name"
    db.add(track)
    db.commit()
    assert (_search(user_client, "old"), _search(user_client, "new")) == ([], ["t"])


@pytest.mark.parametrize("path", ["recent", "popular", "search?q=song"])
def test_lists_hide_server_paths_and_lost_files(user_client: TestClient, db: Session, path: str) -> None:
    _add(db, "here", "Song")
    _add(db, "lost", "Song", local_path=None)
    _add(db, "online", "Song", source_type=SourceType.youtube, remote_id=_VIDEO, local_path=None)
    rows = user_client.get(f"{_API}/tracks/{path}").json()
    assert {row["id"] for row in rows} == {"here", "online"}
    assert not {"local_path", "search_text"} & set(rows[0])


def test_adding_a_track_twice_and_after_removal(user_client: TestClient, db: Session) -> None:
    for track_id in ("a", "b", "c"):
        _add(db, track_id, track_id)
    playlist = user_client.post(f"{_API}/playlists", data={"name": "P"}).json()["id"]
    url = f"{_API}/playlists/{playlist}/tracks"

    def add(track_id: str) -> str:
        return user_client.post(url, data={"track_id": track_id}).json()["status"]

    assert [add("a"), add("b"), add("a")] == ["success", "success", "exists"]
    user_client.delete(f"{url}/a")
    assert add("c") == "success"
    rows = user_client.get(url).json()
    assert [(row["id"], row["playlist_position"]) for row in rows] == [("b", 1), ("c", 2)]
    assert "local_path" not in rows[0]
    assert user_client.delete(f"{_API}/playlists/{playlist}").status_code == 200
    assert db.get(PlaylistTrack, (playlist, "b")) is None


def test_open_streams_do_not_hold_database_connections(
    user_client: TestClient, db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x" * 1000)
    _add(db, "t", "T", local_path=str(audio))
    db.close()
    in_use: list[int] = []
    original = tracks_router.streamer.get_local_stream

    def spy(path: str) -> Any:
        in_use.append(engine.pool.checkedout())
        return original(path)

    monkeypatch.setattr(tracks_router.streamer, "get_local_stream", spy)
    exp = 4_000_000_000
    params = {"exp": exp, "uid": "u1", "sig": sign_stream_url("t", exp, "u1")}
    response = user_client.get(f"{_API}/tracks/stream/t", params=params)
    assert (response.status_code, len(response.content), in_use) == (200, 1000, [0])


def test_popular_track_moves_to_the_persistent_cache(
    user_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The track is already marked as cached by then, because its first play filled the temporary cache."""
    monkeypatch.setattr(settings, "CACHE_PROMOTE_PLAY_THRESHOLD", 2)
    temp = Path(settings.TEMP_DIR) / f"{_VIDEO}.webm"
    temp.write_bytes(b"x")
    _add(db, "t", "T", source_type=SourceType.youtube, remote_id=_VIDEO, local_path=str(temp), is_cached=True)
    target = Path(settings.CACHE_DIR) / temp.name
    user_client.post(f"{_API}/tracks/t/play")
    assert not target.exists()
    user_client.post(f"{_API}/tracks/t/play")
    assert target.exists() and not temp.exists()
    db.expire_all()
    assert db.get(Track, "t").local_path == str(target)
    assert db.get(UserActivity, ("u1", "t")).play_count == 2
    target.unlink()


def test_save_to_library(user_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cached track is saved at once, and the API reports what really happened."""
    _add(db, "t", "Что/это?", "Кино", source_type=SourceType.youtube, remote_id=_VIDEO, local_path=None)
    url = f"{_API}/tracks/t/save-to-library"
    downloads: list[str] = []

    async def download(remote_id: str) -> bool:
        downloads.append(remote_id)
        return False

    monkeypatch.setattr(tracks_router.streamer, "download_to_cache", download)
    assert user_client.post(url).json() == {"status": "queued"}
    assert downloads == [_VIDEO]

    cached = Path(settings.TEMP_DIR) / f"{_VIDEO}.aac"
    cached.write_bytes(b"audio")
    monkeypatch.setattr(library_import, "_album_cover", lambda *_: None)
    monkeypatch.setattr(library_import, "_write_tags", lambda *_: None)

    def broken(*_: Any) -> None:
        raise library_import.LibraryImportError("no disk")

    monkeypatch.setattr(library_import, "_remux", broken)
    response = user_client.post(url)
    assert (response.status_code, response.json()["message"]) == (500, "no disk")

    monkeypatch.setattr(library_import, "_remux", lambda source, dest, _c: dest.write_bytes(source.read_bytes()))
    assert user_client.post(url).json() == {"status": "saved"}
    assert user_client.post(url).json() == {"status": "saved"}
    saved = Path(settings.MUSIC_PATH) / "Кино" / "Unknown Album" / "Что_это_.m4a"
    assert saved.read_bytes() == b"audio"
    assert sorted(os.listdir(saved.parent)) == ["album_meta.json", saved.name]
    assert not cached.exists()
    db.expire_all()
    assert db.get(Track, "t").local_path == str(saved)


def test_remux_copies_audio_without_transcoding() -> None:
    argv = library_import._remux_argv(Path("a.webm"), Path("b.part"), "ogg")
    assert argv[argv.index("-c:a") + 1] == "copy"
    assert argv[-3:] == ["-f", "ogg", "b.part"]
