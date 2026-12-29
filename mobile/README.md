# HumShelf for Android and iOS

Flutter app for a HumShelf server. The server is described in the [main README](../README.md).

## Run

```bash
flutter pub get
flutter run --dart-define=API_BASE_URL=https://api.example.com/api/v1
```

Both build options are optional:

- `API_BASE_URL` is the server the app uses by default. Without it, the login screen asks for the address.
- `GOOGLE_SERVER_CLIENT_ID` shows the Google login. Use the web client id from the server's `.env` (`GOOGLE_CLIENT_ID`).
  Google also needs an Android client with the package name `io.github.humshelf` and the SHA-1 of your signing key.

In the app, "Connect to a home server (PC)" pairs with a desktop
edition in the same Wi-Fi instead. Plain `http://` works only for addresses in the home network.

The app keeps the login until the server rejects it, or until you log out with the account button on the search screen.

## Check

```bash
flutter analyze
flutter test
```

## Build with Android Studio

1. Install the **Flutter** plugin (**Settings > Plugins**), which brings the Dart plugin with it.
2. Open the `mobile` folder with **File > Open**, not the repository and not `mobile/android`.
3. If it asks for the Flutter SDK, choose its folder in **Settings > Languages & Frameworks > Flutter**. Then click **Pub get** in
   `pubspec.yaml`.
4. Choose your phone in the toolbar and click **Run**. How to prepare the phone is described below.

To get a file to install, use **Build > Flutter > Build APK** or the commands below. Android Studio's own **Generate App
Bundles or APKs** menu is for projects without Flutter.

## Install on an Android phone (Windows PowerShell)

You need the Android SDK, which comes with Android Studio, and a USB cable that supports data.

**Prepare the phone once:**

1. Tap **Build number** in **Settings > About phone** seven times. On Samsung it is under **Software information**; on
   Xiaomi, tap the **MIUI/OS version** instead.
2. Turn on **USB debugging** in **Developer options**. On Xiaomi, also turn on **Install via USB**.
3. Connect the phone and allow USB debugging when it asks.

**Build and install,** from the `mobile` folder:

```powershell
flutter build apk --debug --dart-define=API_BASE_URL=https://api.example.com/api/v1
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
& $adb devices
& $adb install -r build\app\outputs\flutter-apk\app-debug.apk
```

`devices` must list the phone as `device`, and the installation ends with `Success`. `-r` updates an installed app and
keeps its data. For everyday use, build with `--release` and install `app-release.apk`; see the next section.

| Problem | Solution |
|---|---|
| The phone is not listed | Try another cable or port, and set the USB mode to **File transfer**. Some phones need the manufacturer's USB driver. |
| `unauthorized` | Unlock the phone and allow USB debugging. |
| `more than one device/emulator` | Add the id shown by `devices`: `& $adb -s <id> install -r ...` |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` | The installed app has another signature. Uninstall it on the phone and install again. This deletes its downloaded tracks and saved login, but nothing on the server. |

Without a cable, copy the APK to the phone and open it there. Android asks you to allow installations from that source.

## Release build for Android

Android installs an update only if it has the same signature as the installed app. Create your own key once, and keep it
and its password safe:

```bash
keytool -genkey -v -keystore android/release.jks -keyalg RSA -keysize 4096 -validity 10000 -alias humshelf
```

Then create `android/key.properties`. Git ignores both files.

```properties
storeFile=release.jks
storePassword=...
keyAlias=humshelf
keyPassword=...
```

`flutter build apk --release` now uses this key. Without `key.properties` it uses the debug key and prints a warning; do not
share such a file. A phone that has the app with the debug key needs it uninstalled once before the first release build.
