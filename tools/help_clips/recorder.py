"""Records what happens on a page as an animated WebP file, with a visible mouse pointer."""

import base64
import io
import time
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import Locator, Page

VIEW = (1200, 800)
_CLIP = (960, 640)
_QUALITY = 72
# At most about 20 pictures per second.
_MIN_STEP = 0.045
# Pointer and click ring. The browser does not draw the real pointer into screenshots.
POINTER = """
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
        self._skipped = 0.0
        self._paused = False
        self._position = (VIEW[0] * 0.62, VIEW[1] * 0.7)
        page.mouse.move(*self._position)

    def start(self) -> None:
        """Let the browser send a picture whenever something on the page changes."""
        self._session.on("Page.screencastFrame", self._keep)
        self._session.send("Page.startScreencast", {"format": "jpeg", "quality": 95})

    def stop(self) -> None:
        """End the recording."""
        self._stopped = time.time() - self._skipped
        self._session.remove_listener("Page.screencastFrame", self._keep)
        self._session.send("Page.stopScreencast")

    def _keep(self, frame: dict) -> None:
        self._session.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})
        if not self._paused:
            self._frames.append((frame["metadata"]["timestamp"] - self._skipped, frame["data"]))

    def skip(self, seconds: float) -> None:
        """Wait without recording, as if the time had not passed."""
        began = time.time()
        self._paused = True
        self.page.wait_for_timeout(seconds * 1000)
        self._paused = False
        self._skipped += time.time() - began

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
