# HumShelf

**Your own music, streaming-style, on your own computer.** HumShelf plays your music collection in the browser, in a
desktop window and on your phone. Hum a tune to find a song.

![The HumShelf web player with a small demo library of made-up songs](docs/images/player.png)

- Runs on your computer or home server. There is no HumShelf account and no hosted service.
- Never changes your existing music files.
- Free software under the [GPL-3.0](LICENSE).

> **Status:** HumShelf is in active development, and there is no ready-made download yet. For now you run it from the source
> code, as described below.

## Features

- **Your library:** MP3, FLAC, M4A, OGG and Opus files, with their covers. New files appear by themselves.
- **One search** for your own files and, if you turn it on, YouTube Music.
- **Hum to search:** record ten seconds of humming, and HumShelf suggests the song. *Needs a Google Gemini API key.*
- **AI radio:** when the queue ends, HumShelf continues with matching songs. *Needs a Groq API key.*
- **Save tracks** from YouTube to your library, with tags and cover.
- **Mobile app** for Android and iOS (built from source), with offline playback.
- **Playlists, liked songs and several users** on a server.

See the [changelog](CHANGELOG.md) for everything that is new.

## Install

### On your computer

The simplest way, for one person. You need no Docker, domain or login.

**Windows 10 and 11**

1. Download `HumShelf-Setup-x.y.z.exe` from the [latest release](https://github.com/HumShelf/humshelf/releases/latest).
2. Run it. It needs no admin rights, and everything HumShelf needs is included.

Windows may show **Windows protected your PC**, because the installer has no paid signature. Click **More info**, then
**Run anyway**. To check your download first, compare the output of `Get-FileHash` in PowerShell with `SHA256SUMS.txt` in
the release.

Uninstalling keeps your library and settings in `%LOCALAPPDATA%\HumShelf`.

<details>
<summary>Run or build it from the source code</summary>

To run it, install Python 3.11 or newer, `winget install Gyan.FFmpeg DenoLand.Deno`, and double-click `run-standalone.bat`.

To build the installer, install Python 3.13 and [Inno Setup](https://jrsoftware.org/isinfo.php), and run
`./build-installer.ps1`.

</details>

**macOS and Linux**

Install Python 3.11 or newer, FFmpeg, and [Deno](https://deno.com/) for YouTube. Then run this in the folder of this repository:

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
bash run-standalone.sh
```

**Choose your music folder**

HumShelf asks for it at the first start. You can change it later under **Music sources** in the sidebar. Tracks that you save
from YouTube go to the same folder.

**Listen on your phone**

Start `run-remote.bat` instead. It shows an address and a PIN for the [mobile app](mobile/README.md) in the same Wi-Fi.

### On a home server with Docker

For several users, or a computer that is always on, such as a Raspberry Pi 5.

1. Prepare the settings:

   ```bash
   git clone https://github.com/HumShelf/humshelf.git
   cd humshelf
   cp .env.example .env
   touch cookies.txt
   docker network create infra-net
   ```

2. Edit `.env`. Set `JWT_SECRET` to a random value (`openssl rand -hex 32`), and `MUSIC_PATH` to a folder that contains `library`,
   `cache` and `db`. Your music belongs in `library`. Empty the `DOMAIN`, `API_SUBDOMAIN`, `PUBLIC_API_BASE_URL` and `GOOGLE_...`
   lines if you have no domain, and the two `..._API_KEY` lines if you have no keys. If your user id is not 1000, set `PUID` and `PGID`.
3. To reach the server without a reverse proxy, create `docker-compose.override.yml`:

   ```yaml
   services:
     backend:
       ports:
         - "8000:8000"
       environment:
         TRUSTED_PROXIES: ""
   ```

4. Start it with `docker compose up -d --build`.
5. Create the first account. After that, registration is closed.

   ```bash
   docker compose exec backend curl -s http://localhost:8000/api/v1/auth/register \
     -H "Content-Type: application/json" -d '{"username": "me", "email": "me@example.com", "password": "..."}'
   ```

6. Open `http://<address of the server>:8000` and log in.

Do not open port 8000 to the internet. Use a reverse proxy or tunnel with HTTPS instead. More about
[Docker and backups](docs/docker.md), [Google login](docs/local-setup.md) and [YouTube cookies](docs/cookies-configuration.md).

## How it is built

| Folder | Content |
|---|---|
| `backend/` | Python server: FastAPI, SQLModel, SQLite |
| `backend/app/static/` | Web player: plain JavaScript, no build step |
| `mobile/` | Mobile app: Flutter |

To contribute, start with [AGENTS.md](AGENTS.md), which describes the code style and the tests. The
[technical specification](docs/system-specification.md) describes the API.

## YouTube and your responsibility

HumShelf can play and save tracks from YouTube. This is **off by default**, and HumShelf does not contact YouTube until you
turn it on: in the desktop app under **Music sources** in the sidebar, on a server with `YOUTUBE_ENABLED=true` in `.env`.

It is intended for personal use. You are responsible for following
[YouTube's Terms of Service](https://www.youtube.com/t/terms) and the laws of your country.

HumShelf comes without any warranty, as described in the [license](LICENSE). It is not connected to YouTube or Google.
