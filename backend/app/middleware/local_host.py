"""Protect the desktop edition from websites that point their own name at this computer."""

import ipaddress
import socket

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def is_local_host_header(value: str) -> bool:
    """
    Check that a ``Host`` header addresses this computer directly.

    In a DNS rebinding attack a website resolves its own domain to 127.0.0.1, so that its scripts
    can call the local API. The browser then still sends that domain as ``Host``. An IP address,
    ``localhost`` or the computer's own name cannot belong to a website.

    Args:
        value: The header, with or without a port.
    """
    host = value.strip().lower()
    host = host[1:].split("]")[0] if host.startswith("[") else host.split(":")[0]
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        own_name = socket.gethostname().lower()
        return host in {"localhost", own_name, f"{own_name}.local"}


class LocalHostMiddleware:
    """Reject requests with a foreign ``Host`` header."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the request on, or answer 400."""
        if scope["type"] in ("http", "websocket") and not is_local_host_header(Headers(scope=scope).get("host", "")):
            await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
            return
        await self._app(scope, receive, send)
