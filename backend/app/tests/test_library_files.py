"""Audio formats, moved files and deleted files in the library."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from watchdog.events import DirDeletedEvent, FileDeletedEvent, FileMovedEvent

from app import indexer, watcher
from app.config import settings
from app.dependencies import get_current_user
from app.main import app
from app.models import SourceType, Track, User
from app.routers import system


class _Audio(dict):
    """Stand-in for a file opened by mutagen."""

    info = SimpleNamespace(length=61.5)


@pytest.fixture(autouse=True)
def _fake_mutagen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every file has the same artist and its own name as title."""

    def read(path: Path, easy: bool = False) -> Optional[_Audio]:
        assert easy
        if "broken" in path.name:
            return None
        return _Audio(title=[f"Björk {path.stem}"], albumartist=["Кино"], album=["LP"])

    monkeypatch.setattr(indexer.mutagen, "File", read)


def _file(folder: Path, name: str) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


@pytest.mark.parametrize("extension", ["flac", "m4a", "ogg", "opus", "FLAC"])
def test_other_formats_are_indexed(db: Session, tmp_path: Path, extension: str) -> None:
    path = _file(tmp_path, f"song.{extension}")
    assert indexer.scan_file(path, db) and indexer.scan_file(path, db)
    track = db.exec(select(Track)).one()
    assert (track.title, track.artist, track.album, track.duration) == ("Björk song", "Кино", "LP", 61)
    assert track.local_path == str(path)


def test_unsupported_files_are_skipped(db: Session, tmp_path: Path) -> None:
    assert indexer.scan_file(_file(tmp_path, "cover.jpg"), db)
    assert indexer.scan_file(_file(tmp_path, "._song.flac"), db)
    assert not indexer.scan_file(_file(tmp_path, "broken.flac"), db)
    assert db.exec(select(Track)).all() == []


def test_returning_file_gets_its_old_entry(db: Session, tmp_path: Path) -> None:
    path = _file(tmp_path / "one", "song.flac")
    indexer.scan_file(path, db)
    track_id = db.exec(select(Track)).one().id
    path.unlink()
    assert indexer.forget_missing_files(path, db) == 1

    indexer.scan_file(_file(tmp_path / "two", "song.flac"), db)
    track = db.exec(select(Track)).one()
    assert (track.id, track.is_cached) == (track_id, True)


def test_deleted_folder_affects_only_its_own_files(db: Session, tmp_path: Path) -> None:
    gone = tmp_path / "A_B"
    for name, path in (("in", gone / "1.flac"), ("similar", tmp_path / "AxB" / "1.flac")):
        db.add(Track(id=name, title=name, source_type=SourceType.local, local_path=str(path), is_cached=True))
    kept = _file(tmp_path, "A_B 2/1.flac")
    db.add(Track(id="kept", title="k", source_type=SourceType.local, local_path=str(kept), is_cached=True))
    db.commit()
    assert indexer.forget_missing_files(gone, db) == 1
    assert db.get(Track, "in").local_path is None
    assert db.get(Track, "similar").local_path and db.get(Track, "kept").local_path


def test_watcher_follows_moves_and_deletions(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "WATCHER_SETTLE_SECONDS", 0)
    old, new = tmp_path / "old.flac", _file(tmp_path, "new.flac")
    db.add(Track(id="t", title="t", source_type=SourceType.local, local_path=str(old), is_cached=True))
    db.commit()
    pending = watcher.PendingFiles()
    handler = watcher.LibraryHandler(pending)

    def path_after(event: Any, dispatch: Any) -> Optional[str]:
        dispatch(event)
        pending.process_due()
        db.expire_all()
        return db.exec(select(Track)).one().local_path

    assert path_after(FileMovedEvent(str(old), str(new)), handler.on_moved) == str(new)
    # A program that saves by deleting and writing again: the file exists when the event is handled.
    assert path_after(FileDeletedEvent(str(new)), handler.on_deleted) == str(new)
    new.unlink()
    assert path_after(DirDeletedEvent(str(tmp_path)), handler.on_deleted) is None


def test_rescan_finds_new_moved_and_deleted_files(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MUSIC_PATH", str(tmp_path))
    moved, deleted = _file(tmp_path / "a", "moved.flac"), _file(tmp_path / "a", "deleted.flac")
    indexer.rescan()
    before = {track.title: track.id for track in db.exec(select(Track)).all()}
    (tmp_path / "b").mkdir()
    moved.rename(tmp_path / "b" / "moved.flac")
    deleted.unlink()
    _file(tmp_path, "new.flac")

    indexer.rescan()

    db.expire_all()
    paths = {track.title: track.local_path for track in db.exec(select(Track)).all()}
    assert paths == {
        "Björk moved": str(tmp_path / "b" / "moved.flac"),
        "Björk deleted": None,
        "Björk new": str(tmp_path / "new.flac"),
    }
    assert db.get(Track, before["Björk moved"]) is not None
    assert indexer.count_songs(db) == 2


def test_rescan_keeps_songs_of_a_drive_that_is_not_connected(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MUSIC_PATH", str(tmp_path / "drive"))
    song = _file(tmp_path / "drive", "song.flac")
    indexer.rescan()
    song.unlink()
    indexer.rescan()
    db.expire_all()
    assert db.exec(select(Track)).one().local_path == str(song)


@pytest.mark.parametrize("role, scanning, status, started", [
    ("admin", False, 200, 1), ("admin", True, 200, 0), ("user", False, 403, 0),
])
def test_rescan_button(
    db: Session, monkeypatch: pytest.MonkeyPatch, role: str, scanning: bool, status: int, started: int
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(system, "rescan", lambda: calls.append(1))
    monkeypatch.setattr(system, "is_scanning", lambda: scanning)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: User(id="u", username="u", role=role))
    client = TestClient(app)
    assert client.post("/api/v1/system/index").status_code == status
    assert client.get("/api/v1/system/index").status_code == status
    assert len(calls) == started
