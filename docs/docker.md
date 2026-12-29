# Project Specification: HumShelf Home Server (v3.0 - Final)

## 1. Project Overview
Build a self-hosted music streaming ecosystem for Raspberry Pi 5 (Ubuntu). The system must consolidate local MP3 files with external streaming (YouTube) into a unified library with personal playlists and smart caching.

## 2. Infrastructure & Networking
- **Hardware:** Raspberry Pi 5 with internal SSD.
- **Domain / HTTPS:** Your public hostname (e.g. `music.example.com`) is configured at the edge (DNS, TLS, tunnel). This repo does **not** run `cloudflared` or Caddy; those typically live in a separate stack such as **pi-infra**.
- **`docker-compose.yml`:** Defines the **backend** and **db-init** only, and opens port 8000. It needs no `.env`.

### Reverse proxy

If your proxy or tunnel runs in Docker, let it reach HumShelf over its own network. Add this to `.env`, with the name from
`docker network ls`, and run `docker compose up -d`:

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.proxy.yml
PROXY_NETWORK=proxy
```

The proxy then forwards to `http://backend:8000`. Port 8000 is no longer open on the server, and HumShelf believes the client
addresses that containers report (`TRUSTED_PROXIES`). Create the first account before you make the server public, because
whoever comes first can create it.

### More about the network

- **App configuration:** Use **`PUBLIC_API_BASE_URL`** in `.env` when clients reach the API on a public `https://…` host while the app sees an internal `Host` header. The backend does **not** read tunnel tokens (`CLOUDFLARE_TUNNEL_TOKEN` is not an application setting).

### Optional `.env` (proxy + YouTube)

- **`PUBLIC_API_BASE_URL`**: Public `https://…` origin of the API for signed stream URLs when the app is reached via an internal URL behind a reverse proxy.
- **`YTDLP_COOKIES_FILE`**, **`YTDLP_YOUTUBE_PLAYER_CLIENT`**, **`YTDLP_EXTRA_ARGS`**: Tune server-side YouTube extraction (see `backend/app/config.py` and `app/services/streamer.py`).

## 3. Storage & Disk Management
- **Root Directory:** `/srv/humshelf` (On system SSD, accessible via local network).
- **Directory Structure:**
    - `/srv/humshelf/library`: Source for local MP3 files.
    - `/srv/humshelf/cache`: Tracks played three times or more. The oldest are removed above `CACHE_MAX_SIZE_GB` (5 GB).
    - `/srv/humshelf/db`: Storage for SQLite database.
- **Requirement:** Ensure Docker volumes are mapped correctly to these persistent paths.
- **Permissions:** The backend runs as user and group 1000. Set `PUID` and `PGID` in `.env` if the folder belongs to another
  user. At every start, `db-init` gives this user the `db` and `cache` folders, and an empty `library`
  folder. Music that is already there keeps its owner.

## 4. Authentication (Google OAuth2)
- **Status:** Closed. The first account can always register; family members are listed in `ALLOWED_EMAILS`.
- **Client ID:** .env file, variable GOOGLE_CLIENT_ID
- **Client Secret:** .env file, variable GOOGLE_CLIENT_SECRET
- **Redirect URI:** Match `.env` `GOOGLE_REDIRECT_URI`, e.g. `https://api.music.example.com/api/v1/auth/callback` (see [local-setup.md](local-setup.md), Google OAuth section).
- **Security:** Use JWT for session management.

## 5. Backend Requirements (FastAPI)
- **Consolidated Search:** Query local SQLite metadata and YouTube Music API simultaneously.
- **Streaming Proxy:** Stream YouTube audio via `yt-dlp` while caching the file to `/srv/humshelf/cache` on the fly.
- **Metadata:** Read tags with `mutagen`. Files that are already in the library are never changed.

## 6. Mobile & Cross-Platform Goals
- **Framework:** Flutter (Recommended for Android + future iOS/Web support).
- **Features:** Background playback, media notification controls, and offline metadata sync.

## 7. Docker Compose — status, logs, and troubleshooting

Run these from the project root where `docker-compose.yml` lives (for example `/opt/humshelf`). Compose V2 uses `docker compose` (space); older installs may use `docker-compose` (hyphen).

