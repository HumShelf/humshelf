"""Account rules: admin rights, Google login and the takeover of unverified password accounts."""

from typing import Any, Generator, Optional

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.config import settings
from app.db import get_session
from app.main import app
from app.models import RefreshToken, User
from app.routers import auth as auth_router
from app.services.accounts import LOCAL_USER_ID, role_for_user, sync_all_roles, user_for_google_login

_API = "/api/v1/auth"
_ADMIN_EMAIL = "boss@example.com"
_PASSWORD = "password-1"


@pytest.fixture(name="session")
def _session(monkeypatch: pytest.MonkeyPatch) -> Generator[Session, None, None]:
    """In-memory database, with one admin email configured in the server profile."""
    monkeypatch.setattr(settings, "APP_PROFILE", "server")
    monkeypatch.setattr(settings, "ADMIN_EMAILS", _ADMIN_EMAIL)
    monkeypatch.setattr(settings, "ADMIN_USER_IDS", "")
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", True)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture(name="client")
def _client(session: Session, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    """API client on the in-memory database. A Google token is the text ``<sub>:<email>``."""

    def fake_verify(token: str, *_: Any) -> dict:
        sub, email = token.split(":")
        return _idinfo(sub, email)

    monkeypatch.setattr(auth_router.google_id_token, "verify_oauth2_token", fake_verify)
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(name="owned")
def _owned(session: Session) -> None:
    """The server already has an owner, so the next account is not the first one."""
    session.add(User(id="first", username="first", email="first@example.com", is_owner=True))
    session.commit()


def _idinfo(sub: str, email: Optional[str], verified: object = True) -> dict:
    return {"sub": sub, "email": email, "email_verified": verified}


def _register(client: TestClient, username: str, email: str) -> dict:
    response = client.post(
        f"{_API}/register", json={"username": username, "email": email, "password": _PASSWORD}
    )
    assert response.status_code == 200
    return response.json()


def _login(client: TestClient, username: str) -> Any:
    return client.post(f"{_API}/token", data={"username": username, "password": _PASSWORD})


def _google(client: TestClient, sub: str, email: str) -> dict:
    response = client.post(f"{_API}/google", json={"id_token": f"{sub}:{email}"})
    assert response.status_code == 200
    return response.json()


def _me(client: TestClient, access_token: str) -> Any:
    return client.get(f"{_API}/me", headers={"Authorization": f"Bearer {access_token}"})


@pytest.mark.usefixtures("owned")
@pytest.mark.parametrize("email", [_ADMIN_EMAIL, "Boss@Example.com"])
def test_registering_admin_email_gives_no_admin_rights(client: TestClient, email: str) -> None:
    """Neither registering, logging in nor refreshing makes a password account an admin."""
    assert _register(client, "mallory", email)["role"] == "user"
    tokens = _login(client, "mallory").json()
    tokens = client.post(f"{_API}/refresh", json={"refresh_token": tokens["refresh_token"]}).json()
    assert _me(client, tokens["access_token"]).json()["role"] == "user"


@pytest.mark.usefixtures("owned")
def test_google_login_with_admin_email_is_admin(client: TestClient) -> None:
    assert _google(client, "1001", _ADMIN_EMAIL)["user"]["role"] == "admin"


@pytest.mark.usefixtures("owned")
def test_admin_user_ids_grants_admin_to_password_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Servers without Google login name their admins by account id."""
    user_id = _register(client, "helper", "helper@example.com")["id"]
    monkeypatch.setattr(settings, "ADMIN_USER_IDS", f" {user_id} ,other")
    assert _me(client, _login(client, "helper").json()["access_token"]).json()["role"] == "admin"


def test_startup_removes_admin_from_password_account(session: Session) -> None:
    """Admin rights that an older version gave to an unverified email do not survive an update."""
    session.add(User(id="p", username="p", email=_ADMIN_EMAIL, hashed_password="x", role="admin"))
    session.add(User(id="g", username="g", email="Boss@example.com", role="user"))
    session.commit()
    sync_all_roles(session)
    assert {u.id: u.role for u in session.exec(select(User)).all()} == {"p": "user", "g": "admin"}


def test_first_google_account_owns_the_server(session: Session) -> None:
    roles = [user_for_google_login(session, _idinfo(f"{n}", f"p{n}@example.com")).role for n in range(2)]
    assert roles == ["admin", "user"]


def test_local_user_is_admin_only_in_standalone(monkeypatch: pytest.MonkeyPatch) -> None:
    user = User(id=LOCAL_USER_ID, username="local", email="local@humshelf.local")
    monkeypatch.setattr(settings, "APP_PROFILE", "standalone")
    assert role_for_user(user) == "admin"
    monkeypatch.setattr(settings, "APP_PROFILE", "server")
    assert role_for_user(user) == "user"


def test_google_login_locks_out_password_account(client: TestClient, session: Session) -> None:
    """The verified owner gets the account; password, access and refresh tokens stop working."""
    _register(client, "squatter", "Victim@example.com")
    old = _login(client, "squatter").json()
    assert _me(client, old["access_token"]).status_code == 200

    victim = _google(client, "2002", "victim@example.com")

    assert _login(client, "squatter").status_code == 401
    assert _me(client, old["access_token"]).status_code == 401
    assert client.post(f"{_API}/refresh", json={"refresh_token": old["refresh_token"]}).status_code == 401
    assert _me(client, victim["access_token"]).status_code == 200
    assert len(session.exec(select(RefreshToken)).all()) == 1
    # The next Google login opens the same account.
    assert _google(client, "2002", "victim@example.com")["user"]["id"] == victim["user"]["id"]


def test_register_rejects_email_of_google_account(client: TestClient) -> None:
    _google(client, "3003", "Friend@example.com")
    response = client.post(
        f"{_API}/register",
        json={"username": "other", "email": "FRIEND@example.com", "password": _PASSWORD},
    )
    assert response.status_code == 400


def test_google_users_with_same_name_get_unique_usernames(client: TestClient) -> None:
    names = [
        _google(client, sub, email)["user"]["username"]
        for sub, email in (("1", "sam@a.example"), ("2", "sam@b.example"), ("3", "sam@c.example"))
    ]
    assert names == ["sam", "sam2", "sam3"]


@pytest.mark.usefixtures("owned")
def test_google_account_follows_email_change(session: Session) -> None:
    first = user_for_google_login(session, _idinfo("4004", _ADMIN_EMAIL))
    assert first.role == "admin"
    again = user_for_google_login(session, _idinfo("4004", "new@example.com"))
    assert (again.id, again.email, again.role) == (first.id, "new@example.com", "user")


def test_reassigned_email_does_not_open_the_old_account(session: Session) -> None:
    """A company can give an address to a new employee, who has another Google id."""
    user_for_google_login(session, _idinfo("5005", "desk@example.com"))
    with pytest.raises(HTTPException) as exc:
        user_for_google_login(session, _idinfo("6006", "desk@example.com"))
    assert exc.value.status_code == 403


def test_closed_registration(client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the first account can be registered; Google users need to be listed."""
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", False)
    monkeypatch.setattr(settings, "ALLOWED_EMAILS", "Friend@example.com")
    _register(client, "owner", "owner@example.com")
    body = {"username": "stranger", "email": "stranger@example.com", "password": _PASSWORD}
    assert client.post(f"{_API}/register", json=body).status_code == 403
    # Listing an email helps only Google logins, because a password account does not prove it.
    assert client.post(f"{_API}/register", json={**body, "email": "friend@example.com"}).status_code == 403
    assert client.post(f"{_API}/google", json={"id_token": "71:stranger@example.com"}).status_code == 403
    assert _google(client, "72", "friend@example.com")["user"]["role"] == "user"
    assert _google(client, "73", _ADMIN_EMAIL)["user"]["role"] == "admin"

    monkeypatch.setattr(settings, "ALLOWED_EMAILS", "")
    _google(client, "72", "friend@example.com")  # Existing accounts are not affected.
    assert len(session.exec(select(User)).all()) == 3


def test_refused_google_redirect_returns_to_the_web_ui(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", False)
    _register(client, "owner", "owner@example.com")
    response = client.post(
        f"{_API}/google/login", data={"credential": "8:nobody@example.com"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert "/#login_error=Registration%20is%20closed" in response.headers["location"]


def test_account_is_locked_after_too_many_wrong_passwords(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock does not depend on the address and does not reveal whether the account exists."""
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILURES", 3)
    _register(client, "owner", "owner@example.com")
    for name in ("owner", "nobody"):
        wrong = {"username": name, "password": "wrong"}
        codes = [client.post(f"{_API}/token", data=wrong).status_code for _ in range(4)]
        assert codes == [401, 401, 401, 429]
    locked = _login(client, "owner")
    assert locked.status_code == 429
    assert int(locked.headers["retry-after"]) > 0
    monkeypatch.setattr(settings, "LOGIN_LOCKOUT_SECONDS", 0)
    assert _login(client, "owner").status_code == 200


@pytest.mark.parametrize(
    "idinfo",
    [
        _idinfo("5", _ADMIN_EMAIL, verified=False),
        _idinfo("5", _ADMIN_EMAIL, verified=None),
        _idinfo("5", None),
    ],
)
def test_google_login_requires_verified_email(session: Session, idinfo: dict) -> None:
    with pytest.raises(HTTPException) as exc:
        user_for_google_login(session, idinfo)
    assert exc.value.status_code == 401
    assert session.exec(select(User)).all() == []
