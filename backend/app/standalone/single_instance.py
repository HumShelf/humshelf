"""Keep a second start of the desktop app from opening the same database again (Windows only)."""

import ctypes
import hashlib
import json
import sys
import webbrowser
from pathlib import Path
from typing import Any

WINDOW_TITLE = "HumShelf"
# The installer waits for the app to close while this name exists (AppMutex in HumShelf.iss).
_INSTALLER_MUTEX = "HumShelf"
_ERROR_ALREADY_EXISTS = 183
_SW_RESTORE = 9
# Windows releases a mutex when the process ends, however it ends.
_held: list[int] = []


def _windows_api() -> Any:
    """Return the Windows system libraries, or None on other systems."""
    return ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None


def acquire(data_dir: Path) -> bool:
    """
    Claim a data folder for this process.

    Returns:
        False if another process uses the folder already.
    """
    kernel32 = _windows_api()
    if kernel32 is None:
        return True
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    folder = hashlib.sha256(str(data_dir).lower().encode("utf-8")).hexdigest()[:16]
    handle = kernel32.CreateMutexW(None, False, f"HumShelf-{folder}")
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        return False
    _held.extend([handle, kernel32.CreateMutexW(None, False, _INSTALLER_MUTEX)])
    return True


def show_running(data_dir: Path) -> None:
    """Bring the window of the running app to the front, or open its page if it runs in the browser."""
    if sys.platform == "win32":
        user32 = ctypes.WinDLL("user32")
        user32.FindWindowW.restype = ctypes.c_void_p
        window = user32.FindWindowW(None, WINDOW_TITLE)
        if window:
            user32.ShowWindow(ctypes.c_void_p(window), _SW_RESTORE)
            user32.SetForegroundWindow(ctypes.c_void_p(window))
            return
    try:
        url = json.loads((data_dir / "runtime.json").read_text(encoding="utf-8"))["url"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    webbrowser.open(url)
