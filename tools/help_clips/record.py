"""
Record the clips of the Help page with a demo library, in a temporary folder.

Needs FFmpeg, and in the Python that runs it: ``pip install playwright pillow`` and ``playwright install chromium``.
HumShelf itself runs in the project's ``.venv``. From the repository root:

    python tools/help_clips/record.py                 # all clips
    python tools/help_clips/record.py find-and-play   # only this one
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import demo_library
from clips import CLIPS, Clip
from playwright.sync_api import Browser, sync_playwright
from recorder import POINTER, VIEW, Recorder

_REPO = Path(__file__).resolve().parents[2]
_BROWSER_OPTIONS = [
    "--autoplay-policy=no-user-gesture-required", "--mute-audio",
    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _start_app(folder: Path, port: int) -> subprocess.Popen:
    """Start the desktop edition, away from the real data of the user."""
    python = _REPO / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    data = folder / "data"
    for name in ("cache", "temp", "library"):
        (data / name).mkdir(parents=True)
    environment = {
        **os.environ, "APP_PROFILE": "standalone", "DATA_DIR": str(data), "MUSIC_PATH": "",
        "DATABASE_URL": f"sqlite:///{(data / 'demo.db').as_posix()}", "CACHE_DIR": str(data / "cache"),
        "TEMP_DIR": str(data / "temp"), "YOUTUBE_ENABLED": "false", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
        # Never used, because the clip about humming brings its own answer. Without a key, Settings would open.
        "GEMINI_API_KEY": "only-for-recording", "GROQ_API_KEY": "", "JWT_SECRET": "only-for-recording-the-help-clips",
        # Only the button finds the new song in the clip about it.
        "WATCHER_SETTLE_SECONDS": "3600",
    }
    with open(folder / "app.log", "w", encoding="utf-8") as log:
        return subprocess.Popen(
            [str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=_REPO / "backend", env=environment, stdout=log, stderr=subprocess.STDOUT,
        )


def _call(url: str, method: str = "GET", token: str = "", body: object = None) -> dict:
    """Send a request to HumShelf and return its answer."""
    request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode())
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def _wait_until_ready(app: subprocess.Popen, url: str) -> None:
    for _ in range(80):
        if app.poll() is not None:
            break
        try:
            _call(f"{url}/health")
            return
        except (urllib.error.URLError, OSError):
            time.sleep(0.4)
    raise SystemExit("HumShelf did not start")


def _choose_folder(url: str, music: Path) -> None:
    """Choose the music folder and wait until it is read."""
    api = f"{url}/api/v1"
    token = _call(f"{api}/auth/local", "POST")["access_token"]
    _call(f"{api}/system/music-folder", "PUT", token, {"path": str(music)})
    songs = len(list(music.rglob("*.mp3")))
    while _call(f"{api}/system/index", token=token) != {"scanning": False, "songs": songs}:
        time.sleep(0.3)


def _record(browser: Browser, name: str, clip: Clip, folder: Path, output: Path) -> None:
    """Record one clip with its own copy of the app's data."""
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    music = folder / "Music"
    app = _start_app(folder, port)
    page = browser.new_page(viewport={"width": VIEW[0], "height": VIEW[1]})
    try:
        _wait_until_ready(app, url)
        page.on("pageerror", lambda error: print(f"{name}: page error: {error}", file=sys.stderr))
        page.add_init_script(POINTER)
        if clip.prepare:
            clip.prepare(page, music)
        if not clip.first_start:
            _choose_folder(url, music)
        page.goto(url)
        # The version would soon be out of date.
        page.add_style_tag(content="#app-version { visibility: hidden; }")
        if not clip.first_start:
            page.locator(".track-card").first.wait_for()
        page.wait_for_timeout(1000)
        recorder = Recorder(page)
        recorder.start()
        clip.play(recorder, music)
        recorder.stop()
        recorder.save(output / f"{name}.webp")
    finally:
        page.close()
        app.terminate()
        app.wait(10)


def main() -> None:
    """Record the chosen clips."""
    parser = argparse.ArgumentParser(description="Record the clips of the Help page.")
    parser.add_argument("clips", nargs="*", metavar="clip", help=f"{', '.join(CLIPS)} (default: all)")
    parser.add_argument("--output", type=Path, default=_REPO / "backend" / "app" / "static" / "help")
    options = parser.parse_args()
    if unknown := set(options.clips) - set(CLIPS):
        parser.error(f"unknown clip: {', '.join(unknown)}")
    with (
        tempfile.TemporaryDirectory(prefix="humshelf-help-", ignore_cleanup_errors=True) as temporary,
        sync_playwright() as playwright,
    ):
        demo_library.create(Path(temporary) / "Music")
        # The full browser, because the smaller headless one draws without the graphics card and is slow.
        browser = playwright.chromium.launch(channel="chromium", args=_BROWSER_OPTIONS)
        for name in options.clips or CLIPS:
            folder = Path(temporary) / name
            shutil.copytree(Path(temporary) / "Music", folder / "Music")
            _record(browser, name, CLIPS[name], folder, options.output)
        browser.close()


if __name__ == "__main__":
    main()
