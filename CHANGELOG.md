# Changelog

Features and fixes in HumShelf, newest first. The app was called MySpotify up to version 2.9.39.
Versions are web UI versions (shown in the sidebar footer). Larger features start as a change request (CR) in `docs/features-vN.md`; entries
link to their CR where there is one. Short hashes refer to commits from before
this repository, which starts at version 2.10.0.

## Change requests

| CR | Topic | First shipped | Status |
|---|---|---|---|
| [v2](docs/features-v2.md) | Quick wins: queue, media session, hotkeys, caching | before 2.9.18 | Partly shipped. Open: keyboard shortcuts, media session actions, queue reordering |
| [v3](docs/features-v3.md) | Faster YouTube playback, more sources | 2.9.18 | Fast playback and next-track prefetch shipped. Other sources are backlog |
| [v4](docs/features-v4.md) | Hide the wait for uncached tracks | 2.9.19 | Resolver timing logs shipped. Hover and search prefetch are backlog |
| [v5](docs/features-v5.md) | Permanent library import, AI Shuffle | 2.9.20 | Shipped |
| [v6](docs/features-v6.md) | Hum-to-Search | 2.9.21 | Shipped |
| [v7](docs/features-v7.md) | Standalone Edition (desktop app, Home Remote) | 2.9.28 | Phases 1-7 shipped, with a Windows installer built by GitHub since 2.13.0. On-device mobile is a later CR |

## 2.18.6 - 2026-12-30

### Changed
- HumShelf now runs on Python 3.15, in the Windows app and in the Docker image.

## 2.18.5 - 2026-12-29

### Changed
- Deno, which HumShelf uses to play from YouTube, is updated to 2.9.10 in the Windows installer and in the Docker image.

## 2.18.4 - 2026-12-29

### Changed
- The app icon is sharper and has clean corners, in Windows, in the browser and on the phone.

## 2.18.3 - 2026-12-29

### Changed
- The label "Cached" is now called **Downloaded**. It appears only on YouTube songs that are already stored, and no longer on your
  own files.
- Clearer tooltips on the covers, and **Help > Find and play** explains the icons.
- The end of a list is empty instead of asking "End of the road?". **Load more** appears only if there are more songs.
- The search field no longer mentions podcasts.

### Fixed
- Windows: the window stays sharp when you move it to a monitor with another scaling.
- Microsoft Store version: a search without results no longer suggests humming.

## 2.18.2 - 2026-12-29

### Changed
- The AI radio button appears only if a Groq API key is set. Without one, the music stops at the end of a list instead of showing
  an error.

## 2.18.1 - 2026-12-29

### Added
- A [privacy policy](PRIVACY.md): what HumShelf stores, and which optional features contact other companies.

### Changed
- Desktop app: **Settings** says what Google may do with your hum to search recordings if your key is a free one.
- The Microsoft Store package comes without hum to search, because Google's terms do not fit an app for everybody. The installer and
  Docker versions keep it.

### Fixed
- Android app: a hum to search recording that you cancel is deleted from the phone. Before, it stayed in the temporary files.

## 2.18.0 - 2026-12-29

### Added
- A test package for the [Microsoft Store](docs/microsoft-store.md). This version plays only your own music, without YouTube.
- Desktop app: **Settings** says when Windows treats your network as public, where its firewall may block your phone, and how to
  change that.

### Changed
- Hum to search: if Google's service is overloaded, HumShelf sends the same recording again, up to two more times. If that does
  not help, it says that Google is busy instead of showing a general error.

## 2.17.0 - 2026-12-28

### Added
- Desktop app: **Settings** in the sidebar lets phones in your network connect. It shows the address to open in the phone's
  browser and a PIN. This is off by default and needs no restart.
- Desktop app: the Google Gemini key for hum to search is entered in **Settings**, with a link to create one. HumShelf checks it
  with Google before saving it.

### Changed
- Without a key for hum to search, the microphone button opens the field for it, or says that it is not set up.

### Security
- The song list and search need a login. Before, everybody who could open the address of a server saw them, though nobody could
  play a song without a login. In the desktop app, this concerned computers started with `run-remote.bat` or `HUMSHELF_REMOTE`.

## 2.16.0 - 2026-12-28

### Added
- **Help** in the sidebar explains HumShelf step by step, with short clips. They are part of the app and need no internet.

