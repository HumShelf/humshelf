from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session

from app.api_constants import API_V1_PREFIX
from app.auth_utils import token_matches_account, verify_token
from app.config import settings
from app.db import get_session
from app.models import User

# Strict scheme: raises 401 if Authorization header is missing (used for required auth)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{API_V1_PREFIX}/auth/token")
# Lenient scheme: returns None if Authorization header is missing (used for optional auth)
oauth2_scheme_optional = OAuth2PasswordBearer(
    tokenUrl=f"{API_V1_PREFIX}/auth/token", auto_error=False
)

def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session)
) -> User:
    """
    Dependency to retrieve the current authenticated user from a JWT token.
    """
    payload = verify_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    user_id = payload.get("sub")
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not token_matches_account(payload, user):
        raise HTTPException(status_code=401, detail="Invalid token")
    return user

def get_optional_user(
    token: Optional[str] = Depends(oauth2_scheme_optional),
    session: Session = Depends(get_session)
) -> Optional[User]:
    """
    Return the current user if a valid token is provided.

    Servers show their song list to visitors. The desktop app does not: without a login, everybody in the network could
    read it while phones may connect.
    """
    user = _user_of_token(token, session)
    if user is None and settings.is_standalone():
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def _user_of_token(token: Optional[str], session: Session) -> Optional[User]:
    """Return the user that a token belongs to, or None if it is missing or not valid."""
    if not token or token in ["undefined", "null", "none"] or "." not in token:
        return None
    try:
        payload = verify_token(token)
        if payload is None:
            return None
        user_id = payload.get("sub")
        user = session.get(User, user_id)
        return user if user and token_matches_account(payload, user) else None
    except Exception:
        return None

def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    """
    Dependency to ensure the current authenticated user has admin privileges.
    """
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user
