"""Unit tests for tag text repair in the library indexer."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app import indexer
from app.models import SourceType, Track


@pytest.mark.parametrize(
    "name",
    ["Björk", "Beyoncé", "Sigur Rós", "Motörhead", "Ágætis byrjun", "Für Elise", "À la claire fontaine", "É",
     "¿Qué?", "Queen", "Кино", "トロイメライ", ""],
)
def test_decode_keeps_correct_names(name: str) -> None:
    """Text that was decoded correctly is not changed."""
    assert indexer._decode_id3_text(name) == name


@pytest.mark.parametrize(
    "name",
    ["Кино", "Би-2", "ДДТ", "Ёлка", "Океан Ельзи", "Їжак", "DJ Смаш", "The Best of Кино", "Мы"],
)
def test_decode_repairs_cp1251(name: str) -> None:
    """Cyrillic stored as CP1251 but labeled Latin-1 is repaired."""
    assert indexer._decode_id3_text(name.encode("cp1251").decode("latin-1")) == name


@pytest.mark.parametrize("name", ["Кино", "Björk", "Beyoncé"])
def test_decode_repairs_utf8(name: str) -> None:
    """UTF-8 text labeled Latin-1 is repaired."""
    assert indexer._decode_id3_text(name.encode("utf-8").decode("latin-1")) == name


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Bjцrk", True), ("Mon Mec А Moi", True), ("Björk", False), ("Кино", False), ("DJ Смаш", False), (None, False)],
)
def test_damaged_latin_detection(value: str | None, expected: bool) -> None:
    """Only Latin text with stray Cyrillic letters counts as damaged."""
    assert indexer._looks_like_damaged_latin(value) is expected


def test_scan_repairs_rows_damaged_by_older_versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An already indexed row with a mixed Latin and Cyrillic word is read again; its id is kept."""

    class _FakeMp3(dict):
        info = SimpleNamespace(length=60)

    tags = _FakeMp3(TIT2=["Jóga"], TPE1=["Björk"], TALB=["Homogenic"])
    monkeypatch.setattr(indexer, "MP3", lambda *_args, **_kwargs: tags)
    monkeypatch.setattr(indexer, "_skip_transient_storage_path", lambda _path: False)
    path = tmp_path / "joga.mp3"
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Track(id="t1", title="Jуga", artist="Bjцrk", album="Homogenic",
                          source_type=SourceType.local, local_path=str(path)))
        session.commit()
        assert indexer.scan_file(path, session) is True
        track = session.exec(select(Track)).one()
        assert (track.id, track.title, track.artist) == ("t1", "Jóga", "Björk")


def test_scan_continues_after_failed_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A database error for one file does not make the following files fail."""

    class _FakeMp3(dict):
        info = SimpleNamespace(length=60)

    ids = iter(["same", "same", "other"])
    monkeypatch.setattr(indexer.uuid, "uuid4", lambda: next(ids))
    monkeypatch.setattr(indexer, "MP3", lambda *_args, **_kwargs: _FakeMp3(TIT2=["Title"]))
    monkeypatch.setattr(indexer, "_skip_transient_storage_path", lambda _path: False)
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        results = [indexer.scan_file(tmp_path / f"{number}.mp3", session) for number in range(3)]
        assert results == [True, False, True]
        assert {track.id for track in session.exec(select(Track))} == {"same", "other"}
