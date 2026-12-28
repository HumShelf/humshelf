"""Shared test setup. The environment is set before ``app`` is imported, so that tests never touch the
developer's own database, library or keys from ``.env``."""

import os
import shutil
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

_ROOT = Path(tempfile.mkdtemp(prefix="humshelf-tests-"))
_FOLDERS = {"MUSIC_PATH": "library", "CACHE_DIR": "cache", "TEMP_DIR": "temp"}
for _name in _FOLDERS.values():
    (_ROOT / _name).mkdir()
os.environ.update(
    {key: str(_ROOT / name) for key, name in _FOLDERS.items()},
    APP_PROFILE="server",
    DATABASE_URL=f"sqlite:///{(_ROOT / 'test.db').as_posix()}",
    YOUTUBE_ENABLED="true",
    JWT_SECRET="test-secret-with-at-least-32-characters",
    **{
        key: ""
        for key in (
            "ADMIN_EMAILS", "ADMIN_USER_IDS", "ALLOWED_EMAILS", "TRUSTED_PROXIES", "DOMAIN", "PUBLIC_API_BASE_URL",
            "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GROQ_API_KEY", "GEMINI_API_KEY", "YTDLP_COOKIES_FILE",
            "YTDLP_EXTRA_ARGS", "STREAM_URL_SIGNING_SECRET",
        )
    },
)

# pylint: disable=wrong-import-position
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, delete  # noqa: E402

from app.db import engine, init_db  # noqa: E402
from app.dependencies import get_current_user, get_optional_user  # noqa: E402
from app.limiter_ext import limiter  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.services.login_guard import login_guard  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _temporary_environment() -> Iterator[None]:
    """Create the test database, and remove everything at the end."""
    init_db()
    yield
    engine.dispose()
    shutil.rmtree(_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_login_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test without rate limits and without locked accounts."""
    monkeypatch.setattr(limiter, "enabled", False)
    login_guard.clear()


@pytest.fixture
def db() -> Iterator[Session]:
    """Session on the app's own (temporary) database, emptied after the test."""
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in reversed(SQLModel.metadata.sorted_tables):
            session.execute(delete(table))
        session.commit()


@pytest.fixture
def user_client(db: Session) -> Iterator[TestClient]:
    """API client logged in as user ``u1``, using the app's own database sessions."""
    db.add(User(id="u1", username="u1", email="u1@example.com"))
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: User(id="u1", username="u1", email="u1@example.com")
    app.dependency_overrides[get_optional_user] = app.dependency_overrides[get_current_user]
    yield TestClient(app)
    app.dependency_overrides.clear()
