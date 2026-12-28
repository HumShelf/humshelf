"""Choice of the music folder in the desktop app."""

import os
import threading
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import indexer, watcher
from app.config import Settings, settings
from app.dependencies import get_current_user
from app.main import app
from app.models import SourceType, Track, User
from app.services import cache_manager, library_import, music_folder, streamer
from app.standalone import preferences

_URL = "/api/v1/system/music-folder"


@pytest.fixture(name="data")
def _data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Act as the desktop app, with its data in a temporary folder. Scans do not start by themselves."""
    data = tmp_path / "data"
    (data / "library").mkdir(parents=True)
    monkeypatch.setenv("MUSIC_PATH", "")
    monkeypatch.setattr(settings, "APP_PROFILE", "standalone")
    monkeypatch.setattr(settings, "DATA_DIR", str(data))
    monkeypatch.setattr(settings, "MUSIC_PATH", str(data / "library"))
    monkeypatch.setattr(indexer, "run_indexer", lambda: None)
    monkeypatch.setattr(music_folder, "_picker", None)
    return data


@pytest.fixture(name="client")
def _client(db: Session) -> Iterator[TestClient]:
    """API client of the local user, on the computer that runs the app."""
    app.dependency_overrides[get_current_user] = lambda: User(id="l", username="l", email="l@example.com", role="admin")
    yield TestClient(app, client=("127.0.0.1", 50000))
    app.dependency_overrides.clear()


def _local(track_id: str, path: Path, **fields: object) -> Track:
    return Track(id=track_id, title=track_id, local_path=str(path), is_cached=True,
                 **{"source_type": SourceType.local, **fields})


def test_choice_is_stored_and_used_at_the_next_start(data: Path, client: TestClient, tmp_path: Path) -> None:
    music = tmp_path / "Müsic"
    music.mkdir()
    before = client.get(_URL).json()
    assert (before["is_own"], before["chosen"], before["fixed"], before["can_browse"]) == (True, False, False, False)

    after = client.put(_URL, json={"path": f' "{music}" '}).json()

    assert (after["path"], after["is_own"], after["chosen"], after["available"]) == (str(music), False, True, True)
    assert Settings(APP_PROFILE="standalone", DATA_DIR=str(data), MUSIC_PATH="").MUSIC_PATH == str(music)
    assert client.put(_URL, json={"path": None}).json()["is_own"] is True
    assert Settings(APP_PROFILE="standalone", DATA_DIR=str(data), MUSIC_PATH="").MUSIC_PATH == str(data / "library")
    assert preferences.load(data) == {"music_folder": None}


@pytest.mark.parametrize("path", ["", "  ", "Music", "missing"])
def test_unusable_folder_is_refused(data: Path, client: TestClient, tmp_path: Path, path: str) -> None:
    response = client.put(_URL, json={"path": str(tmp_path / path) if path == "missing" else path})
    assert response.status_code == 422
    assert response.json()["message"]
    assert settings.MUSIC_PATH == str(data / "library")
    assert preferences.load(data) == {}


def test_environment_variable_wins(
    data: Path, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSIC_PATH", str(tmp_path))
    assert client.get(_URL).json()["fixed"] is True
    assert client.put(_URL, json={"path": str(tmp_path)}).status_code == 422
    preferences.save(data, music_folder="/other")
    chosen = Settings(APP_PROFILE="standalone", DATA_DIR=str(data), MUSIC_PATH=str(tmp_path))
    assert chosen.MUSIC_PATH == str(tmp_path)


def test_only_the_desktop_itself_may_choose(
    data: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = TestClient(app, client=("192.168.1.20", 50000))
    calls = (("GET", _URL), ("PUT", _URL), ("POST", f"{_URL}/browse"))
    for method, url in calls:
        assert phone.request(method, url, json={"path": None}).status_code == 403
    monkeypatch.setattr(settings, "APP_PROFILE", "server")
    for method, url in calls:
        assert client.request(method, url, json={"path": None}).status_code == 404


def test_browse_returns_the_choice(data: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.post(f"{_URL}/browse").status_code == 409
    monkeypatch.setattr(music_folder, "_picker", lambda start: f"{start}/chosen")
    assert client.post(f"{_URL}/browse").json() == {"path": f"{data / 'library'}/chosen"}
    monkeypatch.setattr(music_folder, "_picker", lambda _start: None)
    assert client.post(f"{_URL}/browse").json() == {"path": None}


def test_damaged_preferences_count_as_empty(tmp_path: Path) -> None:
    for text in ("", "{", "[1]", "null"):
        (tmp_path / "preferences.json").write_text(text, encoding="utf-8")
        assert preferences.load(tmp_path) == {}


def test_tracks_of_former_folders_are_hidden(
    data: Path, db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app's own folder always counts. Saved YouTube tracks keep their file."""
    monkeypatch.setattr(settings, "MUSIC_PATH", str(tmp_path / "new"))
    old = tmp_path / "old"
    db.add_all([
        _local("new", tmp_path / "new" / "a.mp3"), _local("own", data / "library" / "a.mp3"),
        _local("old", old / "a.mp3"), _local("similar", tmp_path / "new2" / "a.mp3"),
        _local("saved", old / "b.mp3", source_type=SourceType.youtube, remote_id="vid"),
    ])
    db.commit()
    assert indexer.hide_other_folders(db) == 2
    db.expire_all()
    hidden = {track.id for track in db.exec(select(Track)).all() if track.local_path is None}
    assert hidden == {"old", "similar"}


def test_scan_stops_when_the_folder_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(3):
        (tmp_path / f"{number}.mp3").write_bytes(b"x")
    scanned: list[Path] = []
    monkeypatch.setattr(indexer, "scan_file", lambda path, _session: scanned.append(path))
    indexer.scan_library(str(tmp_path), lambda: len(scanned) < 1)
    assert len(scanned) == 1


def test_watcher_follows_the_choice(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing folder is not created; it is read once it appears."""
    missing, other = tmp_path / "usb", tmp_path / "other"
    other.mkdir()
    events: list[str] = []
    done = threading.Event()

    def watch(folder: str) -> None:
        events.append(f"watch {Path(folder).name}")
        if folder == str(other):
            done.set()
            threading.Event().wait()
        settings.MUSIC_PATH = str(other)

    def wait(_seconds: float) -> None:
        assert not missing.exists()
        missing.mkdir()

    monkeypatch.setattr(settings, "MUSIC_PATH", str(missing))
    monkeypatch.setattr(watcher, "start_watcher", watch)
    monkeypatch.setattr(watcher, "run_indexer", lambda: events.append("scan"))
    monkeypatch.setattr(watcher, "time", type("Clock", (), {"sleep": staticmethod(wait)}))
    threading.Thread(target=watcher.follow_library, daemon=True).start()
    assert done.wait(5)
    assert events == ["scan", "watch usb", "watch other"]


def test_playing_never_touches_files_of_the_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also not in a folder that was chosen before. Only the app's own cache files get a new date."""
    monkeypatch.setattr(cache_manager, "CACHE_DIR", tmp_path / "cache")
    song, cached = tmp_path / "old" / "song.mp3", tmp_path / "cache" / "vid.mp3"
    for path in (song, cached):
        path.parent.mkdir()
        path.write_bytes(b"x")
        os.utime(path, (1_000_000, 1_000_000))
        streamer.get_local_stream(str(path))
    assert song.stat().st_mtime == 1_000_000
    assert cached.stat().st_mtime > 1_000_000
    assert library_import.is_in_library(_local("t", song)) and not library_import.is_in_library(_local("t", cached))
