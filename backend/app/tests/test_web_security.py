"""The web UI must not run inline scripts, so that track and playlist names can never run as code."""

import hashlib
import logging
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from app.config import settings
from app.logging_redaction import AccessLogRedactFilter
from app.main import app
from app.middleware.local_host import LocalHostMiddleware, is_local_host_header
from app.routers import ai
from app.standalone import ytdlp_updater
from app.utils.logger import setup_logger

_STATIC = Path(__file__).resolve().parent.parent / "static"
_INLINE_HANDLER = re.compile(r"""<[^>]*\son[a-z]+\s*=\s*["']""", re.IGNORECASE)


def _script_policy(path: str) -> str:
    policy = TestClient(app).get(path).headers["content-security-policy"]
    return next(part.strip() for part in policy.split(";") if part.strip().startswith("script-src"))


@pytest.mark.parametrize("path", ["/", "/static/games/zebra.html", "/api/v1/config"])
def test_policy_blocks_inline_scripts(path: str) -> None:
    assert "unsafe-inline" not in _script_policy(path)


def test_zebra_game_keeps_its_inline_script() -> None:
    """The game is one self-contained file; it may not load scripts from other sites."""
    assert _script_policy("/zebra") == "script-src 'self' 'unsafe-inline'"


def test_page_loads_its_scripts_from_this_server() -> None:
    """The page must work without internet. main.js adds Google's script only if its login is configured."""
    assert _script_policy("/") == "script-src 'self' https://accounts.google.com"
    scripts = re.findall(r'<script[^>]*\ssrc="([^"]+)"', (_STATIC / "index.html").read_text(encoding="utf-8"))
    assert any("lucide" in script for script in scripts)
    client = TestClient(app)
    for script in scripts:
        assert script.startswith("/static/")
        assert client.get(script).status_code == 200


def test_page_loads_its_styles_and_font_from_this_server() -> None:
    client = TestClient(app)
    policy = client.get("/").headers["content-security-policy"]
    assert "font-src 'self';" in policy
    assert "fonts.googleapis.com" not in policy
    page = (_STATIC / "index.html").read_text(encoding="utf-8")
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', page)
    assert len(styles) == page.count('rel="stylesheet"') == 2
    assert all(style.startswith("/static/") and client.get(style).status_code == 200 for style in styles)
    files = re.findall(r"url\(\./([^)]+)\)", (_STATIC / "vendor/inter/inter.css").read_text(encoding="utf-8"))
    assert len(files) == 8
    assert all(client.get(f"/static/vendor/inter/{name}").status_code == 200 for name in files)


def test_placeholder_cover_comes_from_this_server() -> None:
    sources = {path.name: path.read_text(encoding="utf-8") for path in (*_STATIC.glob("*.js"), _STATIC / "index.html")}
    assert not [name for name, text in sources.items() if "unsplash" in text]
    images = re.findall(r'<img[^>]*\ssrc="([^"]+)"', sources["index.html"])
    images += re.findall(r"^const FALLBACK_THUMBNAIL = '([^']+)'", sources["ui.js"], re.MULTILINE)
    assert "/static/assets/no-cover.png" in images
    client = TestClient(app)
    assert all(image.startswith("/static/") and client.get(image).status_code == 200 for image in images)


def test_policy_allows_google_login_button() -> None:
    """Google's button needs its script, its stylesheet and a frame."""
    policy = TestClient(app).get("/").headers["content-security-policy"]
    directives = {part.split()[0]: part for part in policy.split(";") if part.strip()}
    for name in ("script-src", "style-src", "frame-src", "connect-src"):
        assert "https://accounts.google.com" in directives[name]


@pytest.mark.parametrize("name", ["index.html", "api.js", "ui.js", "help.js", "settings.js", "player.js", "main.js"])
def test_no_inline_event_handlers(name: str) -> None:
    """Inline handlers would be blocked by the policy; use data-action (see ui.js) instead."""
    assert not _INLINE_HANDLER.search((_STATIC / name).read_text(encoding="utf-8"))


