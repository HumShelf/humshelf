"""Tests for the data folders and the move from the app's former name."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import platformdirs
import pytest

from app import config
from app.config import Settings
from app.standalone import app_dirs


@pytest.fixture(name="folders", autouse=True)
def _folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Send every platform folder to ``tmp_path``, laid out as on Windows (cache inside data)."""

    def data(name: str, appauthor: str | bool | None = None) -> str:
        return str(tmp_path / appauthor / name if isinstance(appauthor, str) else tmp_path / name)

    def cache(name: str, appauthor: str | bool | None = None) -> str:
        return os.path.join(data(name, appauthor), "Cache")

    monkeypatch.setattr(platformdirs, "user_data_dir", data)
    monkeypatch.setattr(platformdirs, "user_cache_dir", cache)
    for key in ("DATA_DIR", "CACHE_DIR", "TEMP_DIR"):
        monkeypatch.setenv(key, "")  # Restores the variables that a failed move sets.
    return {"old": tmp_path / "iwozere" / "MySpotify", "new": tmp_path / "HumShelf"}


def _create_old_installation(old: Path, elsewhere: Path) -> None:
    for name in ("db", "library", "Cache/cache"):
        (old / name).mkdir(parents=True)
    (old / "secret.key").write_text("secret", encoding="utf-8")
    (old / "library" / "a.mp3").write_bytes(b"a")
    with closing(sqlite3.connect(old / "db" / "myspotify.db")) as connection, connection:
        connection.execute("CREATE TABLE track (id TEXT, local_path TEXT)")
        connection.executemany(
            "INSERT INTO track VALUES (?, ?)",
            [
                ("library", str(old / "library" / "a.mp3")),
                ("cached", str(old / "Cache" / "cache" / "Björk_100%.opus")),
                ("elsewhere", str(elsewhere)),
                ("stream", None),
            ],
        )


def _paths(database: Path) -> dict[str, str | None]:
    with closing(sqlite3.connect(database)) as connection:
        return dict(connection.execute("SELECT id, local_path FROM track").fetchall())


def test_move_former_data_keeps_library_and_track_paths(folders: dict[str, Path], tmp_path: Path) -> None:
    old, new = folders["old"], folders["new"]
    elsewhere = tmp_path / "iwozere" / "MySpotify-music" / "b.mp3"
    _create_old_installation(old, elsewhere)

    app_dirs.move_former_data()

    assert not old.exists()
    assert (new / "secret.key").read_text(encoding="utf-8") == "secret"
    assert app_dirs.database_file(new / "db").name == "myspotify.db"
    paths = _paths(new / "db" / "myspotify.db")
    assert paths == {
        "library": str(new / "library" / "a.mp3"),
        "cached": str(new / "Cache" / "cache" / "Björk_100%.opus"),
        "elsewhere": str(elsewhere),
        "stream": None,
    }
    assert Path(str(paths["library"])).is_file()


def test_move_former_data_leaves_existing_new_folder_alone(folders: dict[str, Path], tmp_path: Path) -> None:
    _create_old_installation(folders["old"], tmp_path / "b.mp3")
    folders["new"].mkdir()
    app_dirs.move_former_data()
    assert (folders["old"] / "secret.key").exists()
    assert not list(folders["new"].iterdir())


def test_move_former_data_without_old_installation(folders: dict[str, Path]) -> None:
    app_dirs.move_former_data()
    assert not folders["new"].exists()


def test_failed_move_keeps_using_the_old_folder(
    folders: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = folders["old"]
    _create_old_installation(old, tmp_path / "b.mp3")
    before = _paths(old / "db" / "myspotify.db")

    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", refuse)
        app_dirs.move_former_data()

    assert _paths(old / "db" / "myspotify.db") == before
    assert os.environ["DATA_DIR"] == str(old)
    assert os.environ["CACHE_DIR"] == str(old / "Cache" / "cache")
    assert Settings(APP_PROFILE="standalone").DATA_DIR == str(old)
    assert not folders["new"].exists()  # Otherwise the next start would not try again.

    for key in ("DATA_DIR", "CACHE_DIR", "TEMP_DIR"):
        monkeypatch.setenv(key, "")
    app_dirs.move_former_data()  # The next start tries again.
    assert (folders["new"] / "library" / "a.mp3").is_file()


def test_standalone_settings_use_the_new_names(folders: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DATABASE_URL", "MUSIC_PATH"):
        monkeypatch.setenv(key, "")
    settings = Settings(APP_PROFILE="standalone")
    assert settings.DATABASE_URL == f"sqlite:///{(folders['new'] / 'db' / 'humshelf.db').as_posix()}"
    assert settings.MUSIC_PATH == str(folders["new"] / "library")


@pytest.mark.parametrize(("existing", "expected"), [(None, "humshelf.db"), ("myspotify.db", "myspotify.db")])
def test_server_keeps_an_existing_database(
    existing: str | None, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if existing:
        (tmp_path / existing).touch()
    monkeypatch.setattr(config, "_SERVER_DB_DIR", tmp_path)
    monkeypatch.setenv("DATABASE_URL", "")
    assert Settings(APP_PROFILE="server").DATABASE_URL == f"sqlite:///{(tmp_path / expected).as_posix()}"


def test_store_app_uses_its_own_folders(
    folders: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows deletes the folders of a Store app with the app, so the user's songs must not be there."""
    monkeypatch.setattr(app_dirs, "store_package", lambda: "HumShelf_abc")
    monkeypatch.setattr(platformdirs, "user_music_dir", lambda: str(tmp_path / "Music"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("MUSIC_PATH", "")
    monkeypatch.setenv("DATABASE_URL", "")
    folders["old"].mkdir(parents=True)
    package = tmp_path / "Local" / "Packages" / "HumShelf_abc"

    app_dirs.move_former_data()
    settings = Settings(_env_file=None, APP_PROFILE="standalone")

    assert folders["old"].is_dir() and not folders["new"].exists()
    assert settings.DATA_DIR == str(package / "LocalState")
    assert settings.CACHE_DIR == str(package / "LocalCache" / "cache")
    assert settings.MUSIC_PATH == str(tmp_path / "Music" / "HumShelf")
    assert not Path(settings.MUSIC_PATH).exists()


def test_tests_do_not_run_in_a_store_package() -> None:
    assert app_dirs.store_package() is None
