"""With YouTube turned off, nothing is loaded from it, and everything that is on disk still works."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import Settings, settings
from app.dependencies import get_current_user
from app.main import app
from app.models import SourceType, Track, User
from app.routers import ai as ai_router
from app.routers import tracks as tracks_router
from app.services import library_import, streamer, ytmusic
from app.standalone import preferences, ytdlp_updater

_URL = "/api/v1/system/youtube"
_VIDEO = "abcdefghijk"


@pytest.fixture(name="off")
def _off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn YouTube off, and fail the test if anything still tries to use it."""

    def _refuse(*_args: object, **_kwargs: object) -> None:
        pytest.fail("YouTube was used")

    monkeypatch.setattr(settings, "YOUTUBE_ENABLED", False)
    monkeypatch.setattr(ytmusic, "client", _refuse)
    monkeypatch.setattr(streamer, "resolver_resolve", _refuse)
    monkeypatch.setattr(streamer, "_create_pipeline", _refuse)
    monkeypatch.setattr(library_import.httpx, "Client", _refuse)


def _video(track_id: str = "v", **fields: object) -> Track:
    return Track(**{"id": track_id, "title": "Song", "artist": "Band", "source_type": SourceType.youtube,
                    "remote_id": _VIDEO, "thumbnail": "https://i.ytimg.com/a.jpg", **fields})


def _saved(tmp_path: Path, **fields: object) -> Track:
    path = tmp_path / "saved.mp3"
    path.write_bytes(b"\xff\xfb" + bytes(200 * 1024))
    return _video("s", remote_id="saved123456", local_path=str(path), is_cached=True, **fields)


def _stream(client: TestClient, track_id: str) -> object:
    grant = client.post("/api/v1/tracks/stream/grant", json={"track_id": track_id})
    return client.get(grant.json()["stream_url"])


def test_default_is_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YOUTUBE_ENABLED")
    assert Settings(_env_file=None).YOUTUBE_ENABLED is False
    desktop = Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(tmp_path))
    assert (desktop.YOUTUBE_ENABLED, desktop.youtube_is_fixed()) == (False, False)
    preferences.save(tmp_path, youtube=True)
    assert Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(tmp_path)).YOUTUBE_ENABLED is True
    monkeypatch.setenv("YOUTUBE_ENABLED", "false")
    desktop = Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(tmp_path))
    assert (desktop.YOUTUBE_ENABLED, desktop.youtube_is_fixed()) == (False, True)


@pytest.mark.usefixtures("off")
def test_only_songs_on_disk_are_listed(user_client: TestClient, db: Session, tmp_path: Path) -> None:
    db.add(_video())
    db.add(_saved(tmp_path))
    db.commit()
    for address in ("search?q=song", "recent", "popular"):
        found = user_client.get(f"/api/v1/tracks/{address}").json()
        assert [(track["id"], track["thumbnail"]) for track in found] == [("s", None)], address
    assert user_client.get(f"/api/v1/tracks/{_VIDEO}/related").json() == []
    assert user_client.get("/api/v1/tracks/unknown1234").status_code == 404
    assert user_client.get("/api/v1/config").json()["youtube_enabled"] is False


@pytest.mark.usefixtures("off")
def test_songs_on_disk_play_and_others_explain_why_not(user_client: TestClient, db: Session, tmp_path: Path) -> None:
    db.add(_video())
    db.add(_saved(tmp_path))
    db.commit()
    assert _stream(user_client, "s").status_code == 200
    refused = _stream(user_client, "v")
    assert refused.status_code == 403
    assert "turned off" in refused.json()["message"]
    assert user_client.post("/api/v1/tracks/v/prefetch").json() == {"status": "skipped"}
    assert user_client.post("/api/v1/tracks/v/save-to-library").status_code == 403


@pytest.mark.usefixtures("off")
async def test_download_gives_up_immediately() -> None:
    assert await streamer.download_to_cache(_VIDEO, timeout_sec=30) is False


