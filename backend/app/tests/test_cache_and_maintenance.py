"""Size limits of the audio cache, housekeeping and duplicate downloads."""

import asyncio
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlmodel import Session, select

from app.config import settings
from app.models import PlayHistory, RefreshToken, SourceType, Track, User
from app.services import cache_manager, streamer
from app.services.maintenance import delete_expired_rows


def test_least_recently_played_files_are_removed(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_manager, "TEMP_DIR", tmp_path)
    monkeypatch.setattr(settings, "TEMP_MAX_SIZE_GB", 250 / 1024**3)
    for age, name in enumerate(["new", "used", "old", "oldest"]):
        path = tmp_path / f"{name}.webm"
        path.write_bytes(b"x" * 100)
        os.utime(path, (1_000_000 - age, 1_000_000 - age))
        db.add(Track(id=name, title=name, source_type=SourceType.youtube, remote_id=name,
                     local_path=str(path), is_cached=True))
    (tmp_path / "busy.webm.1234.download").write_bytes(b"x" * 500)
    db.commit()
    cache_manager.mark_used(str(tmp_path / "used.webm"))

    cache_manager.enforce_cache_limits()

    assert sorted(p.name for p in tmp_path.iterdir()) == ["busy.webm.1234.download", "new.webm", "used.webm"]
    db.expire_all()
    cached = {t.id: (t.is_cached, t.local_path is None) for t in db.exec(select(Track)).all()}
    assert cached["old"] == cached["oldest"] == (False, True)
    assert cached["new"] == cached["used"] == (True, False)


def test_zero_means_no_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache_manager, "TEMP_DIR", tmp_path)
    monkeypatch.setattr(settings, "TEMP_MAX_SIZE_GB", 0)
    for name in ("a.webm", "b.webm"):
        (tmp_path / name).write_bytes(b"x")
    cache_manager.enforce_cache_limits()
    assert len(list(tmp_path.iterdir())) == 2


def test_expired_rows_are_deleted(db: Session) -> None:
    now = datetime.now(timezone.utc)
    db.add(User(id="u", username="u", email="u@example.com"))
    db.add(Track(id="t", title="t", source_type=SourceType.local))
    db.commit()
    for days in (1, 400):
        db.add(PlayHistory(user_id="u", track_id="t", played_at=now - timedelta(days=days)))
        db.add(RefreshToken(id=str(days), user_id="u", token_hash=str(days), expires_at=now + timedelta(days=2 - days)))
    db.commit()
    assert delete_expired_rows(db) == (1, 1)
    assert [row.id for row in db.exec(select(RefreshToken)).all()] == ["1"]


def test_play_during_prefetch_downloads_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The download is claimed before the slow resolve step, so a play in that window joins it."""
    monkeypatch.setattr(streamer, "TEMP_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(streamer, "PERSISTENT_CACHE_DIR", str(tmp_path / "persistent"))
    monkeypatch.setattr(streamer.shutil, "which", lambda name: name)
    started: list[str] = []

    async def slow_resolve(_video_id: str) -> None:
        await asyncio.sleep(0.1)

    def pipeline(track_id: str, _resolved: Any, event: threading.Event) -> tuple[Iterator[bytes], str]:
        started.append(track_id)

        def generate() -> Iterator[bytes]:
            yield b"x"
            (tmp_path / f"{track_id}.webm").write_bytes(b"x" * 200_000)
            streamer._release_download(track_id, event)

        return generate(), "audio/webm"

    monkeypatch.setattr(streamer, "resolver_resolve", slow_resolve)
    monkeypatch.setattr(streamer, "_create_pipeline", pipeline)

    async def run() -> list[Any]:
        return await asyncio.gather(streamer.prefetch_youtube("vid00001"), streamer.stream_youtube("vid00001"))

    status, response = asyncio.run(run())
    assert status == streamer.PrefetchStatus.STARTED
    assert response.path.endswith("vid00001.webm")
    assert started == ["vid00001"]
    assert streamer._active_downloads == {}


def test_failed_resolve_frees_the_track(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(streamer, "TEMP_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(streamer.shutil, "which", lambda name: name)

    async def broken(_video_id: str) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(streamer, "resolver_resolve", broken)
    for call in (streamer.stream_youtube, streamer.prefetch_youtube):
        with pytest.raises(RuntimeError):
            asyncio.run(call("vid00002"))
        assert streamer._active_downloads == {}


def test_each_attempt_writes_its_own_file() -> None:
    first, second = streamer._partial_path("/t/a.webm"), streamer._partial_path("/t/a.webm")
    assert first != second
    assert first.endswith(".download")
