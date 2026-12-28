"""Logging setup: one console and one file handler for the whole app."""

import json
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

from app.config import settings
from app.logging_redaction import AccessLogRedactFilter, SecretRedactFilter
from app.request_context import request_id_ctx


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        return True


class _JsonFormatter(logging.Formatter):
    """Emit each log record as a single-line JSON object for log aggregation tools."""

    def format(self, record: logging.LogRecord) -> str:
        obj: dict = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            obj["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(obj, ensure_ascii=False)


def _make_formatter() -> logging.Formatter:
    """Return a JSON formatter when LOG_FORMAT=json, otherwise human-readable."""
    if os.environ.get("LOG_FORMAT", "").lower() == "json":
        return _JsonFormatter()
    return logging.Formatter(
        "%(asctime)s - %(request_id)s - %(name)s - %(levelname)s - %(message)s"
    )


_APP_LOGGER = "app"
_setup_lock = threading.Lock()


def _log_file() -> str | None:
    """Return the log file path: the database volume in Docker, the data folder on the desktop."""
    if settings.is_standalone():
        return os.path.join(settings.DATA_DIR, "logs", "app.log")
    return "/app/db/app.log" if os.path.exists("/app/db") else None


def _configure_handlers() -> None:
    """Attach the handlers to the ``app`` logger, which all modules pass their records to."""
    app_logger = logging.getLogger(_APP_LOGGER)
    with _setup_lock:
        if app_logger.handlers:
            return
        # The installed desktop app has no console.
        frozen = getattr(sys, "frozen", False)
        handlers: list[logging.Handler] = [] if frozen else [logging.StreamHandler(sys.stdout)]
        log_file = _log_file()
        if log_file:
            try:
                # One handler per file: with several, some keep writing to the rotated file.
                handlers.append(
                    RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
                )
            except OSError as exc:
                print(f"Cannot write the log file {log_file}: {exc}", file=sys.stderr)
        for handler in handlers:
            handler.setFormatter(_make_formatter())
            handler.addFilter(_RequestIdFilter())
            handler.addFilter(SecretRedactFilter())
            app_logger.addHandler(handler)
        app_logger.setLevel(logging.INFO)
        logging.getLogger("uvicorn.access").addFilter(AccessLogRedactFilter())


def setup_logger(name: str) -> logging.Logger:
    """
    Return the logger of a module.

    Args:
        name: The module's ``__name__``.
    """
    _configure_handlers()
    return logging.getLogger(name)
