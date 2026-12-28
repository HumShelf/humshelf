"""Account rules: who is an admin, and which account a Google login opens."""

from typing import Any, Mapping, Optional

from fastapi import HTTPException
from sqlmodel import Session, col, delete, func, select

from app.config import settings
from app.models import RefreshToken, User
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

_CLOSED = "Registration is closed on this server. Ask its owner for access."

# Standalone Edition (docs/features-v7.md §4): the single local user the desktop app logs into,
# with no password and admin role. A fixed id keeps foreign key references stable.
LOCAL_USER_ID = "local"


def role_for_user(user: User) -> str:
    """
    Return the role an account is entitled to.

    ``ADMIN_EMAILS`` counts only for accounts without a password. Those were opened by a Google
    login, so the email is verified; anyone can register a password account with any email.
    Password accounts become admin by their id, through ``ADMIN_USER_IDS``. The owner of a server,
    who created its first account, is always an admin.

    Args:
        user: The account to check.

    Returns:
        ``admin`` or ``user``.
    """
    if user.id == LOCAL_USER_ID and settings.is_standalone():
        return "admin"
    if user.is_owner or user.id in settings.admin_user_id_set():
        return "admin"
    if user.hashed_password is None and user.email.lower() in settings.admin_email_set():
        return "admin"
    return "user"


def sync_role(session: Session, user: User) -> None:
    """Update the stored role to the one the account is entitled to (the caller commits)."""
    role = role_for_user(user)
    if user.role != role:
        _logger.warning("Role change for user %s: %s -> %s", user.id, user.role, role)
        user.role = role
        session.add(user)


def sync_all_roles(session: Session) -> None:
    """Apply the role rules to every account, so admin rights given by older versions are removed."""
    for user in session.exec(select(User)).all():
        sync_role(session, user)
    session.commit()


def find_user_by_email(session: Session, email: str) -> Optional[User]:
    """Find an account by email, ignoring case and preferring one opened by a Google login."""
    statement = (
        select(User)
        .where(func.lower(col(User.email)) == email.strip().lower())
        .order_by(col(User.hashed_password).is_not(None))
    )
    return session.exec(statement).first()


def check_password_registration(session: Session) -> None:
    """
    Raise an error unless a password account may be created now.

    With ``REGISTRATION_ENABLED`` off, only the first account of a new server is allowed: without
    it, a server that has no Google login could never be used.

    Raises:
        HTTPException: 403 if registration is closed.
    """
    if settings.REGISTRATION_ENABLED:
        return
    if session.exec(select(User.id).limit(1)).first() is not None:
        raise HTTPException(status_code=403, detail=_CLOSED)


def setup_required(session: Session) -> bool:
    """True on a new server, until somebody has created the first account."""
    return not settings.is_standalone() and session.exec(select(User.id).limit(1)).first() is None


def user_for_google_login(session: Session, idinfo: Mapping[str, Any]) -> User:
    """
    Return the account for a verified Google ID token, creating it on first login.

    If a password account already uses the email, the Google user takes it over: Google has
    verified that they own the address, while the password account never proved it. The password
    and all existing sessions stop working.

    Args:
        session: Database session; changes are committed.
        idinfo: Claims of an ID token that has already been verified.

    Returns:
        The account to log in.

    Raises:
        HTTPException: 401 if Google has not verified the email address, 403 if the person has no
            account and may not create one, or if the email belongs to another Google account.
    """
    google_id = str(idinfo["sub"])
    email = str(idinfo.get("email") or "").strip().lower()
    if not email or idinfo.get("email_verified") is not True:
        _logger.warning("Google login refused: email not verified, sub=%s", google_id)
        raise HTTPException(status_code=401, detail="Google account email is not verified")

    user = session.exec(select(User).where(User.google_sub == google_id)).first()
    if user:
        _follow_email_change(session, user, email)
    else:
        user = find_user_by_email(session, email)
        if user and user.google_sub:
            # The address was given to a new person, for example by a company. Keep the old data private.
            _logger.warning("Google login refused: email of account %s has a new Google id", user.id)
            raise HTTPException(status_code=403, detail="This email belongs to another account on this server")
        if user is None:
            user = _new_google_user(session, google_id, email)
        elif user.hashed_password is not None:
            _logger.warning("Google login takes over password account %s", user.id)
            user.hashed_password = None
            session.execute(delete(RefreshToken).where(col(RefreshToken.user_id) == user.id))
        user.google_sub = google_id

    session.add(user)
    sync_role(session, user)
    session.commit()
    session.refresh(user)
    return user


def _new_google_user(session: Session, google_id: str, email: str) -> User:
    """Create an account for a first Google login, if this person may have one."""
    first_account = session.exec(select(User.id).limit(1)).first() is None
    if not (settings.REGISTRATION_ENABLED or first_account or email in settings.allowed_email_set()):
        _logger.warning("Google login refused: not allowed to register, sub=%s", google_id)
        raise HTTPException(status_code=403, detail=_CLOSED)
    _logger.info("Creating new Google user: %s", google_id)
    username = _free_username(session, email.split("@")[0])
    return User(id=google_id, username=username, email=email, is_owner=setup_required(session))


def _follow_email_change(session: Session, user: User, email: str) -> None:
    """Store the current email of a Google account, unless another account uses it."""
    if user.email.lower() == email:
        return
    if find_user_by_email(session, email) is None:
        _logger.info("Email of Google user %s changed", user.id)
        user.email = email


def _free_username(session: Session, base: str) -> str:
    """Return ``base``, or ``base2``, ``base3``, ... if the name is already taken."""
    name, number = base, 2
    while session.exec(select(User.id).where(User.username == name)).first() is not None:
        name = f"{base}{number}"
        number += 1
    return name
