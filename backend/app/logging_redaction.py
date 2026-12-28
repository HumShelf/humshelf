"""Filters that keep secrets out of the logs."""

import logging
import re

_BEARER = re.compile(r"(?i)(authorization:\s*bearer\s+)[^\s]+", re.MULTILINE)
_STREAM_QS = re.compile(
    r"([?&])(?:sig|token)=[^&\s]*",
    re.IGNORECASE,
)


def _scrub(text: str) -> str:
    text = _BEARER.sub(r"\1[REDACTED]", text)
    text = _STREAM_QS.sub(r"\1[REDACTED]", text)
    return text


class AccessLogRedactFilter(logging.Filter):
    """Remove stream signatures from uvicorn's access log, whose formatter needs ``args`` unchanged."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Scrub every text argument, one of which is the request path."""
        if isinstance(record.args, tuple):
            record.args = tuple(_scrub(arg) if isinstance(arg, str) else arg for arg in record.args)
        return True


class SecretRedactFilter(logging.Filter):
    """
    Remove bearer tokens and stream signatures from log records (formatted message).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = _scrub(msg)
        record.msg = clean
        record.args = ()
        return True
