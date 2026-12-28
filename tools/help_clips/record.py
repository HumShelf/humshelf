"""
Record the clips of the Help page with a demo library, in a temporary folder.

Needs FFmpeg, and in the Python that runs it: ``pip install playwright pillow`` and ``playwright install chromium``.
HumShelf itself runs in the project's ``.venv``. From the repository root:

    python tools/help_clips/record.py find-and-play --output build/help
"""

import argparse
import base64
import io
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

import demo_library
from PIL import Image, ImageChops
from playwright.sync_api import Locator, Page, sync_playwright

_REPO = Path(__file__).resolve().parents[2]
_PORT = 8791
_URL = f"http://127.0.0.1:{_PORT}/"
_VIEW = (1200, 800)
_CLIP = (960, 640)
_QUALITY = 72
# At most about 20 pictures per second.
_MIN_STEP = 0.045
# Pointer and click ring. The browser does not draw the real pointer into screenshots.
_POINTER = """
addEventListener('DOMContentLoaded', () => {
    const box = document.createElement('div');
    box.innerHTML = '<svg width="30" height="30" viewBox="0 0 24 24"><path d="M4 2l15 11-7 1-4 7z" fill="#fff" '
        + 'stroke="#111" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    Object.assign(box.style, { position: 'fixed', zIndex: 99999, pointerEvents: 'none', left: '-50px', top: '0' });
    const ring = document.createElement('div');
    Object.assign(ring.style, { position: 'fixed', zIndex: 99998, pointerEvents: 'none', width: '44px', height: '44px',
        borderRadius: '50%', border: '3px solid #c4b5fd', background: 'rgba(196,181,253,.35)', opacity: 0 });
    document.body.append(ring, box);
    addEventListener('mousemove', (e) => {
        box.style.left = `${e.clientX - 5}px`;
        box.style.top = `${e.clientY - 2}px`;
    }, true);
    addEventListener('mousedown', (e) => {
        ring.style.left = `${e.clientX - 25}px`;
        ring.style.top = `${e.clientY - 25}px`;
        ring.animate([{ opacity: 1, transform: 'scale(.4)' }, { opacity: 0, transform: 'scale(1.3)' }], 550);
    }, true);
});
"""


