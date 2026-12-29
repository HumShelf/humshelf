import asyncio

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlmodel import Session

from app.client_address import is_local_request
from app.config import settings
from app.db import get_session
from app.dependencies import get_admin_user
from app.indexer import count_songs, is_scanning, rescan
from app.models import User
from app.schemas import HumKeyBody, MusicFolderBody, PhoneAccessBody, YoutubeBody
from app.services import hum_key, music_folder, phone_access, youtube_switch
from app.services.track_repair import repair_stale_tracks
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

router = APIRouter(prefix="/system", tags=["system"])


def _desktop_only(request: Request, _: User = Depends(get_admin_user)) -> None:
    """Allow a request only in the desktop app and from the same computer, so not from a paired phone."""
    if not settings.is_standalone():
        raise HTTPException(status_code=404, detail="Not found")
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="Only available on the computer that runs HumShelf")


@router.get("/music-folder", dependencies=[Depends(_desktop_only)])
def get_music_folder(session: Session = Depends(get_session)) -> dict:
    """
    Get the music folder of the desktop app.
    """
    return music_folder.describe(session)


@router.put("/music-folder", dependencies=[Depends(_desktop_only)])
def put_music_folder(body: MusicFolderBody, session: Session = Depends(get_session)) -> dict:
    """
    Choose the music folder of the desktop app, and start to read it.
    """
    try:
        music_folder.change(body.path)
    except music_folder.MusicFolderError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return music_folder.describe(session)


@router.post("/music-folder/browse", dependencies=[Depends(_desktop_only)])
def browse_music_folder() -> dict:
    """
    Open a folder dialog on this computer. Returns the choice without using it yet, or null if it was cancelled.
    """
    try:
        return {"path": music_folder.browse()}
    except music_folder.MusicFolderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/youtube", dependencies=[Depends(_desktop_only)])
def get_youtube() -> dict:
    """
    Tell whether YouTube is turned on in the desktop app.
    """
    return youtube_switch.describe()


@router.put("/youtube", dependencies=[Depends(_desktop_only)])
def put_youtube(body: YoutubeBody) -> dict:
    """
    Turn YouTube on or off in the desktop app.
    """
    try:
        youtube_switch.change(body.enabled)
    except youtube_switch.YoutubeSwitchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return youtube_switch.describe()


@router.get("/phone", dependencies=[Depends(_desktop_only)])
def get_phone_access() -> dict:
    """
    Tell whether phones in the same network can connect, with the address and the PIN for them.
    """
    return phone_access.describe()


@router.put("/phone", dependencies=[Depends(_desktop_only)])
async def put_phone_access(request: Request, body: PhoneAccessBody) -> dict:
    """
    Let phones in the same network connect, or stop that.
    """
    try:
        await phone_access.change(body.enabled, request.app)
    except phone_access.PhoneAccessError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await asyncio.to_thread(phone_access.describe)


@router.get("/hum-key", dependencies=[Depends(_desktop_only)])
def get_hum_key() -> dict:
    """
    Tell whether hum to search has a key. The key itself is not returned.
    """
    return hum_key.describe()


@router.put("/hum-key", dependencies=[Depends(_desktop_only)])
def put_hum_key(body: HumKeyBody) -> dict:
    """
    Check and store the key for hum to search, or remove it.
    """
    try:
        hum_key.change(body.key)
    except hum_key.HumKeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return hum_key.describe()


@router.post("/index")
def trigger_index(
    background_tasks: BackgroundTasks,
    _: User = Depends(get_admin_user),
) -> dict:
    """
    Read the music folder again in the background, unless that is already running.
    """
    if is_scanning():
        return {"message": "Indexing is already running"}
    _logger.info("Manual index triggered")
    background_tasks.add_task(rescan)
    return {"message": "Indexing started in background"}


@router.get("/index")
def get_index(_: User = Depends(get_admin_user), session: Session = Depends(get_session)) -> dict:
    """
    Tell whether the music folder is being read, and how many songs it has.
    """
    return {"scanning": is_scanning(), "songs": count_songs(session)}


@router.post("/repair-stale-tracks")
def post_repair_stale_tracks(_: User = Depends(get_admin_user)) -> dict:
    """
    Fix DB rows that still say \"cached\" after cache files were deleted, and remove
    junk ``local`` tracks that were indexed from ``TEMP_DIR`` / ``CACHE_DIR``.
    """
    stats = repair_stale_tracks()
    _logger.info("repair-stale-tracks: %s", stats)
    return {"message": "Repair complete", **stats}


@router.get("/storage")
def get_storage(_: User = Depends(get_admin_user)) -> dict:
    """
    Get backend server storage statistics.
    """
    import psutil
    usage = psutil.disk_usage(settings.MUSIC_PATH)
    return {
        "total": usage.total,
        "used": usage.used,
        "free": usage.free,
        "percent": usage.percent
    }
