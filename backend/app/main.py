import asyncio
import os
import threading
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest

from app.api_constants import API_V1_PREFIX
from app.config import settings
from app.db import ensure_admin_roles, init_db
from app.error_handlers import register_exception_handlers
from app.indexer import run_indexer
from app.limiter_ext import limiter
from app.middleware.local_host import LocalHostMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.routers import ai, auth, playlists, public_config, system, tracks
from app.services import maintenance, phone_access
from app.services.track_merge import merge_duplicate_tracks
from app.utils.logger import setup_logger
from app.watcher import follow_library

_logger = setup_logger(__name__)

_ZEBRA_PATH = "/zebra"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Lifecycle manager for the FastAPI application.
    Replaces deprecated 'startup' and 'shutdown' events.
    """
    _logger.info("Initializing HumShelf Backend...")
    init_db()
    ensure_admin_roles()

    # Clear stale is_cached flags whose files were lost (e.g. /tmp wiped on container restart).
    from app.services.track_repair import repair_stale_tracks
    _repair_stats = repair_stale_tracks()
    _logger.info("Startup cache repair: %s", _repair_stats)
    merge_duplicate_tracks()

    # Run indexer on startup in background
    indexing_thread = threading.Thread(target=run_indexer, daemon=True)
    indexing_thread.start()

    # Start watcher in background
    watcher_thread = threading.Thread(target=follow_library, daemon=True)
    watcher_thread.start()

    # Print DB diagnostics
    from sqlmodel import Session, col, func, select

    from app.db import engine
    from app.models import Track

    with Session(engine) as session:
        count = session.exec(select(func.count(col(Track.id)))).one()
        _logger.info("Database loaded. Total tracks indexed: %s", count)
        if count == 0:
            _logger.warning(
                "No tracks found in database! Please check your MUSIC_PATH or DB file."
            )
        if not settings.YOUTUBE_ENABLED:
            hidden = session.exec(
                select(func.count(col(Track.id))).where(Track.source_type == "youtube", col(Track.local_path).is_(None))
            ).one()
            if hidden:
                _logger.warning(
                    "YouTube is off, so %s YouTube tracks cannot be played. Set YOUTUBE_ENABLED=true to use them.",
                    hidden,
                )

    # Remove any *.download files left over from a crashed/interrupted stream.
    import glob as _glob
    for _stale in _glob.glob(os.path.join(settings.TEMP_DIR, "*.download")) + \
                  _glob.glob(os.path.join(settings.CACHE_DIR, "*.download")):
        try:
            os.remove(_stale)
            _logger.info("Removed stale partial download: %s", _stale)
        except Exception:
            pass

    maintenance_task = asyncio.create_task(maintenance.run_daily())
    if settings.is_standalone():
        await phone_access.resume(_app)

    _logger.info("Startup complete")
    yield
    maintenance_task.cancel()
    await phone_access.close()
    _logger.info("Shutting down HumShelf Backend...")


app = FastAPI(
    title="HumShelf API",
    description="Backend API for HumShelf music ecosystem.",
    lifespan=lifespan,
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
    redoc_url="/redoc" if settings.API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if settings.API_DOCS_ENABLED else None,
)

app.state.limiter = limiter
register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://localhost:8000",
        "http://localhost:3000",
        "http://127.0.0.1:8000",
        "http://127.0.0.1:3000",
        *([f"https://{settings.DOMAIN}", f"https://api.{settings.DOMAIN}"] if settings.DOMAIN else []),
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "X-Has-More"],
)
app.add_middleware(RequestContextMiddleware)
if settings.is_standalone():
    app.add_middleware(LocalHostMiddleware)


def _content_security_policy(path: str) -> str:
    """
    Build the policy for a page.

    Inline scripts are blocked, so injected text cannot run as code. The Zebra game is a single
    self-contained file and is the only page that needs them.
    """
    script_src = "script-src 'self' 'unsafe-inline'" if path == _ZEBRA_PATH else (
        "script-src 'self' https://accounts.google.com"
    )
    return (
        "default-src 'self'; "
        f"{script_src}; "
        "style-src 'self' 'unsafe-inline' https://accounts.google.com; "
        "frame-src https://accounts.google.com; "
        "font-src 'self'; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://accounts.google.com; "
        "media-src 'self' blob:; "
        "object-src 'none'; "
        "base-uri 'none';"
    )


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add defensive HTTP security headers to every response."""

    async def dispatch(self, request: StarletteRequest, call_next):  # type: ignore[override]
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", _content_security_policy(request.url.path))
        return response


app.add_middleware(_SecurityHeadersMiddleware)

# Versioned JSON API
app.include_router(public_config.router, prefix=API_V1_PREFIX)
app.include_router(auth.router, prefix=API_V1_PREFIX)
app.include_router(tracks.router, prefix=API_V1_PREFIX)
app.include_router(playlists.router, prefix=API_V1_PREFIX)
app.include_router(system.router, prefix=API_V1_PREFIX)
app.include_router(ai.router, prefix=API_V1_PREFIX)

# Health Check — validates DB connectivity and cache directory availability.
@app.get("/health")
def health() -> JSONResponse:
    from sqlmodel import Session, func, select

    from app.db import engine
    from app.models import Track

    checks: dict = {}
    try:
        with Session(engine) as s:
            s.exec(select(func.count()).select_from(Track)).one()
        checks["db"] = "ok"
    except Exception:  # pylint: disable=broad-exception-caught
        _logger.exception("Health check: database error")
        checks["db"] = "error"

    checks["cache_dir"] = "ok" if os.path.isdir(settings.CACHE_DIR) else "missing"

    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(
        content={"status": "healthy" if healthy else "degraded", "checks": checks},
        status_code=200 if healthy else 503,
    )


# Mount the web frontend (Static HTML/JS/CSS)
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    async def read_index():
        return FileResponse(os.path.join(static_dir, "index.html"))

    @app.get(_ZEBRA_PATH)
    async def read_zebra_game():
        """Serve the standalone Zebra Logic puzzle game."""
        return FileResponse(os.path.join(static_dir, "games", "zebra.html"))

else:
    _logger.warning(
        "Web static folder '%s' not found. Frontend will not be served.", static_dir
    )
