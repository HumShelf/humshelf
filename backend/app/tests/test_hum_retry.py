"""Hum to search while Google is overloaded."""

from typing import Iterator, Union

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from app.config import settings
from app.dependencies import get_current_user
from app.limiter_ext import limiter
from app.main import app
from app.models import User
from app.routers import ai
from app.services import ai_identify

_BUSY = errors.ServerError(503, {"error": {"message": "high demand"}})
_BROKEN = errors.ServerError(500, {"error": {"message": "internal"}})
_SONG = '{"artist": "Deep Purple", "title": "Smoke on the Water", "confidence": 90}'


@pytest.fixture(name="client")
def _client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "IDENTIFY_BUSY_DELAY_SEC", 0)
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(ai, "search_youtube", lambda *_args: [])
    ai_identify.forget_failures()
    app.dependency_overrides[get_current_user] = lambda: User(id="u", username="u", email="u@example.com")
    yield TestClient(app)
    app.dependency_overrides.clear()
    ai_identify.forget_failures()


def _google_answers(monkeypatch: pytest.MonkeyPatch, *answers: Union[str, Exception]) -> list[bytes]:
    """Let Google give these answers in turn. Returns the recordings that it receives."""
    received: list[bytes] = []

    def call(audio: bytes, _mime: str) -> str:
        received.append(audio)
        answer = answers[min(len(received), len(answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ai_identify, "_call_gemini_sync", call)
    return received


def _hum(client: TestClient) -> tuple[int, dict]:
    response = client.post("/api/v1/ai/identify", files={"audio": ("hum.webm", b"melody", "audio/webm")})
    return response.status_code, response.json()


def test_same_recording_is_sent_again(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = _google_answers(monkeypatch, _BUSY, _BUSY, _SONG)
    status, body = _hum(client)
    assert (status, body["title"], received) == (200, "Smoke on the Water", [b"melody"] * 3)


def test_message_says_that_google_is_busy(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = _google_answers(monkeypatch, _BUSY)
    status, body = _hum(client)
    assert (status, len(received)) == (503, 3)
    assert body["message"] == "Google's service is busy right now. Try again in a minute."


def test_other_errors_are_not_repeated(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = _google_answers(monkeypatch, _BROKEN)
    assert _hum(client)[0] == 502
    assert len(received) == 1


def test_pause_after_three_failures_has_a_readable_message(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = _google_answers(monkeypatch, _BROKEN)
    for _ in range(3):
        _hum(client)
    status, body = _hum(client)
    assert (status, len(received)) == (503, 3)
    assert body["message"] == "Hum to search failed several times. Try again in a minute."
