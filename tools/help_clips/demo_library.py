"""A small music library with made-up songs and drawn covers, for screenshots and help clips."""

import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

from PIL import Image, ImageDraw

_SIZE = 1200


class Song(NamedTuple):
    """One made-up song."""

    title: str
    artist: str
    album: str
    seconds: int


SONGS = (
    Song("Paper Lanterns", "The Velvet Comets", "Night Garden", 221),
    Song("Harbour Lights", "The Velvet Comets", "Night Garden", 198),
    Song("Slow Orbit", "Mira Solane", "Tidal", 254),
    Song("Glass Mountains", "Mira Solane", "Tidal", 233),
    Song("Kitchen Radio", "Oskar & the Owls", "Second Breakfast", 176),
    Song("Sunday Bicycle", "Oskar & the Owls", "Second Breakfast", 189),
    Song("Northbound", "Fable County", "Long Way Round", 267),
    Song("Copper Rain", "Fable County", "Long Way Round", 242),
    Song("Ночной трамвай", "Северный Ветер", "Огни", 215),
    Song("Café Étoile", "Lune Rousse", "Minuit", 203),
)


def _background(top: str, bottom: str) -> Image.Image:
    """Return a picture that fades from one colour to another."""
    fade = Image.linear_gradient("L").resize((_SIZE, _SIZE))
    return Image.composite(Image.new("RGB", (_SIZE, _SIZE), bottom), Image.new("RGB", (_SIZE, _SIZE), top), fade)


def _circle(draw: ImageDraw.ImageDraw, x: float, y: float, radius: float, colour: str) -> None:
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)


def _night_garden() -> Image.Image:
    image = _background("#0b1d4d", "#3b1c6b")
    draw = ImageDraw.Draw(image)
    for x, y, radius in ((250, 300, 130), (600, 480, 170), (950, 280, 110)):
        draw.line((x, 0, x, y - radius), fill="#f6d8a8", width=6)
        _circle(draw, x, y, radius, "#ffb347")
        _circle(draw, x - radius * 0.22, y - radius * 0.35, radius * 0.33, "#ffd89a")
    draw.rectangle((0, 900, _SIZE, _SIZE), fill="#120c2e")
    return image


def _tidal() -> Image.Image:
    image = _background("#083d56", "#0fb5ae")
    draw = ImageDraw.Draw(image)
    _circle(draw, 830, 280, 130, "#fdf0d5")
    for index, colour in enumerate(("#0a6c80", "#085a70", "#06455a", "#042f42")):
        wave = [(x, 560 + index * 150 + 60 * math.sin(x / 130 + index * 1.4)) for x in range(0, _SIZE + 1, 10)]
        draw.polygon([(0, _SIZE), *wave, (_SIZE, _SIZE)], fill=colour)
    return image


def _second_breakfast() -> Image.Image:
    image = _background("#ffd166", "#f4845f")
    draw = ImageDraw.Draw(image)
    for radius, colour in ((400, "#fff8ec"), (320, "#ffeccc"), (205, "#ffffff"), (95, "#ffb000")):
        _circle(draw, 600, 595, radius, colour)
    return image


def _long_way_round() -> Image.Image:
    image = _background("#f08a5d", "#6a2c70")
    draw = ImageDraw.Draw(image)
    _circle(draw, 600, 500, 170, "#ffe3a3")
    hills = [(0, 700), (300, 430), (560, 700), (820, 470), (_SIZE, 720), (_SIZE, _SIZE), (0, _SIZE)]
    draw.polygon(hills, fill="#3d1a4f")
    draw.polygon([(560, 700), (620, 700), (860, _SIZE), (320, _SIZE)], fill="#22102e")
    for y in range(740, _SIZE, 110):
        draw.rectangle((584, y, 598 + (y - 740) // 40, y + 55), fill="#ffe3a3")
    return image


def _lights() -> Image.Image:
    image = _background("#101820", "#1f4037")
    draw = ImageDraw.Draw(image)
    for house in range(9):
        x, height = 110 + house * 122, 300 + (house * 173) % 420
        draw.rectangle((x - 46, _SIZE - height, x + 46, _SIZE), fill="#0a1014")
        for y in range(_SIZE - height + 40, _SIZE - 30, 70):
            for left in (-24, 10):
                lit = (y // 70 + house + left) % 3
                draw.rectangle((x + left, y, x + left + 18, y + 28), fill="#f7c948" if lit else "#26343d")
    return image


def _minuit() -> Image.Image:
    image = _background("#7b1e3b", "#1b0b1f")
    draw = ImageDraw.Draw(image)
    _circle(draw, 600, 550, 270, "#ff6b6b")
    _circle(draw, 715, 475, 245, "#5d1833")
    for x, y in ((200, 220), (980, 260), (240, 900), (1000, 900), (640, 140)):
        star = ((0, -34), (9, -9), (34, 0), (9, 9), (0, 34), (-9, 9), (-34, 0), (-9, -9))
        draw.polygon([(x + dx, y + dy) for dx, dy in star], fill="#ffe3c2")
    return image


_COVERS: dict[str, Callable[[], Image.Image]] = {
    "Night Garden": _night_garden,
    "Tidal": _tidal,
    "Second Breakfast": _second_breakfast,
    "Long Way Round": _long_way_round,
    "Огни": _lights,
    "Minuit": _minuit,
}


def _write_song(folder: Path, song: Song) -> None:
    """Create a quiet tone with the tags of the song."""
    tags = [("title", song.title), ("artist", song.artist), ("album", song.album)]
    command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={song.seconds}"]
    command += ["-filter:a", "volume=0.02", "-b:a", "64k"]
    for name, value in tags:
        command += ["-metadata", f"{name}={value}"]
    subprocess.run([*command, str(folder / song.artist / song.album / f"{song.title}.mp3")], check=True)


def create(folder: Path) -> None:
    """Write all demo songs and their covers to a folder."""
    for song in SONGS:
        album = folder / song.artist / song.album
        if not album.is_dir():
            album.mkdir(parents=True)
            _COVERS[song.album]().save(album / "cover.jpg", quality=92)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda song: _write_song(folder, song), SONGS))
