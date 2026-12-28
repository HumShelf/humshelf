"""First start of a server without any settings."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings, settings
from app.db import ensure_admin_roles
from app.main import app
from app.services import yt_resolver

_API = "/api/v1"


def _settings(folder: Path, secret: str = "") -> Settings:
    return Settings(_env_file=None, DATABASE_URL=f"sqlite:///{(folder / 'x.db').as_posix()}", JWT_SECRET=secret)


@pytest.mark.parametrize("secret", ["", "your_random_jwt_secret_here"])
def test_login_secret_is_created_once(tmp_path: Path, secret: str) -> None:
    """The example value of older versions is public, so it counts as missing."""
    first = _settings(tmp_path, secret).JWT_SECRET
    assert len(first) == 64
    assert _settings(tmp_path, secret).JWT_SECRET == first
    assert (tmp_path / "secret.key").read_text(encoding="utf-8") == first
    assert _settings(tmp_path, "my-own-secret-with-more-than-32-characters").JWT_SECRET.startswith("my-own")


def test_login_secret_without_a_folder_is_still_random(tmp_path: Path) -> None:
    with pytest.warns(UserWarning, match="JWT_SECRET"):
        first = _settings(tmp_path / "missing").JWT_SECRET
    with pytest.warns(UserWarning, match="JWT_SECRET"):
        assert _settings(tmp_path / "missing").JWT_SECRET != first
    assert len(first) == 64


@pytest.mark.usefixtures("db")
def test_first_account_is_created_in_the_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    assert client.get(f"{_API}/config").json()["setup_required"] is True
    body = {"username": "me", "password": "password-1"}
    created = client.post(f"{_API}/auth/register", json=body)
    assert (created.status_code, created.json()["email"]) == (200, "me@humshelf.local")
    assert client.get(f"{_API}/config").json()["setup_required"] is False
    assert client.post(f"{_API}/auth/token", data=body).status_code == 200
    assert client.post(f"{_API}/auth/register", json={**body, "username": "you"}).status_code == 403
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", True)
    second = client.post(f"{_API}/auth/register", json={**body, "username": "you"})
    assert (created.json()["role"], second.status_code, second.json()["role"]) == ("admin", 200, "user")


def test_owner_stays_admin_after_a_restart(db: Session) -> None:
    body = {"username": "me", "password": "password-1"}
    client = TestClient(app)
    client.post(f"{_API}/auth/register", json=body)
    ensure_admin_roles()
    token = client.post(f"{_API}/auth/token", data=body).json()["access_token"]
    scan = client.get(f"{_API}/system/index", headers={"Authorization": f"Bearer {token}"})
    assert (scan.status_code, scan.json()) == (200, {"scanning": False, "songs": 0})


def test_desktop_needs_no_account(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_PROFILE", "standalone")
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get(f"{_API}/config").json()["setup_required"] is False


def test_missing_cookies_file_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """yt-dlp would try to create it, and fail where the app may not write."""
    cookies = tmp_path / "cookies.txt"
    monkeypatch.setattr(settings, "YTDLP_COOKIES_FILE", str(cookies))
    assert yt_resolver._cookies_file() is None
    cookies.touch()
    assert yt_resolver._cookies_file() == str(cookies)