class Recorder:
    """Moves the pointer like a person would, and keeps a picture of every step."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self._session = page.context.new_cdp_session(page)
        self._frames: list[tuple[float, str]] = []
        self._stopped = 0.0
        self._position = (_VIEW[0] * 0.62, _VIEW[1] * 0.7)
        page.mouse.move(*self._position)

    def start(self) -> None:
        """Let the browser send a picture whenever something on the page changes."""
        self._session.on("Page.screencastFrame", self._keep)
        self._session.send("Page.startScreencast", {"format": "jpeg", "quality": 95})

    def stop(self) -> None:
        """End the recording."""
        self._stopped = time.time()
        self._session.remove_listener("Page.screencastFrame", self._keep)
        self._session.send("Page.stopScreencast")

    def _keep(self, frame: dict) -> None:
        self._session.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})
        self._frames.append((frame["metadata"]["timestamp"], frame["data"]))

    def hold(self, seconds: float) -> None:
        """Let the viewer look for a moment."""
        self.page.wait_for_timeout(seconds * 1000)

    def click(self, target: Locator, seconds: float = 0.7) -> None:
        """Move to an element and click it."""
        target.wait_for(state="visible")
        box = target.bounding_box()
        assert box is not None
        start, end = self._position, (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        began = time.monotonic()
        part = 0.0
        while part < 1:
            part = min(1.0, (time.monotonic() - began) / seconds)
            eased = part * part * (3 - 2 * part)
            self.page.mouse.move(*(a + (b - a) * eased for a, b in zip(start, end)))
            self.hold(0.01)
        self._position = end
        self.page.mouse.down()
        self.page.mouse.up()
        self.hold(0.3)

    def type(self, text: str) -> None:
        """Type into the element that has the focus."""
        for letter in text:
            self.page.keyboard.type(letter)
            self.hold(0.09)

    def save(self, path: Path) -> None:
        """Write the animation, and its last picture as a still one."""
        pictures: list[Image.Image] = []
        starts: list[float] = []
        for taken, data in self._frames:
            picture = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
            picture = picture.resize(_CLIP, Image.Resampling.LANCZOS)
            if starts and taken - starts[-1] < _MIN_STEP:
                pictures[-1] = picture  # The newest one counts, because nothing may change for a while after it.
            elif not pictures or ImageChops.difference(pictures[-1], picture).getbbox():
                pictures.append(picture)
                starts.append(taken)
        ends = [*starts[1:], self._stopped]
        times = [max(20, round((end - start) * 1000)) for start, end in zip(starts, ends)]
        path.parent.mkdir(parents=True, exist_ok=True)
        pictures[0].save(path, save_all=True, append_images=pictures[1:], duration=times, loop=0,
                         quality=_QUALITY, method=4)
        still = path.with_name(f"{path.stem}-still.webp")
        pictures[-1].save(still, quality=80, method=6)
        for file in (path, still):
            print(f"{file}: {file.stat().st_size / 1024:.0f} KB")
        print(f"{len(pictures)} pictures, {sum(times) / 1000:.1f} s")


def find_and_play(clip: Recorder) -> None:
    """Search for an artist and play a song."""
    page = clip.page
    clip.hold(0.6)
    clip.click(page.locator("#main-search"))
    clip.type("mira")
    page.locator(".track-card", has_text="Northbound").wait_for(state="detached")
    clip.hold(0.9)
    clip.click(page.locator(".track-card", has_text="Slow Orbit").locator(".card-image-container"))
    clip.hold(2.4)


CLIPS: dict[str, Callable[[Recorder], None]] = {"find-and-play": find_and_play}


def _start_app(folder: Path) -> subprocess.Popen:
    """Start the desktop edition with the demo library, away from the real data of the user."""
    python = _REPO / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    data = folder / "data"
    data.mkdir()
    environment = {
        **os.environ, "APP_PROFILE": "standalone", "DATA_DIR": str(data), "MUSIC_PATH": str(folder / "Music"),
        "DATABASE_URL": f"sqlite:///{(data / 'demo.db').as_posix()}", "CACHE_DIR": str(data / "cache"),
        "TEMP_DIR": str(data / "temp"), "YOUTUBE_ENABLED": "false", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
        "GEMINI_API_KEY": "", "GROQ_API_KEY": "", "JWT_SECRET": "only-for-recording-the-help-clips",
    }
    for name in ("cache", "temp"):
        (data / name).mkdir()
    with open(folder / "app.log", "w", encoding="utf-8") as log:
        return subprocess.Popen(
            [str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(_PORT)],
            cwd=_REPO / "backend", env=environment, stdout=log, stderr=subprocess.STDOUT,
        )


def _wait_until_ready(app: subprocess.Popen) -> None:
    for _ in range(80):
        if app.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f"{_URL}health", timeout=2):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(0.4)
    raise SystemExit("HumShelf did not start")


def main() -> None:
    """Record the chosen clips."""
    parser = argparse.ArgumentParser(description="Record the clips of the Help page.")
    parser.add_argument("clips", nargs="*", metavar="clip", help=f"{', '.join(CLIPS)} (default: all)")
    parser.add_argument("--output", type=Path, default=_REPO / "build" / "help")
    options = parser.parse_args()
    if unknown := set(options.clips) - set(CLIPS):
        parser.error(f"unknown clip: {', '.join(unknown)}")
    with tempfile.TemporaryDirectory(prefix="humshelf-help-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        demo_library.create(folder / "Music")
        app = _start_app(folder)
        try:
            _wait_until_ready(app)
            with sync_playwright() as playwright:
                # The full browser, because the smaller headless one draws without the graphics card and is slow.
                browser = playwright.chromium.launch(
                    channel="chromium", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                )
                for clip in options.clips or CLIPS:
                    page = browser.new_page(viewport={"width": _VIEW[0], "height": _VIEW[1]})
                    page.on("pageerror", lambda error: print(f"Page error: {error}", file=sys.stderr))
                    page.add_init_script(_POINTER)
                    page.goto(_URL)
                    page.locator(".track-card").nth(len(demo_library.SONGS) - 1).wait_for()
                    page.wait_for_timeout(800)
                    recorder = Recorder(page)
                    recorder.start()
                    CLIPS[clip](recorder)
                    recorder.stop()
                    recorder.save(options.output / f"{clip}.webp")
                    page.close()
                browser.close()
        finally:
            app.terminate()
            app.wait(10)


if __name__ == "__main__":
    main()
