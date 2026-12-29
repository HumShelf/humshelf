# Privacy policy

Applies to HumShelf for Windows (from the installer or the Microsoft Store), the Docker version, and the Android app.
Last changed on 29 December 2026.

## In short

- HumShelf runs on your own computer. Your music and everything HumShelf knows about it stay there.
- The HumShelf project runs no server for the app, has no user accounts and receives no data from it. There are no ads, no
  tracking and no usage statistics.
- Only features that you set up or turn on send something to other companies: hum to search (Google), AI radio (Groq), YouTube,
  and logging in with Google. All of them are off at first.

## What HumShelf stores on your computer

| What | Why |
|---|---|
| Titles, artists, albums, covers and file locations of your songs | To show and play your collection |
| Playlists, liked songs, how often and when you last played a song | For your library and "liked songs" |
| A list of what was played when | Deleted after 90 days |
| Your settings, the PIN for phones, and your Google Gemini key if you entered one | To keep your choices |
| Log files, up to about 30 MB, with searches, song names, file locations, error messages and network addresses of phones that entered a wrong PIN | To find the cause of problems. Old entries are overwritten |

HumShelf reads the songs in the music folder that you choose and does not change them.

The Gemini key and the PIN are stored as plain files in your Windows user account. Other standard users of the computer cannot
read them, but programs that you run can.

**Where:** `%LOCALAPPDATA%\HumShelf` for the installer version, and `%LOCALAPPDATA%\Packages\<HumShelf package>\LocalState` for the
Microsoft Store version. With Docker, it is the `data` folder next to `docker-compose.yml`, unless you chose another one.

## What is sent to others, and when

### Hum to search: Google

Not part of the Microsoft Store version. In the others, it works only after a key for Google Gemini has been entered. HumShelf uses the microphone only when you click the microphone button,
for ten seconds, and Windows or your browser asks for permission first.

- **Sent to Google:** the recording, a fixed instruction to recognize the melody, and the key. Google also sees your internet
  address. When you save a key, HumShelf asks Google once whether it is valid.
- **Not sent:** your name, your music files or the list of your songs.
- **Afterwards:** HumShelf does not keep the recording. The answer from Google (artist and title) appears in the log file.

What Google does with a recording depends on your key. According to
[Google's terms](https://ai.google.dev/gemini-api/terms) of 23 March 2026:

- **Free keys:** Google uses recordings and answers to improve its products, and **people may listen to them**. Google asks not to
  send sensitive or personal information. For users in the European Economic Area, Switzerland and the United Kingdom, the rules
  for paid keys apply to free ones too.
- **Paid keys:** Google does not use them to improve its products, and keeps them for a limited time to detect abuse.
- Google requires you to be at least 18 years old to use such a key.

So hum the melody, and do not say anything private while recording.

**To stop this:** remove the key in **Settings**, or do not click the microphone.

### AI radio: Groq

Works only if whoever runs HumShelf has set a `GROQ_API_KEY`. When you use it, or when the queue ends while you are logged in,
artists and titles are sent to [Groq](https://groq.com/privacy-policy) in the USA, which suggests similar songs. These are up to 50
songs of the list that you are playing. If there are fewer than two, the last songs that you played are added. Groq
[says](https://console.groq.com/docs/your-data) that it does not keep such requests by default, except for up to 30 days to solve
problems or investigate abuse. To stop this, remove the key.

### YouTube

Not part of the Microsoft Store version. In the others it is off until you turn it on under **Music sources**, or with
`YOUTUBE_ENABLED` on a server. Then:

- Your searches, and which videos you play, go to YouTube, which belongs to Google. YouTube also sees your internet address.
  [Google's privacy policy](https://policies.google.com/privacy) applies.
- Cover pictures of YouTube songs are loaded directly from Google. This can continue for songs that are already in your library
  after you have turned YouTube off.
- The Windows installer version gets updates of the program yt-dlp from GitHub, about once a day when it starts.
- If you gave HumShelf a file with YouTube cookies, they are sent to YouTube.

### Log in with Google

Only on servers whose owner has set it up. The server receives your email address and an ID of your Google account, and stores both.

### Microsoft

HumShelf shows its window with Microsoft Edge WebView2, which is part of Windows. The Microsoft Store installs and updates the Store
version. [Microsoft's privacy statement](https://privacy.microsoft.com/privacystatement) applies to both. HumShelf sends them
nothing about you or your music.

Links in HumShelf, for example to GitHub, open the website of someone else, with its own rules.

## Phones in your network

The desktop app can let phones in your network connect. This is off until you turn it on in **Settings**.

- A phone needs the PIN once and then stays connected until you log out there.
- While it is on, HumShelf announces the name and address of your computer in your network, so that the Android app can find it.
- The connection is **not encrypted**. Turn it on only in a network that you trust.
- Nothing of this goes through the internet or through us.

## The Android app

It connects only to the HumShelf that you choose. It stores the address and the login in the protected storage of the phone, and the
songs that you download. For hum to search it records ten seconds, sends them to your HumShelf, which passes them on to Google as
described above, and deletes them from the phone, also if you cancel.

## HumShelf on someone else's server

If you use a HumShelf that another person runs, that person decides about your data: your user name, your password (stored only as a
hash), your email address if you log in with Google, and your playlists, likes and what you played. They also decide which of
the services above are set up. Ask them if you want to see or delete your data.

## Seeing and deleting your data

Everything is on your computer, in the folders named above, so you can look at it, copy it and delete it at any time, without asking us.

- **Microsoft Store version:** uninstalling deletes all of it. Your music, including the `HumShelf` folder in your music folder, stays.
- **Installer version:** uninstalling keeps the data folder, so that you can install HumShelf again. Delete `%LOCALAPPDATA%\HumShelf`
  to remove it. If you started with an empty HumShelf folder, **your songs are in there too**, in `library`.
- **Docker:** delete the `data` folder. Songs that you put into it are deleted as well.

We have no data about you that we could show, correct or delete. For data at Google or Groq, please contact them.

## Children

HumShelf is not directed at children and does not knowingly collect anything about them. Google requires users of a Gemini key,
which hum to search needs, to be at least 18 years old.

## Changes

If HumShelf starts to handle data differently, this page changes with that version. The
[history of this page](https://github.com/HumShelf/humshelf/commits/main/PRIVACY.md) shows every change.

## Contact

HumShelf is a free, open source project. For questions about privacy, or to report an unsuitable answer of an AI feature, write to
[humshelf@gmail.com](mailto:humshelf@gmail.com). We use your message and your address only to answer you. The mailbox is at Google.

You can also open an issue on [GitHub](https://github.com/HumShelf/humshelf/issues). Everybody can read it, so leave out anything
private.
