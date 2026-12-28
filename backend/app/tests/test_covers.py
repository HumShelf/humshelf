"""Covers of the user's own files."""

import base64
import io
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import Picture
from mutagen.id3 import APIC, ID3
from PIL import Image
from sqlmodel import Session, select

from app import indexer
from app.config import settings
from app.models import SourceType, Track
from app.services import covers
from app.services.track_service import public_track


def _picture(color: str, size: int = 900, kind: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA" if kind == "PNG" else "RGB", (size, size), color).save(buffer, kind)
    return buffer.getvalue()


def _color(key: str) -> tuple[int, ...]:
    """Return the main channel values of a stored cover, rounded because JPEG is not exact."""
    with Image.open(covers.cover_file(key)) as image:
        assert (image.format, image.mode, max(image.size)) == ("JPEG", "RGB", 600)
        pixel = image.getpixel((5, 5))
        assert isinstance(pixel, tuple)
        return tuple(round(channel / 255) for channel in pixel)


@pytest.fixture(name="album", autouse=True)
def _album(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A music folder, and an empty cache."""
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    album = tmp_path / "music" / "Album"
    album.mkdir(parents=True)
    return album


def _mp3(path: Path, *pictures: tuple[int, bytes]) -> Path:
    """Write a file with the given pictures (type, content) in its tags, followed by silent MP3 frames."""
    tags = ID3()
    for number, (kind, data) in enumerate(pictures):
        tags.add(APIC(encoding=3, mime="image/png", type=kind, desc=str(number), data=data))
    path.write_bytes(b"")
    tags.save(path)
    with path.open("ab") as file:
        file.write((b"\xff\xfb\x90\xc4" + bytes(413)) * 20)
    return path


def test_front_cover_in_the_file_wins(album: Path) -> None:
    (album / "cover.png").write_bytes(_picture("blue"))
    song = _mp3(album / "a.mp3", (4, _picture("lime")), (3, _picture("red")))
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in album.iterdir()}
    assert _color(covers.find_cover(song)) == (1, 0, 0)
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in album.iterdir()} == before


def test_folder_picture_is_used_by_priority(album: Path) -> None:
    song = _mp3(album / "a.mp3")
    assert covers.find_cover(song) == covers.NO_COVER
    (album / "back.jpg").write_bytes(_picture("lime", kind="JPEG"))
    (album / "Folder.JPG").write_bytes(_picture("blue", kind="JPEG"))
    os.utime(album, (1000, 1000))
    assert _color(covers.find_cover(song)) == (0, 0, 1)
    (album / "Cover.png").write_bytes(_picture("red"))
    os.utime(album, (2000, 2000))
    assert _color(covers.find_cover(song)) == (1, 0, 0)


def test_other_formats(monkeypatch: pytest.MonkeyPatch, album: Path) -> None:
    """Ogg and MP4 files keep their pictures in different ways."""
    picture = Picture()
    picture.type, picture.mime, picture.data = 3, "image/png", _picture("red")

    class _Ogg:
        tags = {"metadata_block_picture": [base64.b64encode(picture.write()).decode("ascii")]}

    class _Mp4(covers.MP4):
        def __init__(self) -> None:  # pylint: disable=super-init-not-called
            self.tags = {"covr": [_picture("blue")]}

    for audio, color in ((_Ogg(), (1, 0, 0)), (_Mp4(), (0, 0, 1))):
        monkeypatch.setattr(covers.mutagen, "File", lambda _path, audio=audio: audio)
        assert _color(covers.find_cover(album / "a.ogg")) == color


@pytest.mark.parametrize("damaged", [b"no picture", _picture("red")[:200], _picture("red", kind="TIFF")])
def test_damaged_and_huge_pictures_are_skipped(
    album: Path, damaged: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    song = _mp3(album / "a.mp3", (3, damaged))
    assert covers.find_cover(song) == covers.NO_COVER
    (album / "cover.png").write_bytes(_picture("blue"))
    os.utime(album, (3000, 3000))
    assert _color(covers.find_cover(song)) == (0, 0, 1)
    shutil.rmtree(Path(settings.CACHE_DIR))
    monkeypatch.setattr(covers, "_MAX_PIXELS", 1000)
    assert covers.find_cover(song) == covers.NO_COVER
    assert not list(Path(settings.CACHE_DIR).rglob("*.*"))


def test_scan_fills_covers_of_indexed_tracks(db: Session, album: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tracks from before this feature get a cover, and keep their other data. Nothing is read twice."""
    song, plain = _mp3(album / "a.mp3", (3, _picture("red"))), _mp3(album / "b.mp3")
    for path in (song, plain):
        db.add(Track(id=path.stem, title="Kept", artist="x", album="y", source_type=SourceType.local,
                     local_path=str(path)))
    db.commit()
    for path in (song, plain):
        assert indexer.scan_file(path, db)
    found = {track.id: track.cover for track in db.exec(select(Track)).all()}
    assert found["a"] and found["b"] == covers.NO_COVER
    assert {track.title for track in db.exec(select(Track)).all()} == {"Kept"}

    monkeypatch.setattr(covers, "_embedded_cover", lambda _path: pytest.fail("read again"))
    (album / "cover.png").write_bytes(_picture("blue"))
    os.utime(album, (4000, 4000))
    for path in (song, plain):
        assert indexer.scan_file(path, db)
    db.expire_all()
    track = db.get(Track, "b")
    assert track and track.cover and _color(track.cover) == (0, 0, 1)


def test_cover_is_served_and_restored(user_client: TestClient, db: Session, album: Path) -> None:
    song = _mp3(album / "a.mp3", (3, _picture("red")))
    assert indexer.scan_file(song, db)
    track = db.exec(select(Track)).one()
    url = user_client.get(f"/api/v1/tracks/{track.id}").json()["thumbnail"]
    assert url == f"/api/v1/tracks/{track.id}/cover?v={track.cover}"
    shutil.rmtree(Path(settings.CACHE_DIR))
    response = user_client.get(url)
    assert (response.status_code, response.headers["content-type"]) == (200, "image/jpeg")
    assert "immutable" in response.headers["cache-control"]
    song.unlink()
    shutil.rmtree(Path(settings.CACHE_DIR))
    assert user_client.get(url).status_code == 404
    assert user_client.get("/api/v1/tracks/unknown/cover").status_code == 404


def test_other_tracks_keep_their_thumbnail() -> None:
    video = Track(id="v", title="v", source_type=SourceType.youtube, remote_id="v", thumbnail="https://x/y.jpg")
    assert public_track(video)["thumbnail"] == "https://x/y.jpg"
    assert "cover" not in public_track(video)
    video.local_path, video.cover = "/saved.mp3", "key"
    assert public_track(video)["thumbnail"] == "/api/v1/tracks/v/cover?v=key"
    video.local_path = None
    assert public_track(video)["thumbnail"] == "https://x/y.jpg"