@pytest.mark.usefixtures("off")
def test_ai_shuffle_uses_the_library(user_client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _suggest(_context: list) -> list:
        return [{"artist": "Björk", "title": "Jóga"}, {"artist": "Nobody", "title": "Missing"}]

    monkeypatch.setattr(tracks_router, "get_ai_suggestions", _suggest)
    db.add(Track(id="a", title="First", artist="X", source_type=SourceType.local, local_path="/a.mp3"))
    db.add(Track(id="b", title="Joga (Live)", artist="Bjork", source_type=SourceType.local, local_path="/b.mp3"))
    db.commit()
    found = user_client.post("/api/v1/tracks/ai-shuffle", json={"track_ids": ["a"]}).json()
    assert [track["id"] for track in found] == ["b"]
    assert len(db.exec(select(Track)).all()) == 2


@pytest.mark.usefixtures("off")
def test_hum_to_search_still_names_the_song(user_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _identify(_audio: bytes, _mime: str) -> dict:
        return {"artist": "Band", "title": "Song", "confidence": 99}

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(ai_router, "identify_melody", _identify)
    answer = user_client.post("/api/v1/ai/identify", files={"audio": ("a.wav", b"x", "audio/wav")}).json()
    assert (answer["title"], answer["remote_id"]) == ("Song", None)


@pytest.fixture(name="desktop")
def _desktop(db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """API client on the computer that runs the desktop app, with YouTube off."""
    monkeypatch.setattr(settings, "APP_PROFILE", "standalone")
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "YOUTUBE_ENABLED", False)
    monkeypatch.setattr(Settings, "youtube_is_fixed", lambda _self: False)
    monkeypatch.setattr(ytdlp_updater, "prepare_ytdlp", lambda _folder: None)
    app.dependency_overrides[get_current_user] = lambda: User(id="l", username="l", email="l@example.com", role="admin")
    yield TestClient(app, client=("127.0.0.1", 50000))
    app.dependency_overrides.clear()


def test_desktop_choice_is_used_at_once_and_stored(desktop: TestClient, tmp_path: Path) -> None:
    preferences.save(tmp_path, music_folder="/m")
    assert desktop.get(_URL).json() == {"enabled": False, "fixed": False}
    assert desktop.put(_URL, json={"enabled": True}).json() == {"enabled": True, "fixed": False}
    assert settings.YOUTUBE_ENABLED is True
    stored = json.loads((tmp_path / "preferences.json").read_text(encoding="utf-8"))
    assert stored == {"music_folder": "/m", "youtube": True}


def test_choice_is_refused_elsewhere(desktop: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Settings, "youtube_is_fixed", lambda _self: True)
    assert desktop.put(_URL, json={"enabled": True}).status_code == 409
    phone = TestClient(app, client=("192.168.1.5", 50000))
    assert phone.put(_URL, json={"enabled": True}).status_code == 403
    monkeypatch.setattr(settings, "APP_PROFILE", "server")
    assert desktop.put(_URL, json={"enabled": True}).status_code == 404
    assert settings.YOUTUBE_ENABLED is False


def test_build_without_youtube_cannot_turn_it_on(
    desktop: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Microsoft Store version has no parts for YouTube."""
    monkeypatch.setattr(Settings, "youtube_is_available", staticmethod(lambda: False))
    monkeypatch.setenv("YOUTUBE_ENABLED", "true")
    assert Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(tmp_path)).YOUTUBE_ENABLED is False
    refused = desktop.put(_URL, json={"enabled": True})
    assert refused.status_code == 409 and "only your own music" in refused.json()["message"]
    assert desktop.get("/api/v1/config").json()["youtube_available"] is False
    assert settings.YOUTUBE_ENABLED is False


def test_app_starts_without_the_parts_for_youtube() -> None:
    """They are missing in the Microsoft Store version, so no module may need them when it is imported."""
    missing = ["yt_dlp", "ytmusicapi", "app.standalone.ytdlp_updater"]
    blocked = f"import sys; sys.modules.update(dict.fromkeys({missing})); "
    result = subprocess.run([sys.executable, "-c", blocked + "import app.main, app.desktop"], capture_output=True,
                            text=True, cwd=Path(__file__).parents[2], timeout=60, check=False)
    assert result.returncode == 0, result.stderr