def test_every_action_in_the_markup_exists() -> None:
    sources = {n: (_STATIC / n).read_text(encoding="utf-8") for n in ("index.html", "ui.js", "help.js", "main.js")}
    used = set(re.findall(r'data-action="([a-z-]+)"', "".join(sources.values())))
    defined = set(re.findall(r"^    '([a-z-]+)': \(", sources["ui.js"], re.MULTILINE))
    assert used and used == defined


def test_every_help_topic_has_its_clip() -> None:
    topics = re.findall(r"^        id: '([a-z-]+)'", (_STATIC / "help.js").read_text(encoding="utf-8"), re.MULTILINE)
    files = {f"{topic}{kind}.webp" for topic in topics for kind in ("", "-still")}
    assert len(topics) == 9
    assert {path.name for path in (_STATIC / "help").iterdir()} == files
    client = TestClient(app)
    for name in files:
        response = client.get(f"/static/help/{name}")
        assert (response.status_code, response.headers["content-type"]) == (200, "image/webp")


def test_api_documentation_and_errors_are_not_public(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404

    def broken(*_: object) -> None:
        raise RuntimeError("secret path /home/user/db")

    monkeypatch.setattr("sqlmodel.Session.exec", broken)
    response = client.get("/health")
    assert (response.status_code, response.json()["checks"]["db"]) == (503, "error")


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("127.0.0.1:8000", True),
        ("localhost", True),
        ("[::1]:8000", True),
        ("192.168.1.20:8000", True),
        ("evil.example:8000", False),
        ("127.0.0.1.evil.example", False),
        ("", False),
    ],
)
def test_desktop_accepts_only_its_own_names(host: str, allowed: bool) -> None:
    assert is_local_host_header(host) is allowed


def test_desktop_middleware_rejects_foreign_hosts() -> None:
    async def inner(_scope: dict, _receive: object, send: object) -> None:
        await PlainTextResponse("ok")(_scope, _receive, send)

    client = TestClient(LocalHostMiddleware(inner))
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/", headers={"host": "localhost:8000"}).status_code == 200


def test_access_log_hides_stream_signatures() -> None:
    args = ("1.2.3.4:5", "GET", "/api/v1/tracks/stream/x?exp=1&sig=abc&uid=u", "1.1", 200)
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    assert any(isinstance(f, AccessLogRedactFilter) for f in logging.getLogger("uvicorn.access").filters)
    AccessLogRedactFilter().filter(record)
    assert "abc" not in record.getMessage()
    assert len(record.args) == 5


def test_all_modules_share_one_set_of_log_handlers() -> None:
    handlers = logging.getLogger("app").handlers
    assert setup_logger("app.somewhere.new").handlers == []
    assert logging.getLogger("app").handlers == handlers
    assert len(handlers) >= 1


def _refresh_ytdlp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, checksum: str) -> bool:
    archive = tmp_path / "yt-dlp"
    with zipfile.ZipFile(tmp_path / "source.zip", "w") as file:
        file.writestr("yt_dlp/__init__.py", "")
    data = (tmp_path / "source.zip").read_bytes()
    digest = checksum or hashlib.sha256(data).hexdigest()
    sums = f"{'0' * 64}  yt-dlp.exe\n{digest}  yt-dlp\n".encode()
    monkeypatch.setattr(ytdlp_updater, "_download", lambda url: sums if url.endswith("SUMS") else data)
    ytdlp_updater._refresh(str(tmp_path), str(archive), str(tmp_path / "stamp"), None)
    return archive.exists()


def test_ytdlp_update_requires_the_published_checksum(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert not _refresh_ytdlp(tmp_path, monkeypatch, "1" * 64)
    assert _refresh_ytdlp(tmp_path, monkeypatch, "")


def test_too_large_recordings_are_rejected(user_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(ai, "_MAX_AUDIO_BYTES", 10)
    response = user_client.post("/api/v1/ai/identify", files={"audio": ("a.wav", b"x" * 11, "audio/wav")})
    assert response.status_code == 413
