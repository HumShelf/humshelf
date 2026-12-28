import hmac
import uuid
from typing import Any, Mapping
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlmodel import Session, select

from app.api_constants import API_V1_PREFIX
from app.auth_utils import (
    get_password_hash,
    issue_access_and_refresh,
    revoke_refresh_token,
    validate_refresh_token,
    verify_password,
)
from app.client_address import client_address
from app.config import settings
from app.db import get_session
from app.dependencies import get_current_user
from app.limiter_ext import limiter
from app.models import User
from app.public_api import api_v1_base_url
from app.schemas import (
    GoogleAuthBody,
    LogoutBody,
    PairBody,
    RefreshBody,
    RegisterBody,
    TokenPairResponse,
    UserPublic,
)
from app.services.accounts import (
    LOCAL_USER_ID,
    check_password_registration,
    find_user_by_email,
    sync_role,
    user_for_google_login,
)
from app.services.login_guard import login_guard
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

_PAIRING_KEY = "pairing-pin"
# Checked when the user does not exist, so the answer takes as long as for a wrong password.
_DUMMY_HASH = get_password_hash("no such user")
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_TIMEOUT_SEC = 15.0
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _is_local_request(request: Request) -> bool:
    """True when the request comes from the loopback interface (defense-in-depth for /auth/local)."""
    client = request.client
    return client is not None and client.host in _LOOPBACK_HOSTS


def get_or_create_local_user(session: Session) -> User:
    """Fetch (or provision on first run) the single standalone local user."""
    user = session.get(User, LOCAL_USER_ID)
    if user:
        if user.role != "admin":
            user.role = "admin"
            session.add(user)
            session.commit()
            session.refresh(user)
        return user
    user = User(
        id=LOCAL_USER_ID,
        username="local",
        email="local@humshelf.local",
        hashed_password=None,
        role="admin",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _session_response(session: Session, user: User) -> dict:
    """Issue tokens for ``user`` and return them with the public profile."""
    access_token, refresh_token, expires_in = issue_access_and_refresh(session, user)
    session.commit()
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "role": user.role,
        },
    }


@router.post("/register", response_model=UserPublic)
@limiter.limit("5/minute")
def register(
    request: Request,
    body: RegisterBody,
    session: Session = Depends(get_session),
) -> Any:
    """
    Register a new user with username and password (JSON body).
    """
    check_password_registration(session)
    _logger.info("Registering new user: %s", body.username)
    email = str(body.email).lower()
    username_taken = session.exec(select(User).where(User.username == body.username)).first()
    if username_taken or find_user_by_email(session, email):
        raise HTTPException(status_code=400, detail="Username or email already exists")

    user = User(
        id=str(uuid.uuid4()),
        username=body.username,
        email=email,
        hashed_password=get_password_hash(body.password),
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.post("/token")
@limiter.limit("15/minute")
def login_for_access_token(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: Session = Depends(get_session),
) -> dict:
    """
    OAuth2 compatible token login; returns access and refresh tokens.
    """
    _logger.info("Token login attempt for: %s", form_data.username)
    statement = select(User).where(User.username == form_data.username)
    guard_key = f"user:{form_data.username}"
    login_guard.check(guard_key)
    user = session.exec(statement).first()
    stored_hash = user.hashed_password if user else None
    password_ok = verify_password(form_data.password, stored_hash or _DUMMY_HASH)
    if not user or not stored_hash or not password_ok:
        login_guard.failed(guard_key)
        _logger.warning("Failed login attempt for: %s", form_data.username)
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    login_guard.succeeded(guard_key)

    sync_role(session, user)
    session.commit()
    session.refresh(user)

    access_token, refresh_token, expires_in = issue_access_and_refresh(session, user)
    session.commit()
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }


@router.post("/local")
def local_login(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """
    Standalone single-user auto-login (docs/features-v7.md §4).

    Returns access + refresh tokens for the local user with no credentials. Available only in
    the standalone profile and only from loopback — returns 404 in the server profile so the
    endpoint is invisible there.
    """
    if not settings.is_standalone():
        raise HTTPException(status_code=404, detail="Not found")
    if not _is_local_request(request):
        raise HTTPException(status_code=403, detail="Local login is only available on loopback")

    user = get_or_create_local_user(session)
    return _session_response(session, user)


@router.post("/pair")
@limiter.limit("10/minute")
def pair_login(
    request: Request,
    body: PairBody,
    session: Session = Depends(get_session),
) -> dict:
    """
    LAN "Home Remote" pairing (docs/features-v7.md §6).

    A device on the same network exchanges the desktop's pairing PIN for tokens to the local
    user. Enabled only in the standalone profile when a PIN is configured (i.e. the user opted
    into remote access); otherwise returns 404. Rate-limited per address, and locked for everyone
    after too many wrong PINs, because a 6-digit PIN could otherwise be guessed.
    """
    if not settings.pairing_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    login_guard.check(_PAIRING_KEY)
    if not hmac.compare_digest(body.pin.encode(), settings.LOCAL_PAIRING_PIN.encode()):
        login_guard.failed(_PAIRING_KEY)
        _logger.warning("Rejected pairing attempt from %s", client_address(request))
        raise HTTPException(status_code=401, detail="Invalid pairing code")
    login_guard.succeeded(_PAIRING_KEY)

    user = get_or_create_local_user(session)
    return _session_response(session, user)


@router.post("/refresh", response_model=TokenPairResponse)
@limiter.limit("30/minute")
def refresh_tokens(
    request: Request,
    body: RefreshBody,
    session: Session = Depends(get_session),
) -> dict:
    """
    Exchange a refresh token for a new access + refresh pair (rotation).
    """
    pair = validate_refresh_token(session, body.refresh_token)
    if not pair:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    user, row = pair
    session.delete(row)
    sync_role(session, user)
    session.commit()
    session.refresh(user)

    access_token, refresh_token, expires_in = issue_access_and_refresh(session, user)
    session.commit()
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }


