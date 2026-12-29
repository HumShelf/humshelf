"""Settings of the desktop app: phones in the network, and the key for hum to search."""

import asyncio
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import errors
from sqlmodel import Session

from app.config import Settings, settings
from app.dependencies import get_current_user
from app.main import app
from app.models import User
from app.services import hum_key, phone_access
from app.standalone import preferences

_API = "/api/v1"
_KEY = "AIza-test-key-0123456789"


@pytest.fixture(name="data")
def _data(db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Act as the desktop app, with its data in a temporary folder and without an announcement in the network."""
    monkeypatch.setattr(settings, "APP_PROFILE", "standalone")
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "LOCAL_PAIRING_PIN", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(Settings, "gemini_key_is_fixed", lambda _self: False)
    # Without this, the Windows firewall would ask about Python.
    monkeypatch.setattr(phone_access, "_ALL_NETWORK_CARDS", "127.0.0.1")
    monkeypatch.setattr(phone_access, "announce", lambda _port: None)
    monkeypatch.setattr(phone_access, "network_address", lambda: "192.168.1.20")
    monkeypatch.setattr(phone_access.network_category, "is_public", lambda address: address is not None)
    return tmp_path


@pytest.fixture(name="desktop")
def _desktop(data: Path) -> Iterator[TestClient]:
    """API client on the computer that runs the desktop app."""
    app.dependency_overrides[get_current_user] = lambda: User(id="l", username="l", email="l@example.com", role="admin")
    yield TestClient(app, client=("127.0.0.1", 50000))
    app.dependency_overrides.clear()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def test_phone_connects_with_the_pin_until_it_is_turned_off(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PHONE_ACCESS_PORT", _free_port())
    off = {"enabled": False, "fixed": False, "address": None, "pin": None, "public_network": False}
    assert phone_access.describe() == off

    await phone_access.change(True, app)
    try:
        state = phone_access.describe()
        assert state["address"] == f"http://192.168.1.20:{settings.PHONE_ACCESS_PORT}"
        assert state["public_network"] is True
        url = f"http://127.0.0.1:{settings.PHONE_ACCESS_PORT}{_API}"
        async with httpx.AsyncClient() as phone:
            assert (await phone.get(f"{url}/config")).json()["pairing_enabled"] is True
            wrong = "000000" if state["pin"] != "000000" else "111111"
            assert (await phone.post(f"{url}/auth/pair", json={"pin": wrong})).status_code == 401
            paired = await phone.post(f"{url}/auth/pair", json={"pin": state["pin"]})
            assert paired.status_code == 200
        assert preferences.load(data)["phone_access"] is True
        await phone_access.change(True, app)
        assert phone_access.describe() == state
    finally:
        await phone_access.change(False, app)

    assert (settings.LOCAL_PAIRING_PIN, preferences.load(data)["phone_access"]) == ("", False)
    async with httpx.AsyncClient() as phone:
        with pytest.raises(httpx.ConnectError):
            await phone.get(f"{url}/config")


async def test_choice_is_used_at_the_next_start_with_the_same_pin(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PHONE_ACCESS_PORT", _free_port())
    await phone_access.resume(app)
    assert phone_access.describe()["enabled"] is False
    pins = []
    preferences.save(data, phone_access=True)
    for _ in range(2):
        await phone_access.resume(app)
        pins.append(phone_access.describe()["pin"])
        await phone_access.close()
    assert len(pins[0]) == 6 and pins[0] == pins[1]
    assert preferences.load(data)["phone_access"] is True


@pytest.mark.usefixtures("data")
async def test_another_port_is_used_if_the_usual_one_is_taken(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        monkeypatch.setattr(settings, "PHONE_ACCESS_PORT", taken)
        await phone_access.change(True, app)
        address = phone_access.describe()["address"]
        await phone_access.change(False, app)
    assert address.startswith("http://192.168.1.20:") and not address.endswith(f":{taken}")


def test_launcher_setting_cannot_be_changed(desktop: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phone_access, "_launcher_port", 8000)
    monkeypatch.setattr(settings, "LOCAL_PAIRING_PIN", "246813")
    address = "http://192.168.1.20:8000"
    state = {"enabled": True, "fixed": True, "address": address, "pin": "246813", "public_network": True}
    assert desktop.get(f"{_API}/system/phone").json() == state
    assert desktop.put(f"{_API}/system/phone", json={"enabled": False}).status_code == 409


@pytest.mark.usefixtures("data")
@pytest.mark.parametrize("profile", ["server", "standalone"])
def test_song_list_needs_a_login(monkeypatch: pytest.MonkeyPatch, profile: str) -> None:
    monkeypatch.setattr(settings, "APP_PROFILE", profile)
    visitor = TestClient(app, client=("192.168.1.5", 50000))
    lists = ("search?q=a", "popular", "recent", "abcdefghijk", "abcdefghijk/related")
    assert [visitor.get(f"{_API}/tracks/{path}").status_code for path in lists] == [401] * 5
    assert visitor.post(f"{_API}/tracks/abcdefghijk/play").status_code == 401


@pytest.mark.usefixtures("data")
def test_phone_sees_the_songs_with_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    phone = TestClient(app, client=("192.168.1.5", 50000))
    monkeypatch.setattr(settings, "LOCAL_PAIRING_PIN", "246813")
    token = phone.post(f"{_API}/auth/pair", json={"pin": "246813"}).json()["access_token"]
    assert phone.get(f"{_API}/tracks/popular", headers={"Authorization": f"Bearer {token}"}).status_code == 200


@pytest.mark.parametrize("path, body", [("phone", {"enabled": True}), ("hum-key", {"key": _KEY})])
def test_only_the_computer_itself_may_see_and_change_settings(
    desktop: TestClient, monkeypatch: pytest.MonkeyPatch, path: str, body: dict
) -> None:
    phone = TestClient(app, client=("192.168.1.5", 50000))
    assert phone.get(f"{_API}/config").json()["is_desktop"] is False
    assert desktop.get(f"{_API}/config").json()["is_desktop"] is True
    assert phone.get(f"{_API}/system/{path}").status_code == 403
    assert phone.put(f"{_API}/system/{path}", json=body).status_code == 403
    monkeypatch.setattr(settings, "APP_PROFILE", "server")
    assert desktop.get(f"{_API}/system/{path}").status_code == 404
    assert desktop.put(f"{_API}/system/{path}", json=body).status_code == 404


def _google(monkeypatch: pytest.MonkeyPatch, error: Exception | None = None) -> list[str]:
    """Replace Google, and return the keys that it is asked about."""
    keys: list[str] = []

    def _client(api_key: str, **_options: object) -> SimpleNamespace:
        def _get(model: str) -> None:
            assert model == settings.GEMINI_MODEL
            keys.append(api_key)
            if error:
                raise error

        return SimpleNamespace(models=SimpleNamespace(get=_get))

    monkeypatch.setattr(hum_key.genai, "Client", _client)
    return keys


def test_key_is_checked_stored_and_removed(desktop: TestClient, data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    keys = _google(monkeypatch)
    url = f"{_API}/system/hum-key"
    assert desktop.get(url).json() == {"configured": False, "fixed": False}
    assert desktop.get(f"{_API}/config").json()["hum_search_enabled"] is False

    answer = desktop.put(url, json={"key": f"  {_KEY} "})

    assert (answer.status_code, answer.json()) == (200, {"configured": True, "fixed": False})
    assert keys == [_KEY] and settings.GEMINI_API_KEY == _KEY
    assert _KEY not in answer.text and _KEY not in desktop.get(f"{_API}/config").text
    assert desktop.get(f"{_API}/config").json()["hum_search_enabled"] is True
    stored = data / "gemini.key"
    if os.name != "nt":
        assert stored.stat().st_mode & 0o077 == 0
    desktop_settings = Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(data), GEMINI_API_KEY="")
    assert desktop_settings.GEMINI_API_KEY == _KEY

    assert desktop.put(url, json={"key": None}).json()["configured"] is False
    assert not stored.exists() and not settings.GEMINI_API_KEY


@pytest.mark.parametrize("error, text", [
    (errors.ClientError(400, {"error": {"message": f"bad {_KEY}"}}), "does not accept"),
    (errors.ClientError(429, {"error": {"message": "slow"}}), "429"),
    (httpx.ConnectError("offline"), "could not be reached"),
])
def test_wrong_key_is_not_stored(
    desktop: TestClient, data: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    error: Exception, text: str,
) -> None:
    _google(monkeypatch, error)
    answer = desktop.put(f"{_API}/system/hum-key", json={"key": _KEY})
    assert answer.status_code == 422 and text in answer.json()["message"]
    assert not settings.GEMINI_API_KEY and not (data / "gemini.key").exists()
    assert _KEY not in answer.text and _KEY not in caplog.text


@pytest.mark.parametrize("key", ["", "two words", "schlüssel"])
def test_obviously_wrong_key_is_not_sent_to_google(
    desktop: TestClient, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    keys = _google(monkeypatch)
    assert desktop.put(f"{_API}/system/hum-key", json={"key": key}).status_code == 422
    assert keys == []


def test_key_from_the_environment_wins(desktop: TestClient, data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (data / "gemini.key").write_text("stored", encoding="utf-8")
    monkeypatch.undo()
    fixed = Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(data), GEMINI_API_KEY="from-environment")
    assert (fixed.GEMINI_API_KEY, fixed.gemini_key_is_fixed()) == ("from-environment", True)
    free = Settings(_env_file=None, APP_PROFILE="standalone", DATA_DIR=str(data), GEMINI_API_KEY="")
    assert (free.GEMINI_API_KEY, free.gemini_key_is_fixed()) == ("stored", False)


def test_changes_at_the_same_time_do_not_collide(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PHONE_ACCESS_PORT", _free_port())
    monkeypatch.setattr(phone_access, "_lock", asyncio.Lock())

    async def _both() -> None:
        await asyncio.gather(phone_access.change(True, app), phone_access.change(False, app))
        assert phone_access.describe()["enabled"] is False
        await phone_access.close()

    asyncio.run(_both())
    assert preferences.load(data)["phone_access"] is False
