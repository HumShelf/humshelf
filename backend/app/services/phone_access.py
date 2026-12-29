"""Let phones in the same network use the desktop app, protected by a PIN."""

import asyncio
import contextlib
import ipaddress
import os
import secrets
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Iterator, Optional

import uvicorn
from starlette.types import ASGIApp

from app.config import settings
from app.standalone import network_category, preferences
from app.utils.logger import setup_logger

if TYPE_CHECKING:
    from zeroconf import Zeroconf

_logger = setup_logger(__name__)

_PIN_FILE = "pair_pin"
_START_TIMEOUT_SEC = 5.0
_ALL_NETWORK_CARDS = "0.0.0.0"


class PhoneAccessError(Exception):
    """The setting cannot be changed; the message is meant for the user."""


class _PhoneServer(uvicorn.Server):
    """Second listener of the same app. The main server handles the signals of the process."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        """Leave Ctrl+C to the main server."""
        yield


class _Listener:
    """The running listener."""

    def __init__(self, server: _PhoneServer, task: "asyncio.Task[None]", port: int) -> None:
        self.server = server
        self.task = task
        self.port = port
        self.announcement = asyncio.create_task(asyncio.to_thread(announce, port))


_listener: Optional[_Listener] = None
_lock = asyncio.Lock()
# Port of the main server if the launcher opened it to the network (HUMSHELF_REMOTE).
_launcher_port: Optional[int] = None


def network_address() -> Optional[str]:
    """Return this computer's IPv4 address in the local network, or None without a network."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))  # No packet is sent; this only selects the network card.
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if ipaddress.ip_address(address).is_loopback else address


def load_or_create_pin(data_dir: str) -> str:
    """Return the PIN: the one from the environment, or a stored one that is created once."""
    override = os.environ.get("HUMSHELF_PAIRING_PIN", "").strip()
    if override:
        return override
    file = Path(data_dir) / _PIN_FILE
    try:
        stored = file.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        stored = ""
    if stored:
        return stored
    pin = f"{secrets.randbelow(1_000_000):06d}"
    try:
        file.write_text(pin, encoding="utf-8")
    except OSError:
        _logger.warning("phone_access: the PIN cannot be stored, so it changes with each start")
    return pin


def announce(port: int) -> Optional["Zeroconf"]:
    """
    Announce HumShelf as ``_humshelf._tcp`` in the network, so that the mobile app finds it.

    Returns:
        The announcement, which ends with its ``close()``, or None if that is not possible.
    """
    address = network_address()
    if address is None:
        return None
    try:
        from zeroconf import ServiceInfo, Zeroconf

        name = socket.gethostname()
        info = ServiceInfo(
            "_humshelf._tcp.local.",
            f"HumShelf on {name}._humshelf._tcp.local.",
            addresses=[socket.inet_aton(address)],
            port=port,
            properties={"path": "/", "api": "/api/v1"},
            server=f"{name}.local.",
        )
        zeroconf = Zeroconf()
        zeroconf.register_service(info)
        return zeroconf
    except Exception as exc:  # pylint: disable=broad-exception-caught  # the address can still be typed
        _logger.warning("phone_access: not announced in the network: %s", exc)
        return None


def set_launcher_port(port: int) -> None:
    """Remember that the launcher has opened the main server to the network, so there is nothing to switch."""
    global _launcher_port  # pylint: disable=global-statement
    _launcher_port = port


def describe() -> dict:
    """Return whether phones can connect, and what to enter there."""
    port = _launcher_port or (_listener.port if _listener else None)
    address = network_address() if port else None
    return {
        "enabled": port is not None,
        "fixed": _launcher_port is not None,
        "address": f"http://{address}:{port}" if address else None,
        "pin": settings.LOCAL_PAIRING_PIN if port else None,
        "public_network": network_category.is_public(address),
    }


async def change(enabled: bool, app: ASGIApp) -> None:
    """
    Open or close the app to the network, and store the choice for the next start.

    Args:
        enabled: Whether phones may connect.
        app: The app that answers them.

    Raises:
        PhoneAccessError: If the choice cannot be changed or stored.
    """
    if _launcher_port is not None:
        raise PhoneAccessError("This is set by the HUMSHELF_REMOTE environment variable")
    async with _lock:
        if enabled:
            await _start(app)
        else:
            await _stop()
        try:
            preferences.save(Path(settings.DATA_DIR), **{preferences.PHONE_ACCESS: enabled})
        except OSError as exc:
            raise PhoneAccessError("The choice could not be saved for the next start") from exc


async def resume(app: ASGIApp) -> None:
    """Open the app to the network at its start, if the user has turned that on."""
    wanted = preferences.load(Path(settings.DATA_DIR)).get(preferences.PHONE_ACCESS) is True
    if _launcher_port is not None or not wanted:
        return
    async with _lock:
        try:
            await _start(app)
        except PhoneAccessError as exc:
            _logger.error("phone_access: %s", exc)


async def close() -> None:
    """Close the listener when the app ends. The choice stays."""
    async with _lock:
        await _stop()


def _open_socket() -> socket.socket:
    """Listen on all network cards, on the usual port if it is free."""
    error: Optional[OSError] = None
    for port in (settings.PHONE_ACCESS_PORT, 0):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # On Windows, SO_REUSEADDR would let two programs share a port.
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        listener.setsockopt(socket.SOL_SOCKET, exclusive if exclusive is not None else socket.SO_REUSEADDR, 1)
        try:
            listener.bind((_ALL_NETWORK_CARDS, port))
            return listener
        except OSError as exc:
            listener.close()
            error = exc
    raise PhoneAccessError("HumShelf could not be opened to the network") from error


async def _start(app: ASGIApp) -> None:
    global _listener  # pylint: disable=global-statement
    if _listener is not None:
        return
    listener = _open_socket()
    port = listener.getsockname()[1]
    # lifespan off: the app has been started by the main server. proxy_headers off: no proxy sits in front, so clients
    # must not choose their address, which decides what only this computer may do.
    config = uvicorn.Config(
        app, lifespan="off", log_config=None, access_log=False, proxy_headers=False, timeout_graceful_shutdown=2
    )
    server = _PhoneServer(config)
    # Before the first request can arrive.
    settings.LOCAL_PAIRING_PIN = load_or_create_pin(settings.DATA_DIR)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    deadline = asyncio.get_running_loop().time() + _START_TIMEOUT_SEC
    while not server.started and not task.done() and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.02)
    if not server.started:
        task.cancel()
        listener.close()
        settings.LOCAL_PAIRING_PIN = ""
        raise PhoneAccessError("HumShelf could not be opened to the network")
    _listener = _Listener(server, task, port)
    _logger.info("phone_access: on port=%s", port)


async def _stop() -> None:
    global _listener  # pylint: disable=global-statement
    if _listener is None:
        return
    running, _listener = _listener, None
    settings.LOCAL_PAIRING_PIN = ""
    running.server.should_exit = True
    await running.task
    announcement = await running.announcement
    if announcement is not None:
        await asyncio.to_thread(announcement.close)
    _logger.info("phone_access: off")