@router.post("/logout")
def logout(
    body: LogoutBody,
    session: Session = Depends(get_session),
) -> dict:
    """
    Revoke a refresh token (no-op if missing or unknown).
    """
    if body.refresh_token:
        revoke_refresh_token(session, body.refresh_token)
        session.commit()
    return {"status": "ok"}


@router.get("/me", response_model=UserPublic)
def read_users_me(current_user: User = Depends(get_current_user)) -> User:
    """
    Get current user's profile information.
    """
    return current_user


@router.get("/login")
def login() -> dict:
    """
    Get the Google OAuth2 authorization URL.
    """
    google_url = (
        f"https://accounts.google.com/o/oauth2/v2/auth?"
        f"client_id={settings.GOOGLE_CLIENT_ID}&"
        f"redirect_uri={settings.GOOGLE_REDIRECT_URI}&"
        f"response_type=code&"
        f"scope=openid%20email%20profile"
    )
    return {"url": google_url}


def _verify_google_token(token: str) -> Mapping[str, Any]:
    """
    Verify a Google ID token and return its claims.

    Raises:
        HTTPException: 401 if the token is not valid for this server.
    """
    try:
        return google_id_token.verify_oauth2_token(token, google_requests.Request(), settings.GOOGLE_CLIENT_ID)
    except (ValueError, GoogleAuthError) as exc:
        _logger.error("Invalid Google token: %s", exc)
        raise HTTPException(status_code=401, detail="Invalid Google token") from exc


@router.get("/callback")
@limiter.limit("30/minute")
def auth_callback(
    request: Request,
    code: str,
    session: Session = Depends(get_session),
) -> dict:
    """
    Handle the Google OAuth2 callback.
    """
    _logger.info("Handling Google OAuth2 callback")
    payload = {
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "grant_type": "authorization_code",
    }
    with httpx.Client(timeout=_GOOGLE_TIMEOUT_SEC) as client:
        token_data = client.post(_GOOGLE_TOKEN_URL, data=payload).json()
        if "error" in token_data:
            _logger.info("Retrying Google token exchange without redirect_uri...")
            payload.pop("redirect_uri", None)
            token_data = client.post(_GOOGLE_TOKEN_URL, data=payload).json()

    if "error" in token_data:
        _logger.error("Google Auth error: %s", token_data.get("error_description"))
        raise HTTPException(status_code=400, detail=token_data.get("error_description"))
    id_token_str = token_data.get("id_token")
    if not id_token_str:
        raise HTTPException(status_code=400, detail="Missing id_token in token response")

    user = user_for_google_login(session, _verify_google_token(str(id_token_str)))
    return _session_response(session, user)


@router.post("/google")
@limiter.limit("30/minute")
def google_auth(
    request: Request,
    body: GoogleAuthBody,
    session: Session = Depends(get_session),
) -> dict:
    """
    Handle Google Auth via ID Token (Web GSI or Mobile).
    """
    user = user_for_google_login(session, _verify_google_token(body.id_token))
    return _session_response(session, user)


@router.post("/google/login")
@limiter.limit("30/minute")
def google_login_redirect(
    request: Request,
    credential: str = Form(...),
    session: Session = Depends(get_session),
) -> Any:
    """
    Handle Google GSI redirect mode POST.

    The browser shows the response as a page, so both the tokens and a refused login go back to
    the web UI in the URL fragment.
    """
    base_url = api_v1_base_url(request).removesuffix(API_V1_PREFIX)
    if settings.DOMAIN and "localhost" not in base_url and "127.0.0.1" not in base_url:
        base_url = f"https://{settings.DOMAIN}"
    try:
        user = user_for_google_login(session, _verify_google_token(credential))
    except HTTPException as exc:
        return RedirectResponse(url=f"{base_url}/#login_error={quote(str(exc.detail), safe='')}", status_code=303)

    access_token, refresh_token, _expires_in = issue_access_and_refresh(session, user)
    session.commit()
    _logger.info("Redirecting back to: %s", base_url)
    return RedirectResponse(
        url=(
            f"{base_url}/#access_token={quote(access_token, safe='')}"
            f"&refresh_token={quote(refresh_token, safe='')}"
        ),
        status_code=303,
    )
