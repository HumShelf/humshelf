"""Environment-driven application settings (Pydantic ``BaseSettings``)."""

import importlib.util
import os
import secrets
import warnings
from pathlib import Path
from typing import Optional

from pydantic import PrivateAttr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.standalone import app_dirs, preferences

# --- Run profiles (see docs/features-v7.md) ---------------------------------
# "server"     — Docker / Pi deployment behind a tunnel: /app/* paths, OAuth, multi-user.
# "standalone" — self-contained desktop app on a user's own PC: loopback bind,
#                OS user-data dirs, local single-user auth, OAuth optional.
PROFILE_SERVER = "server"
PROFILE_STANDALONE = "standalone"

# yt-dlp client selection used when YTDLP_YOUTUBE_PLAYER_CLIENT is unset or blank.
DEFAULT_YOUTUBE_PLAYER_CLIENT = "default"

# Container path defaults — applied only when a path is left blank in the server profile.
_SERVER_DB_DIR = Path("/app/db")
# Value in the .env.example of older versions. Everybody knows it, so it must not sign logins.
_EXAMPLE_JWT_SECRET = "your_random_jwt_secret_here"
# In the data folder of the desktop app: the Gemini key that the user entered.
GEMINI_KEY_FILE = "gemini.key"
_SERVER_PATH_DEFAULTS = {
    "MUSIC_PATH": "/app/library",
    "CACHE_DIR": "/app/cache",
    "TEMP_DIR": "/tmp/humshelf_cache",
}


