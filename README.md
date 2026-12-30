# HumShelf

**Your own music, streaming-style, on your own computer.** HumShelf plays your music collection in the browser, in a
desktop window and on your phone. Hum a tune to find a song.

![The HumShelf web player with a small demo library of made-up songs](docs/images/player.png)

- Runs on your computer or home server. There is no HumShelf account and no hosted service.
- Never changes your existing music files.
- Free software under the [GPL-3.0](LICENSE).

> **Status:** HumShelf is in active development. There is a ready-made installer for Windows and an image for Docker. On macOS and
> Linux, you run it from the source code.

## Features

- **Your library:** MP3, FLAC, M4A, OGG and Opus files, with their covers. New files appear by themselves.
- **One search** for your own files and, if you turn it on, YouTube Music.
- **Hum to search:** record ten seconds of humming, and HumShelf suggests the song. *Needs a Google Gemini API key.*
- **AI radio:** when the queue ends, HumShelf continues with matching songs. *Needs a Groq API key.*
- **Save tracks** from YouTube to your library, with tags and cover.
- **Mobile app** for Android and iOS (built from source), with offline playback.
- **Playlists, liked songs and several users** on a server.

![Searching for an artist and playing a song](backend/app/static/help/find-and-play.webp)

**Help** in the sidebar shows how everything works, with short clips. See the [changelog](CHANGELOG.md) for everything that
is new.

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

To build the installer, install Python 3.15 and [Inno Setup](https://jrsoftware.org/isinfo.php), and run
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

HumShelf asks for it at the first start. You can change it later under **Music sources** at the bottom of the sidebar,
where you can also turn on YouTube. Tracks that you save from YouTube go to the same folder.

**Listen on your phone**

Tick the box under **Settings > Phone** in the sidebar. HumShelf then shows an address and a PIN. Open the address in the
phone's browser in the same Wi-Fi, or use the [mobile app](mobile/README.md). This is off by default, and the connection is
not encrypted, so use it only in a network that you trust.

**Hum to search**

It needs your own [Google Gemini API key](https://aistudio.google.com/apikey). Paste it under **Settings > Hum to search**.
Your recordings are sent to Google.

### On a home server with Docker

For several users, or a computer that is always on, such as a Raspberry Pi 5.

1. Install [Docker](https://docs.docker.com/engine/install/), then download and start HumShelf:

   ```bash
   git clone https://github.com/HumShelf/humshelf.git
   cd humshelf
   docker compose up -d
   ```

2. Open `http://<address of the server>:8000` and create your account. After that, registration is closed.
3. Copy your music to `data/library`, or use a folder that you already have: create a file named `.env` with this line, and
   run `docker compose up -d` again.

   ```bash
   LIBRARY_PATH=/path/to/your/music
   ```

All other settings are optional and described in [.env.example](.env.example). If your user id (`id -u`) is not 1000, set
`PUID` and `PGID`, so that HumShelf can save songs in your folder.

Songs that you add later appear by themselves. If they do not, for example on a network drive, click **Rescan music** in the
sidebar.

To update, download the new version and start it:

```bash
git pull
docker compose pull
docker compose up -d
```

Do not open port 8000 to the internet. Use a [reverse proxy or tunnel with HTTPS](docs/docker.md#reverse-proxy) instead. More about
[Docker and backups](docs/docker.md), [Google login](docs/local-setup.md) and [YouTube cookies](docs/cookies-configuration.md).

## How it is built

| Folder | Content |
|---|---|
| `backend/` | Python server: FastAPI, SQLModel, SQLite |
| `backend/app/static/` | Web player: plain JavaScript, no build step |
| `mobile/` | Mobile app: Flutter |

To contribute, start with [AGENTS.md](AGENTS.md), which describes the code style and the tests. The
[technical specification](docs/system-specification.md) describes the API.

## Privacy

HumShelf keeps your music and your data on your computer, and sends us nothing. The [privacy policy](PRIVACY.md) lists what it stores
and which optional features contact other companies.

## YouTube and your responsibility

HumShelf can play and save tracks from YouTube. This is **off by default**, and HumShelf does not contact YouTube until you
turn it on: in the desktop app under **Music sources** in the sidebar, on a server with `YOUTUBE_ENABLED=true` in `.env`.

It is intended for personal use. You are responsible for following
[YouTube's Terms of Service](https://www.youtube.com/t/terms) and the laws of your country.

HumShelf comes without any warranty, as described in the [license](LICENSE). It is not connected to YouTube or Google.
