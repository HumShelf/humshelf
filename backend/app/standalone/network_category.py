"""Find out whether Windows treats a network as public, where its firewall blocks phones."""

import contextlib
import ctypes
import sys
import uuid
from typing import Any, Iterator, Optional

from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

_CLASS_NETWORK_LIST_MANAGER = uuid.UUID("DCB00C01-570F-4A9B-8D69-199FDBA5723B")
_INTERFACE_NETWORK_LIST_MANAGER = uuid.UUID("DCB00000-570F-4A9B-8D69-199FDBA5723B")
_CLSCTX_ALL = 23
_CATEGORY_PUBLIC = 0

# Positions of the methods in the interfaces of netlistmgr.h.
_RELEASE = 2
_MANAGER_GET_NETWORK_CONNECTIONS = 9
_ENUM_NEXT = 8
_CONNECTION_GET_NETWORK = 7
_CONNECTION_GET_ADAPTER_ID = 12
_NETWORK_GET_CATEGORY = 18


def is_public(address: Optional[str]) -> bool:
    """
    Tell whether Windows treats the network of an address as public.

    Args:
        address: IPv4 address of this computer.

    Returns:
        False also on other systems, and if it cannot be found out.
    """
    if sys.platform != "win32" or not address:
        return False
    try:
        adapter = _adapter_id(address)
        return adapter is not None and _categories().get(adapter) == _CATEGORY_PUBLIC
    except (OSError, ValueError) as exc:
        _logger.warning("network_category: not found out: %s", exc)
        return False


def _adapter_id(address: str) -> Optional[uuid.UUID]:
    """Return the ID of the network card that has an address."""
    import ifaddr  # Comes with zeroconf, which only the desktop app has.

    for adapter in ifaddr.get_adapters():
        if any(ip.ip == address for ip in adapter.ips):
            return uuid.UUID(adapter.name)
    return None


def _call(pointer: ctypes.c_void_p, position: int, *arguments: Any) -> int:
    """Call a method of a COM object. Raises OSError if it fails."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(type(argument) for argument in arguments))
    return prototype(table[position])(pointer, *arguments)


@contextlib.contextmanager
def _released(pointer: ctypes.c_void_p) -> Iterator[ctypes.c_void_p]:
    """Release a COM object after its use."""
    try:
        yield pointer
    finally:
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[_RELEASE])(pointer)


def _get(pointer: ctypes.c_void_p, position: int) -> ctypes.c_void_p:
    """Call a method that returns another COM object."""
    result = ctypes.c_void_p()
    _call(pointer, position, ctypes.pointer(result))
    return result


def _categories() -> dict[uuid.UUID, int]:
    """Return the category of each connected network, by the ID of its network card."""
    ole32 = ctypes.WinDLL("ole32")
    # Negative if this thread uses COM in another way already. That is no problem, but then it is not ours to end.
    initialized = ole32.CoInitializeEx(None, 0) >= 0
    try:
        manager = ctypes.c_void_p()
        create = ole32.CoCreateInstance
        create.restype = ctypes.HRESULT
        create(
            _CLASS_NETWORK_LIST_MANAGER.bytes_le,
            None,
            _CLSCTX_ALL,
            _INTERFACE_NETWORK_LIST_MANAGER.bytes_le,
            ctypes.byref(manager),
        )
        with _released(manager), _released(_get(manager, _MANAGER_GET_NETWORK_CONNECTIONS)) as connections:
            return dict(_read(connections))
    finally:
        if initialized:
            ole32.CoUninitialize()


def _read(connections: ctypes.c_void_p) -> Iterator[tuple[uuid.UUID, int]]:
    """Go through a list of connections."""
    while True:
        connection, count = ctypes.c_void_p(), ctypes.c_ulong()
        _call(connections, _ENUM_NEXT, ctypes.c_ulong(1), ctypes.pointer(connection), ctypes.pointer(count))
        if not count.value:
            return
        with _released(connection):
            adapter, category = ctypes.create_string_buffer(16), ctypes.c_int()
            _call(connection, _CONNECTION_GET_ADAPTER_ID, ctypes.pointer(adapter))
            with _released(_get(connection, _CONNECTION_GET_NETWORK)) as network:
                _call(network, _NETWORK_GET_CATEGORY, ctypes.pointer(category))
            yield uuid.UUID(bytes_le=adapter.raw), category.value
