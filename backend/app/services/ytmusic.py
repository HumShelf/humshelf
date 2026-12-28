from functools import lru_cache
from typing import TYPE_CHECKING, Dict, List, Optional, cast

from app.config import settings
from app.utils.logger import setup_logger

if TYPE_CHECKING:
    from ytmusicapi import YTMusic

_logger = setup_logger(__name__)

YOUTUBE_OFF = "YouTube is turned off in HumShelf, so only songs from your library can be played"


@lru_cache(maxsize=1)
def client() -> "YTMusic":
    """Return the YouTube Music client. It is created on first use, so never while YouTube is turned off."""
    from ytmusicapi import YTMusic  # Not part of the Microsoft Store version.

    return YTMusic()


def get_track_thumbnail(video_id: str) -> Optional[str]:
    """
    Fetch the high-res thumbnail URL for a YouTube video ID.
    """
    if not settings.YOUTUBE_ENABLED:
        return None
    _logger.info("Fetching thumbnail for: %s", video_id)
    try:
        yt_info = client().get_song(video_id)
        if yt_info and "videoDetails" in yt_info:
            details = yt_info["videoDetails"]
            thumbnails = details.get("thumbnail", {}).get("thumbnails", [])
            if thumbnails:
                return thumbnails[-1].get("url")
    except Exception:
        _logger.warning("Failed to fetch thumbnail for %s", video_id)
    return None

def search_youtube(query: str, limit: int = 20) -> List[Dict]:
    """
    Search YouTube Music for songs matching the query.

    Args:
        query: Search string.

    Returns:
        A list of formatted dictionaries containing track metadata.
    """
    if not settings.YOUTUBE_ENABLED:
        return []
    _logger.info("External search on YouTube Music for: %s", query)
    try:
        results = client().search(query, filter="songs", limit=limit)
        formatted_results = []
        for item in results:
            formatted_results.append({
                "id": item.get("videoId"),
                "title": item.get("title"),
                "artist": ", ".join([a.get("name") for a in (item.get("artists") or [])]),
                "album": (item.get("album") or {}).get("name"),
                "duration": item.get("duration_seconds"),
                "source_type": "youtube",
                "remote_id": item.get("videoId"),
                "is_cached": False,  # Checked against DB in main search logic
                "thumbnail": (item.get("thumbnails") or [{}])[-1].get("url")
            })
        return formatted_results
    except Exception:
        _logger.exception("YouTube Music API search failed")
        return []


def get_related_tracks(video_id: str, limit: int = 20) -> List[Dict]:
    """
    Fetch related tracks based on a video ID (Radio Mode).
    """
    if not settings.YOUTUBE_ENABLED:
        return []
    _logger.info("Fetching related tracks for: %s", video_id)
    try:
        # get_watch_playlist returns a playlist of related videos
        watch_playlist = client().get_watch_playlist(video_id, limit=limit)
        results: List[Dict] = cast(List[Dict], watch_playlist.get("tracks") or [])

        formatted_results = []
        for item in results:
            # Skip the current video if it's in the results
            if item.get("videoId") == video_id:
                continue

            formatted_results.append({
                "id": item.get("videoId"),
                "title": item.get("title"),
                "artist": ", ".join([a.get("name") for a in (item.get("artists") or [])]),
                "album": (item.get("album") or {}).get("name"),
                "duration": item.get("duration_seconds"),
                "source_type": "youtube",
                "remote_id": item.get("videoId"),
                "thumbnail": (item.get("thumbnail") or item.get("thumbnails") or [{}])[-1].get("url")
            })
        return formatted_results
    except Exception:
        _logger.exception("YouTube Music get_related_tracks failed")
        return []
