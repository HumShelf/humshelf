"""The Microsoft Store version has no hum to search."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, settings
from app.main import app
from app.services import hum_key


@pytest.fixture(autouse=True)
def _without(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Settings, "hum_search_is_available", staticmethod(lambda: False))


def test_key_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-key")
    assert Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(tmp_path)).GEMINI_API_KEY is None


@pytest.mark.usefixtures("db")
def test_web_page_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    config = TestClient(app).get("/api/v1/config").json()
    assert (config["hum_search_available"], config["hum_search_enabled"]) == (False, False)


def test_key_is_refused() -> None:
    with pytest.raises(hum_key.HumKeyError, match="no hum to search"):
        hum_key.change("AIza-key")


def test_app_starts_without_the_library() -> None:
    blocked = (
        "import importlib.util as u, sys; find = u.find_spec; "
        "u.find_spec = lambda name, *rest: None if name == 'google.genai' else find(name, *rest); "
        "sys.modules['google.genai'] = None; import app.main, app.desktop"
    )
    result = subprocess.run([sys.executable, "-c", blocked], capture_output=True, text=True,
                            cwd=Path(__file__).parents[2], timeout=60, check=False)
    assert result.returncode == 0, result.stderr
