"""The web UI offers AI radio only with a Groq key."""

from typing import Optional

import pytest
from fastapi.testclient import TestClient

from app.config import settings


@pytest.mark.parametrize(("key", "expected"), [("gsk-key", True), ("", False), (None, False)])
def test_web_page_is_told_whether_there_is_a_key(
    user_client: TestClient, monkeypatch: pytest.MonkeyPatch, key: Optional[str], expected: bool
) -> None:
    monkeypatch.setattr(settings, "GROQ_API_KEY", key)
    response = user_client.get("/api/v1/config")
    assert response.json()["ai_radio_enabled"] is expected
    assert "gsk-key" not in response.text
