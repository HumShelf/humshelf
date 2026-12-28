"""Folders of the Standalone Edition, and the one-time move from the app's former name.

This module must not import ``app.config``: the launcher moves the old folder before the settings, which create
the new one, are loaded.
"""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

APP_NAME = "HumShelf"
DATABASE_NAME = "humshelf.db"

# The app was called MySpotify up to version 2.9.39.
_FORMER_APP_NAME = "MySpotify"
_FORMER_AUTHOR = "iwozere"
_FORMER_DATABASE_NAME = "myspotify.db"


def data_dir() -> Path:
    """Return the per-user data folder: database, library, logs and secrets."""
    try:
        from platformdirs import user_data_dir

        return Path(user_data_dir(APP_NAME, appauthor=False))
    except ImportError:
        return Path.home() / ".humshelf"


def cache_root() -> Path:
    """Return the per-user cache folder. On Windows it is inside the data folder."""
    try:
        from platformdirs import user_cache_dir

        return Path(user_cache_dir(APP_NAME, appauthor=False))
    except ImportError:
        return Path.home() / ".humshelf" / "cache"


def database_file(folder: Path) -> Path:
    """Return the database in ``folder``. One from before the rename keeps its name, so that no data is lost."""
    current, former = folder / DATABASE_NAME, folder / _FORMER_DATABASE_NAME
    return former if former.exists() and not current.exists() else current


def _former_dirs() -> tuple[Path, Path]:
    """Return the data folder and the cache folder that versions up to 2.9.39 used."""
    try:
        from platformdirs import user_cache_dir, user_data_dir
    except ImportError:
        return Path.home() / ".myspotify", Path.home() / ".myspotify" / "cache"
    return Path(user_data_dir(_FORMER_APP_NAME, _FORMER_AUTHOR)), Path(user_cache_dir(_FORMER_APP_NAME, _FORMER_AUTHOR))


def _replace_track_folder(database: Path, moves: list[tuple[Path, Path]]) -> None:
    """Point tracks in the moved folders to their new place. The database stores full paths."""
    with closing(sqlite3.connect(database)) as connection, connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'track'").fetchone():
            return
        for old, new in moves:
            prefix = str(old) + os.sep
            connection.execute(
                "UPDATE track SET local_path = ? || substr(local_path, ?) WHERE substr(local_path, 1, ?) = ?",
                (str(new) + os.sep, len(prefix) + 1, len(prefix), prefix),
            )


def move_former_data() -> None:
    """
    Move the data of an installation from before the rename to the new folders.

    Does nothing if there is no such data, or if the new folder exists already. If the old folder cannot be moved,
    for example because the old app is still running, this start keeps using it and the next one tries again.
    """
    old_data, old_cache = _former_dirs()
    new_data, new_cache = data_dir(), cache_root()
    if os.environ.get("DATA_DIR") or not old_data.is_dir() or new_data.exists():
        return
    # Longest path first: on Windows the cache is inside the data folder.
    moves = [(old_cache, new_cache), (old_data, new_data)]
    database = database_file(old_data / "db")
    try:
        # The paths change first. If the move then fails, they are changed back.
        if database.is_file():
            _replace_track_folder(database, moves)
        try:
            new_data.parent.mkdir(parents=True, exist_ok=True)
            old_data.rename(new_data)
        except OSError:
            if database.is_file():
                _replace_track_folder(database, [(new, old) for old, new in moves])
            raise
    except (OSError, sqlite3.Error) as exc:
        print(f"[desktop] Still using the old data folder {old_data}, because it could not be moved ({exc}).")
        os.environ["DATA_DIR"] = str(old_data)
        for key, name in (("CACHE_DIR", "cache"), ("TEMP_DIR", "temp")):
            if not os.environ.get(key):
                (old_cache / name).mkdir(parents=True, exist_ok=True)
                os.environ[key] = str(old_cache / name)
        return
    print(f"[desktop] Moved your music and settings from {old_data} to {new_data}.")
    _move_separate_cache(old_cache, new_cache)


def _move_separate_cache(old: Path, new: Path) -> None:
    """Move the cache where it is not inside the data folder (macOS and Linux). Losing it costs only downloads."""
    if not old.is_dir() or new.exists():
        return
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        old.rename(new)
    except OSError as exc:
        print(f"[desktop] The old cache {old} could not be moved ({exc}). You can delete it.")
