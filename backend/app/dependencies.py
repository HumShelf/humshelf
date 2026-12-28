from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session

from app.api_constants import API_V1_PREFIX
from app.auth_utils import token_matches_account, verify_token
from app.db import get_session
from app.models import User

# Raises 401 if the Authorization header is missing.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{API_V1_PREFIX}/auth/token")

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

def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    """
    Dependency to ensure the current authenticated user has admin privileges.
    """
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user
