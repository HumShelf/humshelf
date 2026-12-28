"""Choices the user makes in the desktop app, stored as a small JSON file in the data folder.

This module must not import ``app.config``, which reads the choices from here.
"""

import json
from pathlib import Path
from typing import Any

_FILE_NAME = "preferences.json"
# The folder with the user's music, or null for the app's own folder. Missing until the user has chosen.
MUSIC_FOLDER = "music_folder"
# True if the user turned YouTube on.
YOUTUBE = "youtube"
# True if phones in the same network may connect.
PHONE_ACCESS = "phone_access"


def load(data_dir: Path) -> dict[str, Any]:
    """Return the stored choices. A missing or damaged file counts as empty."""
    try:
        values = json.loads((data_dir / _FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return values if isinstance(values, dict) else {}


def save(data_dir: Path, **changes: Any) -> None:
    """
    Store choices and keep the others.

    Raises:
        OSError: If the file cannot be written.
    """
    path = data_dir / _FILE_NAME
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps({**load(data_dir), **changes}, indent=2, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)
