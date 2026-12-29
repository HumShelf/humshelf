# Microsoft Store version

A package of the desktop app for the Microsoft Store. It is a test so far and has not been submitted.

## Differences from the installer

| | Installer | Store |
|---|---|---|
| YouTube | Off, can be turned on | Not included, and not mentioned in the app |
| FFmpeg, Deno, yt-dlp and its updater | Included | Left out, because only YouTube needs them |
| Hum to search | With the user's own Gemini key | Not included, and not mentioned in the app. Google's terms do not fit an app for everybody |
| Database, settings, cache | `%LOCALAPPDATA%\HumShelf`, kept when uninstalling | `%LOCALAPPDATA%\Packages\<package>`, **deleted by Windows when uninstalling** |
| "Start with an empty HumShelf folder" | `library` in the data folder | `HumShelf` in the user's music folder, so that songs outlast the app |
| Firewall, for phones | Windows asks | The package brings rules for private networks. In a public one, the phone is blocked and **Settings** shows a hint |
| Updates | New installer | By the Store |

Both versions can be installed next to each other. They do not share their data.

The app finds out by itself which version it is: `app_dirs.store_package()` asks Windows for the package, and
`settings.youtube_is_available()` and `settings.hum_search_is_available()` look for the libraries.

## Build

`./build-store.ps1` needs the Windows SDK and creates `dist\store\HumShelf-x.y.z.msix`. The manifest and the icon script are in
`backend/packaging/store/`.

## Try it

The package is not signed, because the Store does that. To try it without the Store:

1. Turn on **Developer Mode** in the Windows settings (search for "developer settings").
2. Register the folder that the package was made from. It has to stay where it is:

   ```powershell
   Add-AppxPackage -Register dist\store\package\AppxManifest.xml
   ```
3. Start **HumShelf** from the Start menu.

To remove it with its data: `Get-AppxPackage HumShelf.Test | Remove-AppxPackage`

## Before a submission

- Register as an individual developer in Partner Center and reserve the name.
- Build with the values from **Product identity** there: `./build-store.ps1 -Name ... -Publisher "CN=..." -PublisherName ...`
- Enter the address of the [privacy policy](../PRIVACY.md): `https://github.com/HumShelf/humshelf/blob/main/PRIVACY.md`. Update it in
  the same change whenever the app stores or sends something new.
- Explain the `runFullTrust` capability: HumShelf is a desktop program that runs a local web server and reads the music folder.
- Run the Windows App Certification Kit.
