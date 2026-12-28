"""Only configured proxies may tell the server which address a client has."""

from typing import Optional

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.client_address import client_address, rate_limit_key
from app.config import settings
from app.limiter_ext import limiter
from app.main import app


def _request(peer: str, forwarded: Optional[str] = None, cloudflare: Optional[str] = None) -> Request:
    headers = []
    if forwarded:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    if cloudflare:
        headers.append((b"cf-connecting-ip", cloudflare.encode()))
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


@pytest.mark.parametrize(
    ("trusted", "peer", "forwarded", "cloudflare", "expected"),
    [
        ("", "203.0.113.9", "1.1.1.1", "2.2.2.2", "203.0.113.9"),
        ("172.16.0.0/12", "203.0.113.9", "1.1.1.1", "2.2.2.2", "203.0.113.9"),
        ("172.16.0.0/12", "172.18.0.5", "203.0.113.9", None, "203.0.113.9"),
        # The client wrote 1.1.1.1 itself; the proxy appended the real address.
        ("172.16.0.0/12", "172.18.0.5", "1.1.1.1, 203.0.113.9", "2.2.2.2", "203.0.113.9"),
        ("172.16.0.0/12", "172.18.0.5", "203.0.113.9, 172.18.0.7", None, "203.0.113.9"),
        # Cloudflare tunnel, then a proxy that replaces the header with the tunnel's address.
        ("172.16.0.0/12", "172.18.0.5", "172.18.0.7", "203.0.113.9", "203.0.113.9"),
        ("172.16.0.0/12", "172.18.0.5", "garbage", None, "172.18.0.5"),
        ("172.16.0.0/12", "172.18.0.5", None, None, "172.18.0.5"),
        ("10.0.0.1, 172.16.0.0/12", "::ffff:172.18.0.5", "2001:db8::1", None, "2001:db8::1"),
    ],
)
def test_client_address(
    monkeypatch: pytest.MonkeyPatch, trusted: str, peer: str, forwarded: str, cloudflare: str, expected: str
) -> None:
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", trusted)
    assert client_address(_request(peer, forwarded, cloudflare)) == expected


def test_ipv6_clients_share_one_limit_per_network() -> None:
    assert rate_limit_key(_request("2001:db8::1")) == rate_limit_key(_request("2001:db8::ffff:1"))
    assert rate_limit_key(_request("2001:db8::1")) != rate_limit_key(_request("2001:db8:0:1::1"))


def test_changing_the_header_does_not_avoid_the_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILURES", 1000)
    limiter.reset()
    client = TestClient(app, client=("203.0.113.9", 1))
    codes = [
        client.post(
            "/api/v1/auth/token",
            data={"username": "x", "password": "y"},
            headers={"X-Forwarded-For": f"9.9.9.{n}", "CF-Connecting-IP": f"8.8.8.{n}"},
        ).status_code
        for n in range(17)
    ]
    limiter.reset()
    assert codes == [401] * 15 + [429] * 2
