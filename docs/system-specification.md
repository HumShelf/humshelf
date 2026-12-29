# HumShelf: Technical Specification & Feature Documentation

This document is a consolidated technical reference for the HumShelf ecosystem, intended for developers implementing or integrating clients (web, Flutter, future native apps). It should match the current backend in this repository; deployment and Compose operations are described in [docker.md](docker.md).

---

## 1. System architecture overview

HumShelf is a self-hosted music stack with a centralized backend and multiple clients.

| Layer | Stack |
| :---- | :---- |
| **Backend** | FastAPI (Python 3.14 in production Docker image), SQLModel, SQLite |
| **Web UI** | Vanilla JavaScript (ES modules via plain scripts), CSS, [Lucide](https://lucide.dev) icons; served from the backend at `/` and `/static/` (see `backend/app/static/`) |
| **Mobile** | Flutter (Dart), BLoC-style state management (`mobile/`) |
| **Media** | `yt-dlp` for YouTube audio (in-process resolver + subprocess fallback); `ffmpeg` for stream-copy and transcoding; `mutagen` for tags |

**API base path:** All JSON endpoints are under **`/api/v1`**. The reference web client uses `window.location.origin + '/api/v1'`.

**Health (unversioned):** `GET /health` returns `{"status": "healthy", "checks": {...}}`, or 503 with `"degraded"`.

---

## 2. Core features

### 2.1 Unified search & discovery

- **Logic:** Combines local SQLite results with YouTube Music search; merges duplicates when a YouTube `remote_id` matches an indexed track.
- **Matching:** Every word of the query must occur in the title, artist or album. Case, accents and the order of words do not matter (`utils/search_text.py`).
- **Pagination:** `offset` and `limit` (default page size in the web UI is 20).
- **Source indicators (web):** Local tracks show a "hard drive" style icon; YouTube-sourced rows show a "cloud" style icon.
- **Downloaded badge (web):** Only YouTube-origin tracks that are stored on server disk (`is_cached`) are labeled "Downloaded".

**Search route:** `GET /api/v1/tracks/search?q=...&offset=&limit=`.

### 2.2 Streaming & caching

- **Proxy streaming:** YouTube audio is proxied through the backend (avoids browser CORS and hides client complexity).
- **Signed stream URLs:** Playback does **not** use a long-lived `Authorization` header on the `<audio>` element. Clients must:
  1. `POST /api/v1/tracks/stream/grant` (JWT required) with body `{"track_id": "<id>"}`.
  2. Use the returned `stream_url` (short-lived `exp` / `sig` / `uid` query parameters) as the audio source.
- **Fast playback pipeline:** `yt_resolver` resolves direct `googlevideo` URLs in-process (no subprocess); audio is stream-copied through `ffmpeg` with low-latency flags (`-fflags nobuffer -flags low_delay`, reduced probe windows). Falls back to subprocess transcode when needed.
- **Atomic caching:** Downloads use temporary files and promote to final paths when complete.
- **Play-count promotion:** On **`POST /api/v1/tracks/{track_id}/play`**, after the **third** completed play for a YouTube-backed track (`remote_id` set), the backend promotes it into persistent cache and sets `is_cached = True`.
- **Next-track prefetch:** `POST /api/v1/tracks/{track_id}/prefetch` (JWT) warms the server-side temp cache for a track the client predicts will play next. The web client schedules this ~3 s after a track starts; max 2 concurrent prefetch tasks.
- **Seeking:** Cached/local files support HTTP Range requests; live/proxy paths use chunked streaming.

### 2.3 Playback logic (web dashboard)

- **Queue:** "Add to Queue" and "Play Next" mutate an in-memory queue; the player advances the queue, then continues within `currentTracksContext` (the visible grid/list).
- **Play All / Play Random:** Available for playlist and liked-song contexts in the web UI header.
- **AI Shuffle (Radio Mode):** When the queue and context are exhausted, the web client automatically calls `POST /api/v1/tracks/ai-shuffle` (logged-in users only). The endpoint sends recent listening history to the Groq LLM (GPT-OSS 20B), which returns 10 track suggestions resolved via YouTube Music search. The button `#btn-ai-shuffle` also lets users trigger this on demand.
- **Repeat:** `#btn-repeat` cycles off → all → one (stored in `localStorage`). "All" loops the current list, so AI Shuffle does not start at its end; "one" replays the track when it ends, while Next still advances.
- **Share links:** `/?track=<id>` opens and plays a track. Guests are asked to log in first; the link survives the login redirect.
- **Related tracks:** `GET /api/v1/tracks/{track_id}/related` returns YouTube Music–backed suggestions (available for future client integrations; currently not wired into the main web autoplay loop).

### 2.6 Hum-to-Search (melody identification)

- **Trigger:** Mic icon button in the search bar (web and Flutter mobile).
- **Recording:** Client records 10 seconds of audio (web: `MediaRecorder` → `audio/webm;codecs=opus`; Flutter: `record` package → AAC-LC `.m4a`).
- **Upload:** Multipart `POST /api/v1/ai/identify` with the audio file.
- **Backend:** Audio bytes are sent inline to **Google Gemini** (multimodal model `gemini-3.5-flash-lite` by default). Gemini returns `{artist, title, confidence}` or `{error: not_found}`.
- **Confidence gate:** Results below `IDENTIFY_MIN_CONFIDENCE` (default 75) are treated as not-found.
- **YouTube resolution:** On a confident result, the backend searches YouTube Music for the identified track and returns `{artist, title, confidence, remote_id, thumbnail}`.
- **Client UX:** On success the search field is auto-filled with `"Artist - Title"` and a search is triggered. On failure a snackbar/toast shows the reason.
- **Rate limit:** 3 requests/minute per authenticated user.
- **Auth:** Requires a valid JWT — anonymous access is blocked to protect Gemini API quota.

### 2.4 Organization

- **Liked songs:** Per-user likes via `UserActivity.is_liked` and `GET /api/v1/tracks/liked`.
- **Playlists:** Owner-scoped; tracks ordered by `position` in `PlaylistTrack`.
- **Recently added:** `GET /api/v1/tracks/recent` — tracks ordered by `added_at`.
- **Popular:** `GET /api/v1/tracks/popular` — globally ranked by aggregated play count.

### 2.5 Permanent library import

- **Trigger:** `POST /api/v1/tracks/{track_id}/save-to-library` (JWT). Schedules a background import that downloads the track via yt-dlp, embeds ID3 metadata (title, artist, album, album art), and moves the file to `{MUSIC_PATH}/{Artist}/{Album}/{Track_Title}.mp3`.
- **Case-insensitive dirs:** Artist/album directory resolution is case-insensitive to prevent duplicate folders (e.g. `Smokie` vs `SMOKIE`) on Linux.
- **Sidecar:** Writes `album_meta.json` alongside each album directory for bookkeeping.
- **DB update:** Sets `source_type = 'local'` and `local_path` on the track row; the library watcher auto-indexes the new file.
- **Mobile:** The mobile app stores a copy to internal app storage (`getApplicationDocumentsDirectory()/tracks/{id}.mp3`) for offline playback. Subsequent plays use the local file without a network request.

---

## 3. Backend API specification

### Authentication

- **Mechanisms:** Username/password (`POST /api/v1/auth/register`, `POST /api/v1/auth/token`), Google OAuth (`/auth/login` redirect flow and `/auth/google` direct token verification for mobile/web GSI), and **refresh tokens** (`POST /api/v1/auth/refresh`).
- **JWT:** Send `Authorization: Bearer <access_token>` on API calls (except stream **GET**, which uses the signed URL from **stream/grant**).
- **Token rotation:** Refresh tokens are hashed at rest (`RefreshToken` table); each rotation issues a new pair and invalidates the old.
- **Registration:** Closed by default. Password accounts need `REGISTRATION_ENABLED`; Google accounts need it or an entry in `ALLOWED_EMAILS` or `ADMIN_EMAILS`. The first password account on an empty server is always accepted.
- **Lockout:** After `LOGIN_MAX_FAILURES` wrong passwords or PINs, logins to that account (or pairing) return 429 with `Retry-After`, whatever the client address.
- **Client addresses:** Rate limits use the address of the connection. Proxy headers count only if the connection comes from `TRUSTED_PROXIES`.
- **Google accounts** are recognized by their Google id (`google_sub`), so they survive a change of email address.
- **Admin role:** Google accounts whose email is listed in `ADMIN_EMAILS`, and any account whose id is listed in `ADMIN_USER_IDS`, get `role = 'admin'`. So does the owner of the server (`is_owner`), who created its first account. The role is re-checked at login and at startup. The email of a password account is not verified, so it never gives admin rights by itself.
- **Google login and existing password accounts:** If a password account already uses the email, the Google user takes it over. The password is removed and earlier access and refresh tokens stop working.

### Authentication endpoints

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/auth/register` | POST | — | Register (username, email, password). 5/min. |
| `/api/v1/auth/token` | POST | — | OAuth2 login; returns access + refresh tokens. 15/min. |
| `/api/v1/auth/local` | POST | — | **Standalone only:** auto-login the local single-user account; returns access + refresh tokens. Loopback-only; 404 in the server profile. See [features-v7.md](features-v7.md). |
| `/api/v1/auth/pair` | POST | — | **Standalone "Home Remote":** exchange the desktop's pairing PIN (`{"pin": "..."}`) for tokens to the local user. Enabled only when a PIN is set; 404 otherwise. 10/min. See [features-v7.md](features-v7.md) §6. |
| `/api/v1/auth/refresh` | POST | — | Rotate refresh token. 30/min. |
| `/api/v1/auth/logout` | POST | — | Revoke refresh token (no-op safe). |
| `/api/v1/auth/me` | GET | JWT | Current user profile. |
| `/api/v1/auth/login` | GET | — | Returns Google OAuth2 authorization URL. |
| `/api/v1/auth/callback` | GET | — | Google OAuth2 callback. 30/min. |
| `/api/v1/auth/google` | POST | — | Direct Google ID-token verification (mobile GSI). 30/min. |
| `/api/v1/auth/google/login` | POST | — | Google GSI form-redirect mode. 30/min. |

### Configuration

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/config` | GET | — | Public client settings (Google client ID, API base URL, version, plus `profile`, `auth_mode`, `is_desktop` and `pairing_enabled` for the web UI's login flow, `hum_search_enabled`, `ai_radio_enabled`, `youtube_enabled` and `youtube_available`). |

### Tracks & playback

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/tracks/search` | GET | JWT | Unified search (`q`, `offset`, `limit`). 90/min. |
| `/api/v1/tracks/popular` | GET | JWT | Play-count–ranked tracks. |
| `/api/v1/tracks/recent` | GET | JWT | Recently added (`offset`, `limit`). |
| `/api/v1/tracks/liked` | GET | JWT | Current user's liked tracks, with `is_liked`. |
| `/api/v1/tracks/stream/grant` | POST | JWT | Returns signed `stream_url` for `track_id`. 120/min. |
| `/api/v1/tracks/stream/{track_id}` | GET | Signed | Audio bytes; requires valid `exp`, `sig`, `uid` from grant. 200/min. |
| `/api/v1/tracks/ai-shuffle` | POST | JWT | LLM-suggested tracks based on context `track_ids`, with `is_liked`. 10/min. |
| `/api/v1/tracks/{track_id}` | GET | JWT | Single track metadata by internal or YouTube ID. Includes `is_liked` and indexes an unknown YouTube video first. |
| `/api/v1/tracks/{track_id}/like` | POST | JWT | Set like state (`is_liked` query param). Returns `is_liked`, `track_id` and `remote_id`. |
| `/api/v1/tracks/{track_id}/play` | POST | JWT | Record play; increments count; may promote to cache on 3rd play. |
| `/api/v1/tracks/{track_id}/cover` | GET | — | Cover of a library track as a small JPEG. The `thumbnail` field of a track links to it. |
| `/api/v1/tracks/{track_id}/related` | GET | JWT | Related tracks from YouTube Music (radio/autoplay). 30/min. |
| `/api/v1/tracks/{track_id}/prefetch` | POST | JWT | Warm temp cache for next-track. 120/min. |
| `/api/v1/tracks/{track_id}/save-to-library` | POST | JWT | Save to the library. Returns `saved`, or `queued` if the track has to be downloaded first. 30/min. |

**Route ordering note:** `/tracks/ai-shuffle` and other static paths must be registered before `/{track_id}` in the router to prevent FastAPI from matching them as track IDs.

### Playlists

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/playlists` | GET | JWT | List current user's playlists. |
| `/api/v1/playlists` | POST | JWT | Create playlist (form: `name`). |
| `/api/v1/playlists/{playlist_id}` | DELETE | JWT | Delete playlist. |
| `/api/v1/playlists/{playlist_id}/tracks` | GET | JWT | List tracks (position-ordered, with `is_liked`; lazy thumbnail backfill). |
| `/api/v1/playlists/{playlist_id}/tracks` | POST | JWT | Add track (form: `track_id`). Returns `success`, or `exists` if it is already there. |
| `/api/v1/playlists/{playlist_id}/tracks/{track_id}` | DELETE | JWT | Remove track from playlist. |

### AI

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/ai/identify` | POST | JWT | Multipart audio upload → Gemini melody ID → YouTube resolution. Returns `{artist, title, confidence, remote_id, thumbnail}`. 3/min. |

**Request:** `multipart/form-data` with field `audio` containing the audio file. Supported MIME types: `audio/webm`, `audio/mp4`, `audio/mpeg`, `audio/wav`, `audio/ogg`, `audio/opus`, `audio/aac`, `audio/x-m4a`, `audio/x-wav`. Maximum size: 10 MB.

**Responses:**
- `200` — identified: `{"artist": "...", "title": "...", "confidence": 82, "remote_id": "...", "thumbnail": "..."}`
- `422` — not identified (low confidence or Gemini returned not_found)
- `413` — audio file too large
- `415` — unsupported audio format
- `503` — `GEMINI_API_KEY` not configured, Google still overloaded after the retries, or paused for a minute after three failures

### System (admin only)

| Endpoint | Method | Auth | Description |
| :------- | :----- | :--- | :---------- |
| `/api/v1/system/index` | GET, POST | Admin | See whether the music folder is being read and how many songs it has, or read it again in the background. |
| `/api/v1/system/repair-stale-tracks` | POST | Admin | Remove phantom cached entries; fix tracks indexed from temp/cache dirs. |
| `/api/v1/system/storage` | GET | Admin | Disk usage of the music folder. |
| `/api/v1/system/music-folder` | GET, PUT | Desktop | Read or choose the music folder. Standalone profile and loopback only. |
| `/api/v1/system/youtube` | GET, PUT | Desktop | Read or change whether YouTube is used. Standalone profile and loopback only. |
| `/api/v1/system/phone` | GET, PUT | Desktop | Read or change whether phones in the network can connect. Returns the address and the PIN while it is on. Standalone profile and loopback only. |
| `/api/v1/system/hum-key` | GET, PUT | Desktop | See whether there is a Gemini key, or check and store one (null removes it). The key is never returned. Standalone profile and loopback only. |
| `/api/v1/system/music-folder/browse` | POST | Desktop | Open the system's folder dialog; returns the chosen path or null. |

Full request/response shapes and auth requirements are defined in the FastAPI routers under `backend/app/routers/`.

---

## 4. Data models (SQLModel)

### `User`

- `id` (string UUID, PK), `username` (unique), `email` (unique)
- `hashed_password` (optional; null for OAuth-only accounts)
- `role`: `'user'` or `'admin'` (set automatically from `is_owner`, `ADMIN_EMAILS` and `ADMIN_USER_IDS`)
- `is_owner`: true for the account that was the first one on its server
- `google_sub`: Google's id of the account (unique; null for password accounts)
- `created_at`

### `Track`

- `id` (string UUID, PK), `title`, `artist`, `album`, `thumbnail`, `duration`
- `source_type`: `'local'` or `'youtube'`
- `remote_id`: YouTube video ID when applicable (unique when set)
- `local_path`: server filesystem path when file exists on disk; never sent to clients. A local track without it has lost its file and is not listed.
- `search_text`: title, artist and album in lower case without accents, filled automatically; never sent to clients
- `is_cached`: `True` when file is in persistent cache or library
- `added_at`: used for "Recent" ordering

### `UserActivity` (composite PK: `user_id` + `track_id`)

- `play_count` — incremented on each `/play` call
- `is_liked` — toggled via `/like`
- `last_played`

### `PlayHistory`

- `id` (int, auto-increment PK)
- `user_id` (nullable FK → `User.id`) — null for guest plays
- `track_id` (FK → `Track.id`)
- `played_at` (datetime UTC, indexed)

Used as the input context for AI shuffle: the endpoint looks up the last N entries for the authenticated user to build a listening-history prompt.

### `Playlist` / `PlaylistTrack`

- `Playlist`: `id`, `name`, `owner_id`, `is_offline`, `is_public`
- `PlaylistTrack`: `playlist_id`, `track_id`, `position`

### `RefreshToken`

- Opaque refresh tokens (hashed at rest), tied to `user_id`, with expiry.

---

## 5. Backend services

### `services/streamer.py` — Audio streaming pipeline

- **Primary path:** `yt_resolver` → `httpx` stream → `ffmpeg` stream-copy (opus/aac passthrough).
- **Fallback:** subprocess `yt-dlp | ffmpeg transcode` (toggled via `STREAM_FORCE_LEGACY_SUBPROCESS`).
- **Low-latency flags:** `-fflags nobuffer -flags low_delay`; probe window 500 KB / 500 µs.
- **One download per track:** a second request waits for the first, and every attempt writes its own temporary file.
- **Temp cache:** LRU-evicted files in `TEMP_DIR`; promoted to `CACHE_DIR` after 3 plays.

### `services/yt_resolver.py` — In-process YouTube URL resolver

- Calls yt-dlp Python API (no subprocess) to get direct `googlevideo` URLs.
- In-memory TTL cache (5 hours); returns `None` on failure → falls back to legacy subprocess.
- Phased timing logs for each resolution step.

### `services/ytmusic.py` — YouTube Music search & metadata

- `search_youtube(query, limit)` — hybrid results with 5-min in-memory TTL cache.
- `get_related_tracks(remote_key)` — radio-style suggestions from YouTube Music.

### `services/ai_shuffle.py` — Groq LLM radio mode

- Sends listening context to Groq API (`openai/gpt-oss-20b` by default; free tier 100 req/day).
- Parses JSON response `[{artist, title}, ...]`; resolves each via `search_youtube`.
- Returns 503 if `GROQ_API_KEY` is not configured.

### `services/ai_identify.py` — Gemini melody identification

- `identify_melody(audio_bytes, mime_type) -> dict` — async entry point; delegates the blocking SDK call to `asyncio.to_thread`.
- `_call_gemini_sync(audio_bytes, mime_type)` — constructs a `genai.Client`, sends audio inline via `types.Part.from_bytes`, and returns the raw text response.
- `_parse_response(text)` — strips markdown fences, extracts the first JSON object, raises `ValueError` on parse failure.
- `base_mime(content_type)` — strips codec parameters (`audio/webm;codecs=opus` → `audio/webm`).
- `ALLOWED_MIME_TYPES` — frozenset of accepted audio MIME types checked before upload.
- While Google answers 503 (overloaded), sends the recording again up to `IDENTIFY_BUSY_RETRIES` times, then raises `GeminiBusyError` (503 with a message for the user).
- Returns 503 if `GEMINI_API_KEY` is not configured; propagates other Gemini SDK exceptions to the router (logged as 502).

### `services/library_import.py` — Permanent library storage

- `save_to_library(user_id, remote_id)` copies the cached audio, without transcoding, into a container that holds tags (AAC → `.m4a`, Opus → `.opus`, MP3 stays), writes title, artist, album and cover, and stores it as `{MUSIC_PATH}/{Artist}/{Album}/{Title}`.
- Never changes files that are already in the library.
- Case-insensitive artist/album directory resolution; writes `album_meta.json` sidecar.
- Updates `local_path` in the DB; the track stays a YouTube track.

### `services/cache_manager.py` — Cache lifecycle

- `enforce_cache_limits()` — deletes the files that were not played for the longest time when `CACHE_DIR` or `TEMP_DIR` exceeds its limit.
- `promote_track_to_cache(remote_id)` — moves temp → persistent cache on 3rd play.

### `services/maintenance.py` — Housekeeping

- `run_daily()` — at startup and then once a day: deletes expired refresh tokens and old play history, and enforces the cache limits.

### `indexer.py`, `watcher.py` — Local library

- Index MP3, FLAC, M4A, OGG and Opus files, read-only, once a file is completely written.
- A moved file keeps its track. A deleted file leaves an entry without `local_path`, which is used again when the file returns.

### `services/track_service.py` — Metadata resolution

- `ensure_track_exists(session, track_id)` — resolves by UUID or YouTube video ID; auto-indexes from YouTube if not found.
- `apply_is_liked_flags(session, user, items)` — sets `is_liked` on track dicts for the given user.

### `services/track_repair.py` — DB maintenance

- `repair_stale_tracks()` — cleans phantom `is_cached = True` entries where files are missing; removes records indexed from temp dirs.

### `services/track_merge.py` — Duplicate entries

- `merge_duplicate_tracks()` — merges entries that share a file at startup, with their likes, playlists and play history.

---

## 6. Configuration reference

All settings live in `backend/app/config.py` and are populated from the `.env` file.

| Variable | Default | Description |
| :------- | :------ | :---------- |
| `APP_PROFILE` | `server` | Run profile: `server` (Docker/Pi) or `standalone` (self-contained desktop app — loopback bind, OS user-data dirs, local auth). See [features-v7.md](features-v7.md). |
| `DATA_DIR` | OS user-data dir | Standalone only: root for DB, library, logs, and the persisted local JWT secret. Blank → `platformdirs` default. |
| `YOUTUBE_ENABLED` | `false` | Search, play and save songs from YouTube. When off, YouTube is not contacted: search and lists only show songs on disk, others answer 403, and AI Shuffle picks from the library. The desktop app has a switch for it, unless this is set. |
| `FFMPEG_PATH` | — | Absolute path to ffmpeg; blank resolves from PATH/venv. Standalone bundle points this at its vendored static build. |
| `LOCAL_PAIRING_PIN` | — | Standalone "Home Remote" pairing PIN. Set by the switch for phones or the desktop launcher's remote mode; enables `POST /auth/pair` for LAN devices. Empty disables it. |
| `PHONE_ACCESS_PORT` | `8810` | Standalone: port for phones, open only while the user lets them connect. Another one is used if it is taken. |
| `DOMAIN` | — | Public hostname; used for OAuth redirect URIs and API base URL. Optional in standalone. |
| `JWT_SECRET` | generated | Signs access and refresh tokens. If not set, a random one is stored as `secret.key` next to the database. |
| `ALGORITHM` | `HS256` | JWT algorithm. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 60 | Access token lifetime. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | 30 | Refresh token lifetime. |
| `ADMIN_EMAILS` | `""` | Comma-separated emails that get the `admin` role after a Google login. |
| `ADMIN_USER_IDS` | `""` | Comma-separated account ids that get the `admin` role (servers without Google login). |
| `REGISTRATION_ENABLED` | `False` | Let anyone create an account. |
| `ALLOWED_EMAILS` | `""` | Comma-separated emails that may join with a Google login while registration is closed. |
| `LOGIN_MAX_FAILURES` | 10 | Wrong passwords or PINs until a lockout. |
| `LOGIN_LOCKOUT_SECONDS` | 900 | Length of the lockout. |
| `TRUSTED_PROXIES` | `""` | Comma-separated addresses or networks whose proxy headers are believed. `docker-compose.proxy.yml` sets the Docker networks. |
| `API_DOCS_ENABLED` | `False` | Serve `/docs`, `/redoc` and `/openapi.json`. |
| `CACHE_MAX_SIZE_GB` | 5 | Size limit of `CACHE_DIR`; 0 = no limit. |
| `TEMP_MAX_SIZE_GB` | 2 | Size limit of `TEMP_DIR`; 0 = no limit. |
| `PLAY_HISTORY_DAYS` | 90 | Days to keep the play history. |
| `STREAM_URL_SIGNING_SECRET` | (JWT_SECRET) | Separate secret for signed stream URLs. |
| `STREAM_URL_TTL_SECONDS` | 600 | Signed stream URL lifetime (10 min). |
| `MUSIC_PATH` | `/app/library` | Permanent library root (Docker volume). |
| `CACHE_DIR` | `/app/cache` | Persistent YouTube cache (Docker volume). |
| `TEMP_DIR` | `/tmp/humshelf_cache` | LRU-evicted temp stream files. |
| `STREAM_LOW_LATENCY` | `True` | Enable `nobuffer + low_delay` ffmpeg flags. |
| `STREAM_PASSTHROUGH` | `True` | Stream-copy instead of transcode. |
| `STREAM_ANALYZEDURATION_US` | 500000 | ffmpeg `-analyzeduration` (µs). |
| `STREAM_PROBESIZE_BYTES` | 500000 | ffmpeg `-probesize` (bytes). |
| `STREAM_AVAILABILITY_RETRY_SEC` | 0.5 | Retry interval while a new YouTube URL is not live yet (403). |
| `STREAM_AVAILABILITY_MAX_WAIT_SEC` | 30 | Upper bound on that wait; 0 disables it. |
| `STREAM_TRANSCODE_BITRATE_KBPS` | 128 | Bitrate when stream-copy is not possible. |
| `STREAM_FORCE_LEGACY_SUBPROCESS` | `False` | Emergency switch to subprocess pipeline. |
| `YTDLP_COOKIES_FILE` | — | Optional Netscape `cookies.txt` for blocked IPs. |
| `YTDLP_YOUTUBE_PLAYER_CLIENT` | `default` | yt-dlp player clients; `default` lets yt-dlp choose. |
| `YTDLP_RESOLVED_URL_TTL_SEC` | 18000 | In-memory resolver cache TTL (5 hours). |
| `PREFETCH_ENABLED` | `True` | Enable next-track cache warming. |
| `PREFETCH_MAX_CONCURRENT` | 3 | Max simultaneous prefetch tasks. |
| `GROQ_API_KEY` | — | Groq API key. If unset, the web client hides AI shuffle and stops at the end of a list. |
| `GROQ_MODEL` | `openai/gpt-oss-20b` | Groq model for AI shuffle. |
| `GEMINI_API_KEY` | — | Google Gemini API key; hum-to-search disabled if unset. In the desktop app the user enters it in Settings, unless this is set. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model for melody identification. |
| `IDENTIFY_MIN_CONFIDENCE` | `75` | Minimum Gemini confidence (0–100); lower scores return a not-found error. |
| `IDENTIFY_BUSY_RETRIES` | `2` | How often a recording is sent again while Google is overloaded. |
| `IDENTIFY_BUSY_DELAY_SEC` | `1.5` | Seconds before the first retry; doubles each time. |
| `GOOGLE_CLIENT_ID` | — | Google OAuth client ID. |
| `GOOGLE_CLIENT_SECRET` | — | Google OAuth client secret. |
| `DATABASE_URL` | `sqlite:////app/db/humshelf.db` | SQLModel database URL. |

See `.env.example` and [local-setup.md](local-setup.md) for OAuth-specific setup instructions.

---

## 7. Client implementation guidelines (mobile / third-party)

### Authentication flow

1. Exchange credentials (or Google ID token) for `access_token` + `refresh_token`.
2. Store tokens securely (e.g. `flutter_secure_storage` on mobile; `localStorage` on web as a minimum).
3. On 401, attempt refresh via `POST /auth/refresh`; on failure, redirect to login. A refresh token works only once, so requests that fail together must share one refresh.

### Streaming flow

1. Call `POST /tracks/stream/grant` with `{"track_id": "..."}` and `Authorization: Bearer <token>`.
2. Set the returned `stream_url` as the audio source — no custom headers needed.
3. Signed URLs expire in 10 minutes; request a new grant for re-plays or after expiry.
4. Allow ≥ 30 s timeout for cold YouTube proxy startup.

### AI Shuffle flow

1. Collect context track IDs (current track + queue, or recent `PlayHistory`).
2. `POST /tracks/ai-shuffle` with body `{"track_ids": ["...", ...]}` (JWT required).
3. Response is a JSON array of `Track` objects — play as a new playlist.
4. Guard against duplicate triggers: use a synchronous `_aiShufflePending` flag (mobile) or debounce (web) because the end-of-queue event may fire multiple times before state updates.

### Hum-to-Search flow

1. Show a recording overlay/modal (10-second countdown + wave animation).
2. Record audio:
   - **Web:** `navigator.mediaDevices.getUserMedia({audio: true})` → `MediaRecorder` (prefers `audio/webm;codecs=opus`).
   - **Flutter:** `AudioRecorder().start(RecordConfig(encoder: AudioEncoder.aacLc, sampleRate: 44100, numChannels: 1), path: path)` → `stop()` returns file path.
3. Build a `FormData` / `MultipartRequest` with field name `audio` and appropriate MIME type.
4. `POST /api/v1/ai/identify` (JWT required). Show a spinner while identifying.
5. On `200`: auto-fill the search bar with `"Artist - Title"` and trigger a search.
6. On error: show a snackbar/toast with the `message` field from the response body.

**Error shape from the backend:**
```json
{ "code": "http_422", "message": "Could not identify the melody", "detail": null }
```

### Offline / library import flow

1. `POST /tracks/{track_id}/save-to-library` triggers the server-side permanent import (background).
2. Immediately also download the signed stream URL to device storage (`getApplicationDocumentsDirectory()/tracks/{id}.mp3`).
3. On subsequent plays, prefer the local file over requesting a new stream grant.

### State management (Flutter)

`AudioPlayerBloc` state fields:

| Field | Type | Description |
| :---- | :--- | :---------- |
| `currentTrack` | `Track?` | Currently loaded track. |
| `queue` | `List<Track>` | Upcoming tracks. |
| `isPlaying` | `bool` | Playback active. |
| `position` | `Duration` | Current playback position. |
| `duration` | `Duration` | Track duration. |
| `playerState` | `PlayerState` | Underlying `just_audio` state. |
| `isAiShuffling` | `bool` | AI shuffle request in flight. |
| `isSavingToLibrary` | `bool` | Library import in flight. |
| `errorMessage` | `String?` | `'login_required'` or error text. |

Key events: `PlayTrackEvent`, `PlayPlaylistEvent`, `PauseTrack`, `ResumeTrack`, `SkipNextEvent`, `SkipPreviousEvent`, `SeekTrackEvent`, `UpdateTrackLikedStatus`, `TriggerAiShuffleEvent`, `SaveTrackToLibraryEvent`.

`PlayPlaylistEvent` handles per-track URL fetch failures gracefully: tracks that fail URL resolution are dropped from the playlist rather than aborting playback.

### Media controls

- Implement **Media Session** (web) or native equivalents (Android `MediaSession` / iOS `MPNowPlayingInfoCenter`) for lock-screen and OS integration.
- `just_audio` + `audio_service` provide this automatically on Flutter; ensure the `MyAudioHandler` is registered at app startup.

### Design language

- Dark "glass" aesthetic; Lucide icons for parity with the web dashboard.
- Touch targets ≥ 44 × 44 pt on mobile.

---

## 8. Deployment note (static UI)

The dashboard JavaScript and HTML ship **inside the backend image**, so each change needs a new image:

```bash
docker compose up -d --build
```

After changing `backend/app/static/*`, bump the `?v=` cache-buster on `<script>` / `<link>` tags in `index.html` so browsers fetch updated assets.

See [docker.md](docker.md) for full Compose and Pi/reverse-proxy instructions.

---

## 9. Related documents

- [CHANGELOG.md](../CHANGELOG.md) — Features, fixes and change requests by version.
- [docker.md](docker.md) — Compose, rebuild, troubleshooting on Pi / reverse-proxy setup.
- [local-setup.md](local-setup.md) — Local dev, OAuth redirect URLs, environment variables.
- [requirements.md](requirements.md) — Product requirements (may overlap this spec).
- [features-v3.md](features-v3.md) — Fast YouTube playback: resolver + stream-copy + prefetch.
- [features-v4.md](features-v4.md) — Hover-prefetch, phased timing logs, resolver hardening.
- [features-v5.md](features-v5.md) — Permanent library import + Groq LLM AI shuffle.
- [features-v6.md](features-v6.md) — Hum-to-Search: Gemini multimodal melody identification.
- [features-v7.md](features-v7.md) — Standalone Edition: self-contained desktop/mobile app (no domain or tunnel).
