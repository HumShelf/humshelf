; Inno Setup script for HumShelf - Standalone Edition (docs/features-v7.md, Phase 5)
;
; Packages the PyInstaller output (dist\HumShelf\) into a single per-user installer
; that needs no admin rights. Build it with build-installer.ps1, or directly:
;     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" HumShelf.iss
;
; The app's data (library, db, cache) lives in %LOCALAPPDATA%\HumShelf and is
; intentionally NOT removed on uninstall, so a reinstall keeps your collected library.

#define MyAppName "HumShelf"
#define MyAppVersion "2.18.3"
#define MyAppPublisher "HumShelf"
#define MyAppURL "https://github.com/HumShelf/humshelf"
#define MyAppExeName "HumShelf.exe"

[Setup]
; A stable AppId so upgrades replace the prior install instead of stacking.
AppId={{8F3A1B2C-9D4E-4F5A-AB6C-1234567890AB}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Per-user install: no UAC/admin prompt.
PrivilegesRequired=lowest
OutputDir=dist\installer
OutputBaseFilename=HumShelf-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
SetupIconFile=build\humshelf.ico
LicenseFile=LICENSE
VersionInfoVersion={#MyAppVersion}
; The app holds this name while it runs, so that setup can ask to close it (single_instance.py).
AppMutex=HumShelf

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Files of the previous version that the new one no longer has. Music and settings are in another folder.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; The entire one-folder PyInstaller build (exe + _internal with Python, deps, ffmpeg, web UI).
Source: "dist\HumShelf\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
