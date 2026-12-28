"""Housekeeping that runs at startup and once a day."""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, col, delete

from app.config import settings
from app.db import engine
from app.models import PlayHistory, RefreshToken
from app.services.cache_manager import enforce_cache_limits
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

_INTERVAL_SEC = 24 * 3600


def delete_expired_rows(session: Session) -> tuple[int, int]:
    """
    Delete old play events and expired refresh tokens.

    Returns:
        The number of deleted play events and tokens.
    """
    now = datetime.now(timezone.utc)
    oldest = now - timedelta(days=settings.PLAY_HISTORY_DAYS)
    plays = session.execute(delete(PlayHistory).where(col(PlayHistory.played_at) < oldest)).rowcount
    tokens = session.execute(delete(RefreshToken).where(col(RefreshToken.expires_at) < now)).rowcount
    session.commit()
    return plays, tokens


def run_once() -> None:
    """Do all housekeeping now."""
    with Session(engine) as session:
        plays, tokens = delete_expired_rows(session)
    _logger.info("maintenance: deleted play_events=%d expired_tokens=%d", plays, tokens)
    enforce_cache_limits()


async def run_daily() -> None:
    """Do all housekeeping now and then once a day, until cancelled."""
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:  # pylint: disable=broad-exception-caught  # must run again tomorrow
            _logger.exception("maintenance: run failed")
        await asyncio.sleep(_INTERVAL_SEC)
