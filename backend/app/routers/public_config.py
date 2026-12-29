from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from app.client_address import is_local_request
from app.config import settings
from app.db import get_session
from app.public_api import api_v1_base_url
from app.services.accounts import setup_required

router = APIRouter(prefix="/config", tags=["config"])


@router.get("")
def get_public_config(request: Request, session: Session = Depends(get_session)) -> dict:
    """
    Public client configuration (auth + API root). Replaces legacy /auth/config and /system/config.
    """
    return {
        "google_client_id": settings.GOOGLE_CLIENT_ID,
        "api_base_url": api_v1_base_url(request),
        "api_version": "1",
        # Standalone Edition (docs/features-v7.md): the web UI uses these to decide whether to
        # render the Google login (oauth), auto-login the local user (local), or show a password form.
        "profile": settings.APP_PROFILE,
        "auth_mode": settings.auth_mode(),
        # The web UI then offers to create the first account.
        "setup_required": setup_required(session),
        # False in the Microsoft Store version: the web UI then does not mention YouTube.
        "youtube_available": settings.youtube_is_available(),
        "youtube_enabled": settings.YOUTUBE_ENABLED,
        # True on the computer that runs the desktop app, but not on a phone that is connected to it.
        "is_desktop": settings.is_standalone() and is_local_request(request),
        # False in the Microsoft Store version: the web UI then does not mention hum to search.
        "hum_search_available": settings.hum_search_is_available(),
        "hum_search_enabled": bool(settings.GEMINI_API_KEY),
        # Without a key, the web UI does not offer AI radio, and stops at the end of a list.
        "ai_radio_enabled": bool(settings.GROQ_API_KEY),
        # A phone in the same network then asks for the PIN.
        "pairing_enabled": settings.pairing_enabled(),
    }