### Status and processes

- **Service summary (intended state, ports, health):**  
  `docker compose ps`

- **All running containers (any project):**  
  `docker ps`  
  `docker ps -a` (includes stopped)

- **Live resource use (CPU, memory, I/O):**  
  `docker stats`  
  `docker stats --no-stream` (one snapshot)

### Logs

- **Tail all services:**  
  `docker compose logs --tail=100`

- **Follow logs (Ctrl+C to stop):**  
  `docker compose logs -f --tail=50`

- **Backend only:**  
  `docker compose logs --tail=80 backend`

- **Timestamped lines:**  
  `docker compose logs -f -t backend`

### Lifecycle

- **Start in background:**  
  `docker compose up -d`

- **Recreate containers after `.env` or image changes:**  
  `docker compose up -d --force-recreate`

- **Rebuild backend image and start:**  
  `docker compose build --pull backend`  
  `docker compose up -d backend`

- **After changing web UI files** (`backend/app/static/*.js`, `index.html`, `style.css`, etc.):  
  Those assets are **baked into the backend image** at build time (see `backend/Dockerfile`). **Restarting the Pi or container alone is not enough** if the image still contains old files.

  1. Bump the `?v=…` query strings in `backend/app/static/index.html` whenever you change static assets so browsers do not keep an old cached `main.js` / `ui.js`.
  2. Rebuild and recreate the backend container:
     ```bash
     docker compose build --pull backend
     docker compose up -d --force-recreate backend
     ```
  3. **Verify** the running image serves the new bundle (example: search for a string you added, or the current app version in `main.js`):
     ```bash
     docker compose exec backend grep -n PAGINATED_VIEWS /app/app/static/main.js
     ```
     (Adjust `/app/app/static` if your image layout differs; use `docker compose exec backend sh` and `find` if unsure.)

- **Stop:**  
  `docker compose stop`

- **Stop and remove containers (not volumes):**  
  `docker compose down`

### Networking and names

- **List Compose networks (find `*_humshelf-network`):**  
  `docker network ls | grep humshelf`

- **Inspect a network (substitute real name from `ls`):**  
  `docker network inspect humshelf_humshelf-network`

### One-off commands inside a container

- **Shell in backend (image must include a shell):**  
  `docker compose exec backend sh`  
  or `docker compose exec backend bash` if available.

- **Tunnel / edge:** If `cloudflared` runs in **pi-infra**, use that project’s docs to inspect or debug it; this compose stack has no `tunnel` service.

### Disk and cleanup

- **Docker disk usage:**  
  `docker system df`

- **Prune unused images (frees space; use with care):**  
  `docker image prune -f`

### Quick local health checks (on the host)

- **Backend directly (uvicorn):**  
  `docker compose exec backend curl -sS -i http://127.0.0.1:8000/health`  
  (Public HTTP routing is configured in the **pi-infra** reverse proxy, not in this compose file.)

### YouTube streaming (`yt-dlp` / EJS)

If logs show **Signature solving failed**, **n challenge solving failed**, **Only images are available**, or **Requested format is not available**, YouTube is serving challenges that require **EJS** (embedded JS solvers) plus a **JavaScript runtime**.

- The **backend Docker image** installs **Deno** and uses **`yt-dlp[default]`** (includes `yt-dlp-ejs`). Rebuild after pulling changes:  
  `docker compose build --pull backend && docker compose up -d backend`
- **Verify inside the container:**  
  `docker compose exec backend sh -c "deno --version && yt-dlp --version"`  
