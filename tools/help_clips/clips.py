"""What happens in each clip of the Help page. A clip is named after its topic in ``static/help.js``."""

import json
import shutil
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from playwright.sync_api import Locator, Page, Route
from recorder import Recorder

# Shown instead of the real path of the temporary folder, which contains the name of the user.
_SHOWN_FOLDER = "D:\\Music"
_FOLDER_URL = "**/api/v1/system/music-folder"


class Clip(NamedTuple):
    """One clip."""

    play: Callable[[Recorder, Path], None]
    # Changes the page or the music folder before the page is opened.
    prepare: Optional[Callable[[Page, Path], None]] = None
    # The first start, where no music folder is chosen yet.
    first_start: bool = False


def _card(clip: Recorder, title: str) -> Locator:
    return clip.page.locator(".track-card", has_text=title)


def _find_and_play(clip: Recorder, _music: Path) -> None:
    clip.hold(0.6)
    clip.click(clip.page.locator("#main-search"))
    clip.type("mira")
    _card(clip, "Northbound").wait_for(state="detached")
    clip.hold(0.9)
    clip.click(_card(clip, "Slow Orbit").locator(".card-image-container"))
    clip.hold(2.4)


def _show_other_folder(page: Page, music: Path) -> None:
    """Show a short, neutral folder, while HumShelf really uses the temporary one."""

    def answer(route: Route) -> None:
        if route.request.method == "PUT":
            response = route.fetch(post_data=json.dumps({"path": str(music)}))
        else:
            response = route.fetch()
        body = response.json()
        body.update(path=_SHOWN_FOLDER if body["chosen"] else "", can_browse=True)
        route.fulfill(response=response, json=body)

    page.route(_FOLDER_URL, answer)
    # The real folder window belongs to Windows and is not part of the page.
    page.route(f"{_FOLDER_URL}/browse", lambda route: route.fulfill(json={"path": _SHOWN_FOLDER}))


def _choose_music(clip: Recorder, _music: Path) -> None:
    page = clip.page
    page.locator("#music-folder-browse").wait_for(state="visible")
    clip.hold(1.0)
    clip.click(page.locator("#music-folder-browse"))
    clip.hold(1.1)
    clip.click(page.locator("#music-folder-form .btn-primary"))
    page.locator(".track-card").first.wait_for(timeout=30000)
    clip.hold(2.2)


def _playlists(clip: Recorder, _music: Path) -> None:
    page = clip.page
    clip.hold(0.5)
    clip.click(page.locator(".btn-create-playlist"))
    clip.hold(0.3)
    clip.type("Road trip")
    clip.hold(0.3)
    clip.click(page.locator("#new-playlist-form .btn-primary"))
    clip.hold(0.7)
    for title in ("Copper Rain", "Slow Orbit"):
        clip.click(_card(clip, title).locator("[data-action=select-playlist]"))
        clip.click(page.locator(".playlist-item", has_text="Road trip"), 0.5)
        clip.hold(0.7)
    clip.click(page.locator("[data-view=library]"))
    clip.hold(0.4)
    clip.click(_card(clip, "Road trip"))
    clip.hold(2.0)


def _likes(clip: Recorder, _music: Path) -> None:
    clip.hold(0.5)
    for title in ("Copper Rain", "Slow Orbit"):
        clip.click(_card(clip, title).locator("[data-action=like-track]"))
        clip.hold(0.5)
    clip.click(clip.page.locator("[data-view=liked]"))
    clip.hold(2.0)


def _queue(clip: Recorder, _music: Path) -> None:
    page = clip.page
    close = page.locator("#queue-sidebar .queue-header .btn-icon")
    clip.hold(0.5)
    clip.click(_card(clip, "Northbound").locator("[data-action=queue-track]"))
    clip.hold(0.8)
    clip.click(close, 0.5)
    clip.hold(0.3)
    clip.click(_card(clip, "Slow Orbit").locator("[data-action=queue-track-next]"))
    clip.hold(1.3)
    clip.click(page.locator(".queue-item", has_text="Northbound").locator("button"))
    clip.hold(1.6)


def _recognize_melody(page: Page, _music: Path) -> None:
    """Answer like the online service, which would need a key and a real melody."""
    page.context.grant_permissions(["microphone"])
    answer = {"artist": "Mira Solane", "title": "Slow Orbit"}
    page.route("**/api/v1/ai/identify", lambda route: route.fulfill(json=answer))


def _hum(clip: Recorder, _music: Path) -> None:
    page = clip.page
    clip.hold(0.6)
    clip.click(page.locator("#btn-hum-search"))
    clip.hold(2.4)
    clip.skip(5.0)
    page.locator("#hum-modal").wait_for(state="hidden", timeout=15000)
    _card(clip, "Northbound").wait_for(state="detached")
    clip.hold(2.2)


def _remove_songs(_page: Page, music: Path) -> None:
    """Keep a few songs, so that the new one is visible without scrolling."""
    for artist in ("Oskar & the Owls", "The Velvet Comets", "Северный Ветер"):
        shutil.rmtree(music / artist)
    shutil.move(music / "Lune Rousse", music.parent / "new")


def _rescan(clip: Recorder, music: Path) -> None:
    clip.hold(0.6)
    shutil.move(music.parent / "new", music / "Lune Rousse")
    clip.click(clip.page.locator("#btn-rescan"))
    _card(clip, "Café Étoile").wait_for(timeout=15000)
    clip.hold(2.2)


def _pretend_youtube(page: Page, music: Path) -> None:
    """Show the switch without contacting YouTube."""
    _show_other_folder(page, music)
    page.route(
        "**/api/v1/system/youtube",
        lambda route: route.fulfill(json={"enabled": route.request.method == "PUT", "fixed": False}),
    )


def _youtube(clip: Recorder, _music: Path) -> None:
    clip.hold(0.6)
    clip.click(clip.page.locator("#btn-music-folder"))
    clip.hold(1.0)
    clip.click(clip.page.locator("#youtube-enabled"))
    clip.hold(2.2)


def _pretend_phone(page: Page, _music: Path) -> None:
    """Show the switch without opening this computer to the network, and with an example address."""
    states = {
        False: {"enabled": False, "fixed": False, "address": None, "pin": None},
        True: {"enabled": True, "fixed": False, "address": "http://192.168.1.20:8810", "pin": "274916"},
    }
    current = [False]

    def _answer(route: Route) -> None:
        if route.request.method == "PUT":
            current[0] = True
        route.fulfill(json=states[current[0]])

    page.route("**/api/v1/system/phone", _answer)


def _phone(clip: Recorder, _music: Path) -> None:
    clip.hold(0.6)
    clip.click(clip.page.locator("#btn-settings"))
    clip.hold(1.0)
    clip.click(clip.page.locator("#phone-enabled"))
    clip.hold(3.0)


CLIPS: dict[str, Clip] = {
    "choose-music": Clip(_choose_music, _show_other_folder, first_start=True),
    "find-and-play": Clip(_find_and_play),
    "playlists": Clip(_playlists),
    "likes": Clip(_likes),
    "queue": Clip(_queue),
    "hum": Clip(_hum, _recognize_melody),
    "phone": Clip(_phone, _pretend_phone),
    "rescan": Clip(_rescan, _remove_songs),
    "youtube": Clip(_youtube, _pretend_youtube),
}
