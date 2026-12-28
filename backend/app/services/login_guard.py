"""Lock an account, or the pairing PIN, after too many wrong attempts from any address."""

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from fastapi import HTTPException

from app.config import settings
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

# Names come from the client, so the table must not grow without limit.
_MAX_KEYS = 10_000


@dataclass
class _Failures:
    """Wrong attempts for one key since ``since``."""

    since: float
    count: int = 0


class LoginGuard:
    """
    Counts failed logins per account, independent of the client address.

    Rate limits work per address, which a distributed attack avoids. After ``LOGIN_MAX_FAILURES``
    wrong attempts the key is locked until ``LOGIN_LOCKOUT_SECONDS`` have passed since the first one.
    """

    def __init__(self) -> None:
        self._failures: OrderedDict[str, _Failures] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """
        Raise an error if the key is locked.

        Raises:
            HTTPException: 429 with a ``Retry-After`` header.
        """
        with self._lock:
            entry = self._current(key)
            if entry is None or entry.count < settings.LOGIN_MAX_FAILURES:
                return
            wait = max(1, int(entry.since + settings.LOGIN_LOCKOUT_SECONDS - time.monotonic()))
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts, try again later",
            headers={"Retry-After": str(wait)},
        )

    def failed(self, key: str) -> None:
        """Record a wrong attempt."""
        with self._lock:
            entry = self._current(key)
            if entry is None:
                entry = self._failures[key] = _Failures(time.monotonic())
                if len(self._failures) > _MAX_KEYS:
                    self._failures.popitem(last=False)
            entry.count += 1
            locked = entry.count == settings.LOGIN_MAX_FAILURES
        if locked:
            _logger.warning("login_guard: locked key=%s failures=%d", key, settings.LOGIN_MAX_FAILURES)

    def succeeded(self, key: str) -> None:
        """Forget earlier wrong attempts."""
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        """Forget everything (used by tests)."""
        with self._lock:
            self._failures.clear()

    def _current(self, key: str) -> _Failures | None:
        """Return the entry for a key, dropping it once its time is over."""
        entry = self._failures.get(key)
        if entry and time.monotonic() - entry.since >= settings.LOGIN_LOCKOUT_SECONDS:
            del self._failures[key]
            return None
        return entry


login_guard = LoginGuard()
