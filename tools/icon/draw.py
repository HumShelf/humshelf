"""
Draw the app icon: a white note on a pink square. Needs ``pip install pillow``. From the repository root:

    python tools/icon/draw.py
    cd mobile && dart run flutter_launcher_icons   # the icons of the phone app

The Windows builds make their icons from ``icon.png`` by themselves.
"""

from pathlib import Path

from PIL import Image, ImageDraw

_REPO = Path(__file__).resolve().parents[2]
_ASSETS = _REPO / "backend" / "app" / "static" / "assets"
_SIZE = 1024
# Everything is drawn larger and then reduced, which makes the edges smooth.
_OVERSIZE = 4
# The shapes are measured on a square of this size.
_GRID = 441
_CORNER = 100
_COLOURS = (
    (0.0, "#fd7072"), (0.10, "#f86470"), (0.28, "#fd527c"), (0.46, "#fa3f83"), (0.64, "#fa288b"), (0.82, "#fc0d9c"),
    (0.92, "#fd02a1"), (1.0, "#ff00a4"),
)
# Corners of stem and flag: x, y and how far the rounding reaches.
_NOTE = ((206, 108, 7), (301, 87, 7), (301, 160, 7), (228, 176, 14), (228, 313, 0), (206, 313, 0))
_HEAD = (123, 267, 228, 359)


def _background() -> Image.Image:
    """Return the square with colours that change from top to bottom."""
    column = Image.new("RGB", (1, _SIZE))
    for y in range(_SIZE):
        place = y / (_SIZE - 1)
        for (start, first), (end, second) in zip(_COLOURS, _COLOURS[1:]):
            if start <= place <= end:
                share = (place - start) / (end - start)
                top, bottom = (Image.new("RGB", (1, 1), colour) for colour in (first, second))
                column.paste(Image.blend(top, bottom, share), (0, y))
                break
    return column.resize((_SIZE, _SIZE))


def _rounded(corners: tuple[tuple[float, float, float], ...]) -> list[tuple[float, float]]:
    """Return the outline of a shape with rounded corners."""
    outline = []
    for index, (x, y, reach) in enumerate(corners):
        ends = []
        for other_x, other_y, _ in (corners[index - 1], corners[(index + 1) % len(corners)]):
            length = ((other_x - x) ** 2 + (other_y - y) ** 2) ** 0.5
            ends.append((x + (other_x - x) * reach / length, y + (other_y - y) * reach / length))
        for step in range(17):
            t = step / 16
            outline.append(tuple(
                (1 - t) ** 2 * a + 2 * t * (1 - t) * corner + t ** 2 * b
                for a, corner, b in zip(ends[0], (x, y), ends[1])
            ))
    return outline


def _mask(note: bool) -> Image.Image:
    """Return the shape of the note or of the rounded square, white on black."""
    size = _SIZE * _OVERSIZE
    scale = size / _GRID
    mask = Image.new("L", (size, size))
    draw = ImageDraw.Draw(mask)
    if note:
        draw.polygon([(x * scale, y * scale) for x, y in _rounded(_NOTE)], fill=255)
        draw.ellipse([value * scale for value in _HEAD], fill=255)
    else:
        draw.rounded_rectangle((0, 0, size - 1, size - 1), _CORNER * scale, fill=255)
    return mask.resize((_SIZE, _SIZE), Image.Resampling.LANCZOS)


def main() -> None:
    """Write the files."""
    square = _background()
    square.paste("white", mask=_mask(note=True))
    icon = square.convert("RGBA")
    icon.putalpha(_mask(note=False))
    icon.save(_REPO / "icon.png", optimize=True)
    icon.resize((192, 192), Image.Resampling.LANCZOS).save(_ASSETS / "favicon.png", optimize=True)
    # Apple rounds the corners itself and shows transparent ones in black.
    square.save(_REPO / "tools" / "icon" / "square.png", optimize=True)
    square.resize((180, 180), Image.Resampling.LANCZOS).save(_ASSETS / "apple-touch-icon.png", optimize=True)


if __name__ == "__main__":
    main()