### Changed
- The links at the bottom of the sidebar are larger and easier to read.
- **Create Playlist** opens a HumShelf window instead of the browser's own one.

### Fixed
- Hum to search never found songs in your own library, because the dash in "Artist - Title" had to match too. Typing a search
  like that works now as well.
- The buttons that remove a song from the queue fit the dark design.

## 2.15.1 - 2026-12-28

### Added
- **Rescan music** in the sidebar finds new, moved and deleted files. New songs usually appear by themselves, but network
  drives and Docker on Windows or macOS do not report them.

### Changed
- Server: whoever creates the first account is an admin, without any setting. On existing servers, this applies if there is only
  one account. Before the update changes the database, the server saves a copy of it.
- Server: update with `docker compose pull` instead of building HumShelf yourself, see the [README](README.md).

## 2.15.0 - 2026-12-28

### Added
- Server: create the first account in the browser. An email address is not needed.
- Server: ready-made Docker images for PCs and the Raspberry Pi (`ghcr.io/humshelf/humshelf`) with each release from now on.
- Server: `LIBRARY_PATH` uses a music folder that you already have.

### Changed
- **Server: `docker compose up -d` works without any settings.** `.env`, `cookies.txt` and the network `infra-net` are no longer
  needed, and port 8000 is open by default.
  - **Servers behind a reverse proxy in Docker** have to add two lines to `.env` before they update, see
    [Reverse proxy](docs/docker.md#reverse-proxy).
  - `cookies.txt` now belongs in the `db` folder, see [YouTube cookies](docs/cookies-configuration.md).
  - The limit of 2 processor cores is now optional (`CPU_LIMIT=2`).
- The web page contacts Google only if Google login is configured. Before, it always loaded Google's login script.
- Server: starting HumShelf no longer changes the owner of files in the music folder.

### Security
- Server: without `JWT_SECRET`, or with the value from the old `.env.example`, a random secret is created. Before, anyone who
  knew that example could have logged in as any user of such a server.

## 2.14.0 - 2026-12-28

### Changed
- **YouTube is now off by default.** While it is off, HumShelf does not contact YouTube. Songs that are already on disk still
  play, others do not show up in search and lists, and AI Shuffle picks from your library.
  - Desktop app: turn it on under **Music sources** (before: **Music folder**) in the sidebar, or at the first start.
  - Server: to keep using YouTube, add `YOUTUBE_ENABLED=true` to `.env` **before you update**.

## 2.13.0 - 2026-12-28

### Added
- Windows installer that contains everything, so Python, FFmpeg and Deno no longer have to be installed. GitHub builds and
  tests it for each release.
- The installer contains the licenses of all programs and libraries in it.

### Changed
- Desktop app on Windows: the installed app has its own icon and no longer opens a black console window. Its messages are in
  `logs\start.log` in the data folder.
- Desktop app on Windows: starting HumShelf again shows the running window instead of opening the same library twice.

## 2.12.0 - 2026-12-28

### Added
- Covers for your own music, from the file itself or from a picture next to it, such as `cover.jpg` or `folder.jpg`. Songs
  that are already in the library get theirs at the next start. Your files are only read; small copies are kept in the cache.
- Songs saved from YouTube show the cover from their file, so it is no longer loaded from Google.
- Mobile: shows these covers too. The app must be updated for that.

## 2.11.0 - 2026-12-28

### Added
- Desktop: the first start asks where your music is. You can change the folder later under **Music folder** in the sidebar,
  without a restart. Songs from the folder you used before are hidden, and come back with their likes and playlists when you
  return to it. A `MUSIC_PATH` environment variable still takes precedence.
- Desktop: a music folder on a drive that is not connected is read as soon as it is available.

### Fixed
- Playing a song that was saved outside the current music folder changed the date of its file.
- The close button of dialogs is in the top right corner.

## 2.10.5 - 2026-12-28

### Changed
- Songs without a cover show a music note instead of a stock photo loaded from unsplash.com. It also works without
  internet, and the controls of your system or lock screen show it too.

## 2.10.4 - 2026-12-28

### Changed
- The font is part of HumShelf and no longer loaded from Google, so the web player looks the same without internet.

## 2.10.3 - 2026-12-28

### Changed
- The icons are part of HumShelf and no longer loaded from unpkg.com, so they also work without internet. This also
  removes the message about `lucide.min.js.map` in the browser's developer tools.

## 2.10.2 - 2026-12-28

### Fixed
- Docker: songs that were not cached failed with "Internal server error" if `.env` contained a `TEMP_DIR` from the host.
  `docker-compose.yml` now sets this folder itself.
- Songs could appear twice when two library entries used the same file. They are merged at the next start; likes,
  playlists and play counts are kept, and no music files are changed.

## 2.10.1 - 2026-12-28

### Changed
- The disclaimer no longer limits the whole app to non-commercial use, which contradicted the GPL-3.0 license. It now
  describes the YouTube feature only.
- New README with installation steps for Windows, macOS, Linux and Docker.

### Fixed
- Desktop: if the old MySpotify data was in use at the first start, HumShelf never tried again to move it.

## 2.10.0 - 2026-12-28

**MySpotify is now called HumShelf.**

**Before you update:**

- **Android:** the app has a new package name (`io.github.humshelf`), so it is installed next to the old one. Log in again,
  download your offline tracks again, and uninstall the old app.
- **Google login in the mobile app** must be switched on when you build it, and needs a new Android client in the Google
  Cloud Console; see [mobile/README.md](mobile/README.md). The web login does not change.
- **Desktop and phone** must both be updated, otherwise the phone does not find the PC by itself.
- **Your own scripts:** the environment variables `MYSPOTIFY_...` are now called `HUMSHELF_...`.

### Added
- Mobile: the login screen has a field for the address of your server.
- HumShelf is licensed under the [GPL-3.0](LICENSE).

### Changed
- New name in the web player, desktop app, installer and mobile app.
- Desktop: the data folder is now `%LOCALAPPDATA%\HumShelf`. The first start moves your music, playlists and settings there.
- Server: a new installation names its database `humshelf.db`. An existing `myspotify.db` stays in use.
- Mobile: the app no longer has a built-in server or Google account.

## 2.9.39 - 2026-12-28

### Changed
- Mobile: the app now uses Flutter's separate `material_ui` package, because the built-in version is deprecated. The
  screen behind dialogs and pop-up sheets is dimmed a little less than before. Building the app needs Flutter 3.47 or
  newer.

## 2.9.38 - 2026-12-27

### Added
- Mobile: an account button on the search screen shows who is logged in and on which server, and logs out. It replaces a
  settings button that did nothing. Logging out also stops the music, and works without a connection.

### Changed
- Mobile: the share buttons for playlists and liked songs are gone, because their links never worked. Tracks can still be
  shared.
- Mobile: the login screen no longer shows the navigation bar, and it scrolls on small screens.

### Fixed
- Mobile: the app asked for a login at every start. It now continues with the saved login, also without a connection, and
  asks again only when the server no longer accepts it.
- Mobile: without a connection, the library, playlists and liked songs kept loading forever. They now show the reason and
  "Try again".
- Mobile: a shared track link always led to the same built-in server. It now leads to the server the app is connected to.
- Mobile: while typing, results of an earlier search could replace the newer ones.

## 2.9.37 - 2026-12-27

This release closes the open findings of an internal architecture review. The ids in brackets
refer to it.

**Before you update:**

- **Registration is now closed.** Existing accounts keep working. To let somebody new in, list their Google email in
  `ALLOWED_EMAILS`, or set `REGISTRATION_ENABLED=true`. On an empty server, the first password account can always be registered.
- **The container no longer runs as root.** It uses user and group 1000. If your music folder belongs to somebody else,
  set `PUID` and `PGID` in `.env`. `cookies.txt` must be writable for that user.
- **The database is upgraded at the first start.** A copy is saved next to it first, with the ending `.bak`.
- **If you publish port 8000 without a proxy,** set `TRUSTED_PROXIES=` (empty) in `.env`.

### Added
- "Log out" in the web sidebar.
- The library also accepts FLAC, M4A, OGG and Opus files, not only MP3 (B7).
- Mobile: "Use the default server" on the login screen leads back from a paired PC (M5).
- Settings for registration, login lockout, cache sizes and play history; see `.env.example`.
- Backup instructions in [docs/docker.md](docs/docker.md) (O5), and automatic checks and update proposals on GitHub (O2).

### Changed
- "Save to library" is now the only way a YouTube track gets into the library. Playing a track three times keeps it in the
  permanent cache.
- Tracks whose file has disappeared are no longer listed. They return, with likes and playlists, when the file does (B7).
- Moving or renaming a file keeps its likes and playlists (B7).
- Lists no longer contain the server's file paths, and the API documentation is off unless `API_DOCS_ENABLED=true` (S8).
- Play history is deleted after 90 days on every kind of installation, and so are expired logins.
- Mobile: tracks downloaded earlier need downloading again, because incomplete files could not be recognized (M4).

### Security
- Rate limits can no longer be avoided with a made-up address header. After 10 wrong passwords or PINs, an account or the
  pairing is locked for 15 minutes (S4).
- Strangers can no longer create accounts (S6).
- Stream signatures no longer appear in the access log (S7).
- The Docker image runs without root rights, uses fixed versions of Deno and Alpine, and no longer contains local
  databases (S9).
- Desktop: websites can no longer reach the local server through DNS tricks (S10), and a downloaded yt-dlp update must match
  its published checksum (S11).
- Uploads for Hum-to-Search are cut off at the size limit instead of being read completely (S12).
- Mobile: unencrypted connections work only inside the home network (M6).

### Fixed
- Search did not find names with capital Cyrillic or accented letters. It now ignores case and accents, and the order of
  words does not matter (B1, B6).
- "Save to library" reported success but saved nothing. It now saves the track with title, artist, album and cover, or says
  why it could not (B2).
- The web player logged users out after an hour (B3), and showed "Error" instead of the reason (B4).
- Adding a track to a playlist twice failed, and new tracks could get the position of an existing one (B5).
- Fifteen open players could block the whole server (F1), as could slow calls to YouTube (F3).
- The temporary audio cache grew without limit. It now keeps the last 2 GB (F2, F6).
- Playing a track while it was being prefetched downloaded it twice, and could damage the file (F4).
- Popular tracks never moved to the permanent cache.
- The log file lost lines after it was rotated (F7).
- Database upgrades did not work on new installations and never ran on existing ones (O1). Deleting data no longer leaves
  orphaned entries (O4).
- Mobile: playlists stopped after about 10 minutes (M1), "Add to Queue" did not change what plays (M2), iOS stopped in the
  background (M3), downloads were not found after a restart (M4), and a wrong PIN left the app on the wrong server (M5).
- Mobile: the buttons in the notification and on the lock screen show and control the queue.
- Accented Latin names were stored with Cyrillic letters, for example "Bjцrk" instead of "Björk". Tracks already in
  the library are corrected at the next start, as long as their file still exists.
- If saving one track failed during a library scan, all following files in that scan were skipped too.

## 2.9.36 - 2026-12-27

### Changed
- `ADMIN_EMAILS` now applies to Google logins only. On a server without Google login, put the account id in the new
  `ADMIN_USER_IDS` setting. **An admin who logs in with a password loses the admin role on update until their id is
  listed there.**

### Security
- Registering with an admin's email address no longer gives admin rights. Rights gained that way are removed at the
  next start.
- A Google login no longer shares an account with someone who registered the same email with a password. The Google
  user keeps the account and its playlists; the old password and its sessions stop working. Google accounts
  with an unverified email are refused (S2).
- Track, artist and playlist names can no longer run scripts in the web player, and the browser now blocks all inline
  scripts there (S3).

### Fixed
- Card buttons did not work for tracks with a double quote in the title or artist.
- Google login failed with a 500 error if another user had the same name before the `@` in their email.
- The security policy blocked the frame and styles of the Google login button.

## 2.9.35 - 2026-12-27

### Changed
- Upgrade the backend, web and mobile libraries and the Android build tools to their latest versions.

## 2.9.34 - 2026-12-27

### Added
- Repeat button with three modes: off, all and one. The choice is remembered (`09a3013`).
- Share links (`/?track=<id>`) open and play the track, also after a login redirect (`09a3013`).

### Fixed
- The Like and Share buttons in the player bar did nothing (`09a3013`).
- Hearts showed the wrong state in playlists, Liked Songs and AI Shuffle, and could stay filled after
  unliking (`09a3013`).
- The username/password form did not log in and put the password in the URL (`09a3013`).
- The play/pause icon did not follow playback, and the loading spinner could get stuck (`09a3013`).

## 2.9.33 - 2026-12-14

### Changed
- Upgrade to Python 3.14 and the latest backend libraries. AI Shuffle now uses `openai/gpt-oss-20b` and
  Hum-to-Search uses `gemini-3.5-flash-lite` (`aa92386`).
- Upgrade the Flutter packages and Android build tools (`4d2e1db`).

### Fixed
- `/auth/refresh` failed with a 500 error (`aa92386`).
- New library files were skipped until a restart if indexing began before they were fully copied (`72dce62`).
- The GitHub icon and the Inter font were missing in the web UI (`3a44755`).

## 2.9.32 - 2026-12-13

### Fixed
- YouTube URLs that are not live yet are retried instead of falling back to a slow transcode (`c553c43`).
- Waiting for a running download could freeze the server for up to 60 seconds (`c553c43`).

## 2.9.31 - 2026-12-13

### Fixed
- Uncached YouTube tracks failed to play; fixed by upgrading yt-dlp (`c18af05`).
  See the [Docker runbook](docs/docker.md) for causes and recurrence checks of this and 2.9.32.

## 2.9.30 - 2026-11-03

### Added
- Zebra Logic puzzle game at `/zebra` (`0752122`).

## 2.9.29 - 2026-08-22

### Changed
- Tracks move to the persistent cache based on plays by all users together, configurable with
  `CACHE_PROMOTE_PLAY_THRESHOLD` (`c26034a`).
- Search lists cached tracks first (`a206fef`).
- 404 responses are logged with the client address (`3943b9d`).
- Upgrade all Python and Flutter dependencies (`0272b87`, `ab00b59`).

### Fixed
- Requests crashed because yt-dlp could not save refreshed cookies in Docker (`6f6294a`).

## 2.9.28 - 2026-06-28

### Added
- Standalone Edition ([CR v7](docs/features-v7.md)), completed on 2026-06-29:
  - standalone profile with automatic local login (`0674fcc`, `447a4a7`)
  - desktop launcher (`1c778b0`), self-contained Windows build (`9cac9b9`) and installer (`b038def`)
  - native app window (`233546d`)
  - Home Remote: use the desktop app from a phone on the same Wi-Fi (`f2afdaf`, `3c95d2b`)

## 2.9.27 - 2026-06-28

### Added
- The playing track is highlighted in the grid (`eb63ea5`).

## 2.9.26 - 2026-06-28

### Added
- Disclaimer dialog (`48226d3`).

## 2.9.25 - 2026-06-28

### Added
- GitHub link in the sidebar, and a personal-use notice in the README (`b6d81b5`).

## 2.9.24 - 2026-06-28

### Changed
- The next track is prefetched earlier (`8c77c55`).

### Fixed
- Uncached YouTube tracks stalled mid-song (`a11beca`).

## 2.9.23 - 2026-06-10

Most of this release comes from the architecture review (`65fb4fb`, `523e505`).

### Added
- Alembic database migrations, a real `/health` check, optional JSON logs, and 90-day pruning of play history.
- Loading spinner on the play button (`a2c1264`, `af43855`).
- Dragging on the seek bar and volume slider, including touch.

### Changed
- Faster search, with a bounded search cache.

### Security
- Stronger refresh token hashing, security headers, restricted CORS, and PyJWT instead of python-jose.

### Fixed
- Tracks marked as cached hung when their file was gone after a container restart (`a2c1264`).
- Icons were blocked by the new security policy (`6f46459`).

## 2.9.22 - 2026-05-28

### Fixed
- Music breaking off, and playback freezing after a pause (`cc71080`).

## 2.9.21 - 2026-05-09

### Added
- Hum-to-Search on web and mobile ([CR v6](docs/features-v6.md), `a2f9321`, `980add7`).

## 2.9.20 - 2026-04-30

### Added
- AI Shuffle and permanent library import ([CR v5](docs/features-v5.md), `fe4d0e4` and follow-up fixes).

## 2.9.19 - 2026-04-22

### Changed
- Detailed timing logs for YouTube resolving ([CR v4](docs/features-v4.md), `e95d92f`).

## 2.9.18 - 2026-04-21

### Changed
- Faster start of YouTube playback, and next-track prefetch ([CR v3](docs/features-v3.md), `8c77160`).

## Before 2.9.18 - 2026-02-15 to 2026-04-12

Early history, summarized because many commits have no detailed message:

- Initial release of the backend, web UI and mobile app (`174af43`).
- Play All, shuffle and deleting playlists (`7e1a02b`, `28fa76a`, `a520e43`).
- Fixes for 503 playback errors (`247f09c`), the `Infinity:NaN` track time (`8407239`) and
  case-sensitive library paths (`efe5f2b`).