- **Cookies** (often needed from datacenter IPs): export `cookies.txt` from a logged-in browser and put it in the `db` folder, as described in [cookies-configuration.md](cookies-configuration.md). See [yt-dlp EJS](https://github.com/yt-dlp/yt-dlp/wiki/EJS) and [PO Token Guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) if mweb formats still 403.

#### Resolved: YouTube playback failures (December 2026)

**Status:** resolved on 2026-12-13 in v2.9.31 and v2.9.32. No 403 lines seen on the Pi after deploying v2.9.32.

| Symptom in logs | Cause | Fix |
|-----------------|-------|-----|
| `yt_resolver: extract_info failed` | yt-dlp 2026.8.19 could not solve the challenge in YouTube's current player. | v2.9.31 (`c18af05`): yt-dlp 2026.12.12 or newer, and `YTDLP_YOUTUBE_PLAYER_CLIENT=default`. |
| `feeder errors … upstream 403`, then `falling back to legacy subprocess` | YouTube issued audio URLs a few seconds before they went live. | v2.9.32 (`c553c43`): retry the same URL until its `available_at` time (`STREAM_AVAILABILITY_*` settings). |

If it comes back:

- **`extract_info failed`:** the cause is now on the same log line. First check for a newer yt-dlp, raise its minimum version in `backend/requirements.txt` (otherwise Docker can reuse the cached install), and rebuild.
- **`early url wait … status=206`:** normal; the retry worked.
- **`early url wait … status=403`:** YouTube still refused the URL after the wait. Check yt-dlp and the cookies.

### Version

- **Compose plugin:**  
  `docker compose version`

- **Docker Engine:**  
  `docker version`

---

## Admin access and maintenance

### Setting up the admin role

Whoever creates the first account owns the server and is an admin. On a server from before version 2.15.1, this applies if it
has only one account. Admins can read the music folder again with **Rescan music** in the sidebar. The settings below make
more people admins.

Add the email of their Google account to `.env` on the server:

```
ADMIN_EMAILS=your@email.com
```

This works only for accounts opened with a Google login, because the email of a password account is not verified. If
your server has no Google login, look up the `id` of the account with `GET /api/v1/auth/me`, and list it instead:

```
ADMIN_USER_IDS=the-account-id
```

Restart the container — `ensure_admin_roles()` runs on startup and upgrades your DB row automatically:

```bash
docker compose up -d --force-recreate backend
```

Then log out and back in to get a fresh JWT that carries the `admin` role (see below).

### Getting your JWT token

Open the app in a browser, open **DevTools → Application → Local Storage**, find the entry for the app's origin, and copy the value of `token`.

### Logging out

Use **Log out** at the bottom of the sidebar.

### Backups

The database holds accounts, playlists, likes and the play history. Servers installed before version 2.10.0 keep their old
database name, `myspotify.db`; use that name in the commands below. Do not copy `humshelf.db` while the server runs: recent
changes are in a second file (`-wal`). This creates a complete copy instead:

```bash
docker compose exec -T backend python -c "import sqlite3; s = sqlite3.connect('/app/db/humshelf.db'); d = sqlite3.connect('/app/db/backup.db'); s.backup(d); d.close()"
```

The copy is `<MUSIC_PATH>/db/backup.db`. To run it every night at 3:30 and keep 14 copies on another disk, add this to
`crontab -e`, with your own paths:

```cron
30 3 * * * cd /opt/humshelf && docker compose exec -T backend python -c "import sqlite3; s = sqlite3.connect('/app/db/humshelf.db'); d = sqlite3.connect('/app/db/backup.db'); s.backup(d); d.close()" && cp /srv/humshelf/db/backup.db "/mnt/backup/humshelf-$(date +\%F).db" && ls -1t /mnt/backup/humshelf-*.db | tail -n +15 | xargs -r rm
```

Back up `.env`, the `library` folder, and `secret.key` in the `db` folder too. Without `secret.key`, everybody has to log in again. The cache can be downloaded again.

**Restore:** stop the backend, replace `humshelf.db` with the copy, delete `humshelf.db-wal` and `humshelf.db-shm`, and
start again. Before an update that changes the database, the server also saves a copy named
`humshelf.db.<old revision>.bak`; delete old ones when you no longer need them.

### Cleaning broken / partial cached tracks

Partial downloads (from interrupted streams or crashes) are cleaned up automatically. To also fix DB rows that still say "cached" when the file is missing or was deleted:

```bash
curl -X POST https://api.music.example.com/api/v1/system/repair-stale-tracks \
  -H "Authorization: Bearer <your_jwt_token>"
```

Requires admin role (see above). Returns a summary:

```json
{
  "message": "Repair complete",
  "deleted_stale_cache_index_rows": 0,
  "cleared_missing_file_refs": 5,
  "cleared_orphan_cache_flags": 2
}
```