# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for HumShelf - Standalone Edition (docs/features-v7.md Phase 4).

One-folder build (not one-file, so the bundled ffmpeg isn't re-extracted every launch).
Build from the backend/ directory:

    ../.venv/Scripts/python.exe -m PyInstaller desktop.spec --noconfirm

Output: dist/HumShelf/  (run dist/HumShelf/HumShelf.exe)
"""

import os
import sys

# The Microsoft Store version plays only the user's own music (build-standalone.ps1 -Store).
STORE = os.environ.get("HUMSHELF_STORE") == "1"
_GEMINI = "google.genai"  # hum to search
_YOUTUBE = ("yt_dlp", "yt_dlp_ejs", "ytmusicapi")  # yt_dlp_ejs: scripts that Deno runs for YouTube

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas: list = []
binaries: list = []
hiddenimports: list = []

# Heavy / dynamic-import packages: pull in submodules + data files so they survive freezing.
# yt_dlp in particular loads its extractors dynamically and must be collected wholesale.
for _pkg in (
    *(() if STORE else _YOUTUBE),
    "uvicorn",
    *(() if STORE else (_GEMINI,)),
    "google.auth",
    "email_validator",
    "bcrypt",
    "alembic",
    "webview",   # pywebview: native window; ships the WebView2 loader DLLs as package data
    "clr_loader",
    "zeroconf",  # mDNS advertisement for Home Remote (loads platform backends dynamically)
):
    _d, _b, _h = collect_all(_pkg)
    datas += _d
    binaries += _b
    hiddenimports += _h

# pythonnet's import name is 'clr'; ensure it survives freezing for the WebView2 backend.
hiddenimports += ["clr"]

# Our own package: routers/services are sometimes imported inside functions.
hiddenimports += collect_submodules("app")

# Web UI assets ship next to the backend (app/main.py resolves static/ relative to __file__).
datas += [("app/static", "app/static")]
# Alembic loads migrations as files, so they are needed next to the frozen modules.
datas += [("app/migrations", "app/migrations")]
hiddenimports += ["logging.config"]

# bcrypt and cryptography need python3t.dll. The installer from python.org puts it in a folder that PyInstaller 6.22.3
# does not search. Remove this with the next PyInstaller: https://github.com/pyinstaller/pyinstaller/issues/9562
_python3t = os.path.join(sys.base_prefix, "abi3t-compat", "python3t.dll")
if os.path.isfile(_python3t):
    binaries += [(_python3t, ".")]

# Programs from build-standalone.ps1, which only YouTube needs. They land in _internal/ffmpeg and _internal/deno.
for _name in () if STORE else ("ffmpeg", "deno"):
    _program = os.path.join("vendor", _name, f"{_name}.exe")
    if not os.path.exists(_program):
        raise SystemExit(f"{_program} is missing. Run build-standalone.ps1 instead of PyInstaller.")
    binaries += [(_program, _name)]

a = Analysis(
    ["app/desktop.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PySide6", "PyQt5"]
    + ([*_YOUTUBE, _GEMINI, "app.standalone.ytdlp_updater"] if STORE else []),
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HumShelf",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # messages go to logs/start.log in the data folder (see app/desktop.py)
    icon=os.path.join("..", "build", "humshelf.ico"),
    manifest=os.path.join("packaging", "HumShelf.manifest"),  # sharp on every monitor
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="HumShelf-Store" if STORE else "HumShelf",
)