class Settings(BaseSettings):
    """
    Application configuration settings loaded from environment variables.
    """
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # Run profile: "server" (default, Docker/Pi) or "standalone" (self-contained desktop app).
    APP_PROFILE: str = PROFILE_SERVER
    # Root for the standalone data dir (DB, library, logs, local secret). Blank = OS default
    # via platformdirs. Ignored in the server profile.
    DATA_DIR: str = ""

    # Public domain of this server, e.g. music.example.com. Blank = not reachable from the internet.
    DOMAIN: str = ""
    # Google login is optional. JWT_SECRET is generated on the first run and stored next to the database. The desktop
    # app (standalone) also creates its single local account by itself.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    JWT_SECRET: str = ""
    ALGORITHM: str = "HS256"
    # Blank by default; resolved per-profile in _apply_profile (Docker path vs. user-data dir).
    DATABASE_URL: str = ""
    # Short-lived access token (use refresh token for renewal).
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    # Comma-separated emails that receive the admin role (case-insensitive). Applies to Google
    # logins only: the email of a password account is not verified.
    ADMIN_EMAILS: str = ""
    # Comma-separated account ids that receive the admin role, for servers without Google login.
    ADMIN_USER_IDS: str = ""
    # Let anyone create an account. When off, the first account can still be registered on an empty
    # server, and Google logins listed in ALLOWED_EMAILS or ADMIN_EMAILS can create theirs.
    REGISTRATION_ENABLED: bool = False
    # Comma-separated emails that may open an account with a Google login (case-insensitive).
    ALLOWED_EMAILS: str = ""
    # Wrong passwords (or pairing PINs) before the account (or pairing) is locked, and for how long.
    LOGIN_MAX_FAILURES: int = 10
    LOGIN_LOCKOUT_SECONDS: int = 900
    # Reverse proxies (addresses or CIDR ranges, comma-separated) whose X-Forwarded-For and
    # CF-Connecting-IP headers are believed. Blank = none, so clients cannot fake their address.
    TRUSTED_PROXIES: str = ""
    # Serve the interactive API documentation at /docs, /redoc and /openapi.json.
    API_DOCS_ENABLED: bool = False
    # HMAC for signed stream URLs; defaults to JWT_SECRET if empty.
    STREAM_URL_SIGNING_SECRET: str = ""
    STREAM_URL_TTL_SECONDS: int = 600
    # Standalone "Home Remote" (docs/features-v7.md §6): when non-empty (standalone only),
    # POST /auth/pair lets a LAN device exchange this PIN for tokens. Set by the desktop
    # launcher when remote access is opted into; empty disables pairing.
    LOCAL_PAIRING_PIN: str = ""
    # Port that phones connect to, if the user lets them. Another one is used if it is taken.
    PHONE_ACCESS_PORT: int = 8810

    # Optional / Extra fields from .env. Paths default per-profile in _apply_profile when blank.
    MUSIC_PATH: str = ""
    CACHE_DIR: str = ""
    TEMP_DIR: str = ""
    # Absolute path to the ffmpeg binary. Blank = resolve from PATH / venv (server); the
    # standalone bundle points this at its vendored static ffmpeg build (docs/features-v7.md §3.3).
    FFMPEG_PATH: str = ""
    API_SUBDOMAIN: Optional[str] = None
    # e.g. https://api.example.com — used for signed stream URLs and GET /api/v1/config when
    # the app is reached via an internal URL (Docker network) but clients use a public host.
    PUBLIC_API_BASE_URL: Optional[str] = None
    # Search, play and save songs from YouTube. When off, HumShelf does not contact YouTube, and only plays songs that
    # are on disk. The desktop app has a switch for it, which counts unless this setting is given.
    YOUTUBE_ENABLED: bool = False
    _youtube_fixed: bool = PrivateAttr(default=True)
    # YouTube / yt-dlp: datacenter IPs are often blocked with the default web client;
    # optional Netscape cookies.txt helps. Extra args: streamer._build_yt_dlp_argv.
    YTDLP_COOKIES_FILE: Optional[str] = None
    # Comma-separated yt-dlp YouTube clients (youtube:player_client=...). "default" lets
    # yt-dlp choose, so the list tracks YouTube changes with each yt-dlp upgrade; a pinned
    # "tv,web,mweb" lost its audio-only formats in late 2026. Solving signature/n challenges
    # needs a JS runtime (Deno or Node 20+) in PATH.
    # Avoid leading with "android" unless you supply a PO token (yt-dlp YouTube docs).
    YTDLP_YOUTUBE_PLAYER_CLIENT: str = DEFAULT_YOUTUBE_PLAYER_CLIENT
    YTDLP_EXTRA_ARGS: str = ""

    # --- Streaming pipeline tuning (Feature 1: fast YouTube playback) ---
    # Low-latency ffmpeg flags (nobuffer, low_delay) + small analyzeduration/probesize.
    STREAM_LOW_LATENCY: bool = True
    # Pass-through (stream-copy) audio when the source codec is browser-safe (opus/aac).
    # When False, audio is transcoded to MP3 (legacy behavior, higher CPU + slower first byte).
    STREAM_PASSTHROUGH: bool = True
    # ffmpeg probe window (microseconds / bytes). The pre-existing default was 10_000_000.
    STREAM_ANALYZEDURATION_US: int = 500_000
    STREAM_PROBESIZE_BYTES: int = 500_000
    # Bitrate used only when transcode fallback path runs.
    STREAM_TRANSCODE_BITRATE_KBPS: int = 128
    # Resolved direct-URL cache TTL for the yt-dlp Python-API resolver. googlevideo URLs
    # typically live ~6h; keep our TTL well under that and re-resolve on 403/410.
    YTDLP_RESOLVED_URL_TTL_SEC: int = 18_000
    # Emergency kill-switch: force the legacy subprocess pipeline even when the resolver is up.
    STREAM_FORCE_LEGACY_SUBPROCESS: bool = False
    # Bytes to accumulate from ffmpeg before sending the first HTTP chunk to the browser.
    # A larger value gives the browser a bigger initial burst (more buffered audio) at the
    # cost of a slightly higher start-up latency. 0 disables pre-buffering (legacy behaviour).
    STREAM_PREBUFFER_BYTES: int = 256 * 1024
    # Size (bytes) of each sequential HTTP Range request when pulling the resolved
    # googlevideo URL. Google throttles a single non-ranged full-file GET to ~playback
    # rate (causing mid-track stalls on non-cached tracks); fetching in ranged chunks
    # resets the per-connection throttle window each request and keeps the buffer full.
    # Set to 0 to disable ranged chunking and fall back to a single streaming GET.
    STREAM_HTTP_CHUNK_BYTES: int = 1024 * 1024
    # YouTube may issue a URL that answers 403 until a pre-roll ad would have ended (yt-dlp's
    # ``available_at``). Retry the same URL at this interval until then, for at most MAX_WAIT.
    # MAX_WAIT 0 disables the retries (any 403 drops the URL immediately).
    STREAM_AVAILABILITY_RETRY_SEC: float = 0.5
    STREAM_AVAILABILITY_MAX_WAIT_SEC: float = 30.0

    # Total plays (summed across ALL users) at which a YouTube track is promoted to the
    # persistent SSD cache. Global so popular tracks cache even when many users each play
    # them once, rather than requiring one user to replay the same track. Min 1.
    CACHE_PROMOTE_PLAY_THRESHOLD: int = 3
    # Size limits; the least recently played files are removed first. 0 = no limit.
    CACHE_MAX_SIZE_GB: float = 5.0  # persistent cache (CACHE_DIR)
    TEMP_MAX_SIZE_GB: float = 2.0  # recently played and prefetched tracks (TEMP_DIR)

    # Play events older than this are deleted; AI Shuffle only needs recent ones.
    PLAY_HISTORY_DAYS: int = 90

    # --- Library watcher ---
    # A new file is indexed once its size and modification time stay the same for this long.
    WATCHER_SETTLE_SECONDS: float = 3.0
    # Attempts to index a new file that cannot be read yet (the delay doubles, up to a minute).
    WATCHER_MAX_ATTEMPTS: int = 10

    # --- AI Shuffle (Groq LLM-backed radio mode) ---
    GROQ_API_KEY: Optional[str] = None
    # Reasoning model; Groq shut down llama-3.1-8b-instant in August 2026 in favour of this one.
    GROQ_MODEL: str = "openai/gpt-oss-20b"

    # --- Hum-to-Search (Gemini multimodal melody identification) ---
    # The desktop app has a field for the key, which counts unless this setting is given.
    GEMINI_API_KEY: Optional[str] = None
    _gemini_key_fixed: bool = PrivateAttr(default=True)
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    # Minimum confidence score (0-100) to accept a Gemini identification result.
    IDENTIFY_MIN_CONFIDENCE: int = 75
    # How often to send a recording again while Google is overloaded, and the wait before that, which doubles each time.
    IDENTIFY_BUSY_RETRIES: int = 2
    IDENTIFY_BUSY_DELAY_SEC: float = 1.5

    # --- Prefetch / warm-cache (Feature 2: zero-latency next-track playback) ---
    PREFETCH_ENABLED: bool = True
    # Upper bound on concurrent prefetch jobs server-wide; guards the Pi's CPU/network.
    # Pi 5 (16 GB, lightly loaded) comfortably handles 3 concurrent warm-ups, so a live
    # play that is mid-resolve never causes the next-track prefetch to be declined.
    PREFETCH_MAX_CONCURRENT: int = 3

    @model_validator(mode="after")
    def _apply_profile(self) -> "Settings":
        """Resolve profile-dependent defaults (paths, local secret) and validate secrets."""
        self.APP_PROFILE = (self.APP_PROFILE or PROFILE_SERVER).strip().lower()
        if self.APP_PROFILE == PROFILE_STANDALONE:
            self._configure_standalone()
        else:
            self._configure_server()
        self._check_jwt_secret()
        return self

    def _configure_server(self) -> None:
        """Fill blank paths with the container defaults used by the Docker/Pi deployment."""
        if not self.DATABASE_URL:
            self.DATABASE_URL = f"sqlite:///{app_dirs.database_file(_SERVER_DB_DIR).as_posix()}"
        for key, default in _SERVER_PATH_DEFAULTS.items():
            if not getattr(self, key):
                setattr(self, key, default)
        if self.JWT_SECRET in ("", _EXAMPLE_JWT_SECRET):
            self.JWT_SECRET = self._load_or_create_local_secret(self._database_folder())

    def _database_folder(self) -> Path:
        """Return the folder of the SQLite database, which is kept when a container is replaced."""
        prefix = "sqlite:///"
        return Path(self.DATABASE_URL[len(prefix):]).parent if self.DATABASE_URL.startswith(prefix) else _SERVER_DB_DIR

    def _configure_standalone(self) -> None:
        """Compute OS user-data paths, create them, and provision a persistent local secret."""
        data_dir = Path(self.DATA_DIR) if self.DATA_DIR else app_dirs.data_dir()
        cache_root = data_dir / "Cache" if self.DATA_DIR else app_dirs.cache_root()
        self.DATA_DIR = str(data_dir)

        db_dir = data_dir / "db"
        library_dir = app_dirs.own_library(data_dir)
        logs_dir = data_dir / "logs"
        cache_dir = cache_root / "cache"
        temp_dir = cache_root / "temp"
        # Outside of the data folder, the library is only created if the user chooses it.
        own_folders = [library_dir] if library_dir.is_relative_to(data_dir) else []
        for directory in (db_dir, *own_folders, logs_dir, cache_dir, temp_dir):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                warnings.warn(f"Could not create standalone directory {directory}: {exc}", stacklevel=2)

        if not self.DATABASE_URL:
            self.DATABASE_URL = f"sqlite:///{app_dirs.database_file(db_dir).as_posix()}"
        if not self.MUSIC_PATH:
            self.MUSIC_PATH = preferences.load(data_dir).get(preferences.MUSIC_FOLDER) or str(library_dir)
        self._youtube_fixed = "YOUTUBE_ENABLED" in self.model_fields_set
        if not self._youtube_fixed:
            self.YOUTUBE_ENABLED = preferences.load(data_dir).get(preferences.YOUTUBE) is True
        if not self.youtube_is_available():
            self.YOUTUBE_ENABLED = False
        self._gemini_key_fixed = bool(self.GEMINI_API_KEY)
        if not self._gemini_key_fixed:
            self.GEMINI_API_KEY = self._stored_gemini_key(data_dir)
        if not self.hum_search_is_available():
            self.GEMINI_API_KEY = None
        if not self.CACHE_DIR:
            self.CACHE_DIR = str(cache_dir)
        if not self.TEMP_DIR:
            self.TEMP_DIR = str(temp_dir)
        if not self.JWT_SECRET:
            self.JWT_SECRET = self._load_or_create_local_secret(data_dir)

    @staticmethod
    def _stored_gemini_key(data_dir: Path) -> Optional[str]:
        """Read the key that the user entered in the desktop app."""
        try:
            return (data_dir / GEMINI_KEY_FILE).read_text(encoding="utf-8").strip() or None
        except (OSError, ValueError):
            return None

    @staticmethod
    def _load_or_create_local_secret(data_dir: Path) -> str:
        """Read a persisted JWT secret, or generate and store one on first run.

        Persisting the secret keeps access/refresh tokens valid across restarts.
        Falls back to an ephemeral secret if the folder is not writable.
        """
        key_file = data_dir / "secret.key"
        try:
            if key_file.exists():
                existing = key_file.read_text(encoding="utf-8").strip()
                if existing:
                    return existing
            secret = secrets.token_hex(32)
            key_file.write_text(secret, encoding="utf-8")
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass  # best-effort on platforms without POSIX perms
            return secret
        except OSError as exc:
            warnings.warn(f"JWT_SECRET cannot be stored, so logins end with each restart: {exc}", stacklevel=2)
            return secrets.token_hex(32)

    def _check_jwt_secret(self) -> None:
        """Warn on a weak JWT secret without crashing. A missing one was generated."""
        value = self.JWT_SECRET
        if len(value) < 32:
            warnings.warn(
                f"JWT_SECRET is only {len(value)} characters — use at least 32 random characters "
                "in production (e.g. `python -c \"import secrets; print(secrets.token_hex(32))\"`)",
                stacklevel=2,
            )

    @classmethod
    def strip_variables(cls, values: dict) -> dict:
        """Sanitize input values by stripping whitespace from all strings."""
        return {k: v.strip() if isinstance(v, str) else v for k, v in values.items()}

    def __init__(self, **values):
        """Instantiate settings from keyword arguments (typically env-backed), trimming strings."""
        super().__init__(**self.strip_variables(values))

    def is_standalone(self) -> bool:
        """True when running as the self-contained desktop app (``APP_PROFILE=standalone``)."""
        return self.APP_PROFILE == PROFILE_STANDALONE

    @staticmethod
    def youtube_is_available() -> bool:
        """False in the Microsoft Store version, which is built without the parts for YouTube."""
        return importlib.util.find_spec("yt_dlp") is not None

    @staticmethod
    def hum_search_is_available() -> bool:
        """False in the Microsoft Store version, which is built without Google's library for Gemini."""
        try:
            return importlib.util.find_spec("google.genai") is not None
        except (ImportError, ValueError):
            return False

    def youtube_is_fixed(self) -> bool:
        """True if the environment decides about YouTube, so that the desktop app cannot change it."""
        return self._youtube_fixed

    def gemini_key_is_fixed(self) -> bool:
        """True if the environment sets the Gemini key, so that the desktop app cannot change it."""
        return self._gemini_key_fixed

    def ffmpeg_executable(self) -> str:
        """Resolve the ffmpeg binary; honors ``FFMPEG_PATH`` (bundled build in standalone)."""
        return (self.FFMPEG_PATH or "").strip() or "ffmpeg"

    def pairing_enabled(self) -> bool:
        """True when LAN pairing via POST /auth/pair is active (standalone + a PIN is set)."""
        return self.is_standalone() and bool(self.LOCAL_PAIRING_PIN)

    def auth_mode(self) -> str:
        """Client-facing auth mode: 'oauth' (Google configured), 'local' (standalone), or 'password'."""
        if self.GOOGLE_CLIENT_ID:
            return "oauth"
        if self.is_standalone():
            return "local"
        return "password"

    def admin_email_set(self) -> set[str]:
        """Return unique admin emails from ``ADMIN_EMAILS`` (comma-separated, lowercased)."""
        return {e.strip().lower() for e in self.ADMIN_EMAILS.split(",") if e.strip()}

    def allowed_email_set(self) -> set[str]:
        """Return the emails that may open an account with a Google login (lowercased)."""
        return {e.strip().lower() for e in self.ALLOWED_EMAILS.split(",") if e.strip()} | self.admin_email_set()

    def admin_user_id_set(self) -> set[str]:
        """Return the account ids from ``ADMIN_USER_IDS`` (comma-separated)."""
        return {i.strip() for i in self.ADMIN_USER_IDS.split(",") if i.strip()}

    def stream_signing_secret(self) -> str:
        """Secret used to sign short-lived stream URLs; falls back to ``JWT_SECRET`` if unset."""
        return self.STREAM_URL_SIGNING_SECRET or self.JWT_SECRET


settings: Settings = Settings()
