<#
.SYNOPSIS
  Build the HumShelf desktop app into a self-contained Windows folder.

.DESCRIPTION
  Produces dist/HumShelf/ - a folder with HumShelf.exe and everything it needs (Python, libraries, web UI,
  FFmpeg and Deno). The target PC needs nothing preinstalled. See docs/features-v7.md (Phase 4).

  The build uses its own Python environment, so that it contains only what the app needs. FFmpeg and Deno are
  downloaded once, in fixed versions, and checked against their published SHA-256.

.NOTES
  Run from the repository root:  ./build-standalone.ps1
  Needs Python 3.15 (the "py" launcher, or pass -Python).
#>
[CmdletBinding()]
param(
    # Python that creates the build environment.
    [string]$Python,
    # Build dist\HumShelf-Store for the Microsoft Store: without YouTube (and so without FFmpeg and Deno) and without hum to search.
    [switch]$Store
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # The progress bar slows downloads down a lot.
$repo = $PSScriptRoot
$pythonVersion = "3.15"
$backend = Join-Path $repo "backend"
$venv = Join-Path $repo "build\venv"
$py = Join-Path $venv "Scripts\python.exe"
$vendor = Join-Path $backend "vendor"

# To update a program: change its version, and take the new SHA-256 from its release page on GitHub.
$ffmpegUrl = "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"
$ffmpegSha = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
$denoUrl = "https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip"
$denoSha = "a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d"

function Get-Program([string]$Name, [string]$Url, [string]$Sha256, [string[]]$Files) {
    <# Download a zip file, check it, and copy the given files out of it to backend\vendor\<Name>. #>
    $folder = Join-Path $vendor $Name
    $stamp = Join-Path $folder "sha256.txt"
    if ((Test-Path $stamp) -and ((Get-Content $stamp -Raw).Trim() -eq $Sha256)) {
        Write-Host "[build] $Name is up to date"
        return
    }
    Write-Host "[build] Downloading $Name..."
    if (Test-Path $folder) { Remove-Item $folder -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $zip = Join-Path $folder "download.zip"
    $extracted = Join-Path $folder "extracted"
    Invoke-WebRequest -Uri $Url -OutFile $zip -UseBasicParsing
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $Sha256) {
        Remove-Item $zip -Force
        throw "The download of $Name does not match its SHA-256."
    }
    Expand-Archive -Path $zip -DestinationPath $extracted
    foreach ($file in $Files) {
        $source = Get-ChildItem $extracted -Recurse -File | Where-Object { $_.Name -eq $file } | Select-Object -First 1
        if (-not $source) { throw "$file is missing in the download of $Name." }
        Copy-Item $source.FullName $folder
    }
    Remove-Item $extracted, $zip -Recurse -Force
    Set-Content $stamp $Sha256
}

function Invoke-Python([string[]]$Arguments) {
    # Windows PowerShell takes messages on stderr for errors if the output is redirected. The exit code decides.
    $ErrorActionPreference = "Continue"
    & $py @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed: python $Arguments" }
}

Write-Host "== HumShelf desktop build ==" -ForegroundColor Cyan

# 1. Python environment. One from another Python version is made again.
if (Test-Path $py) {
    $found = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($found -ne $pythonVersion) {
        Write-Host "[build] Replacing the build environment (Python $found) with Python $pythonVersion"
        Remove-Item $venv -Recurse -Force
    }
}
if (-not (Test-Path $py)) {
    if ($Python) { & $Python -m venv $venv } else { & py "-$pythonVersion" -m venv $venv }
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment. Python $pythonVersion is needed." }
}
Invoke-Python @("-m", "pip", "install", "--quiet", "--disable-pip-version-check",
    "-r", (Join-Path $backend "requirements-build.txt"))

# 2. Programs that the app starts
if (-not $Store) {
    Get-Program "ffmpeg" $ffmpegUrl $ffmpegSha @("ffmpeg.exe", "LICENSE")
    Get-Program "deno" $denoUrl $denoSha @("deno.exe")
}

# 3. Icon and licenses
$icon = Join-Path $repo "build\humshelf.ico"
Invoke-Python @("-c", "import sys; from PIL import Image; Image.open(sys.argv[1]).convert('RGBA').save(sys.argv[2])",
    (Join-Path $repo "icon.png"), $icon)
if ($Store) { $licenses = @("--without", "yt-dlp", "yt-dlp-ejs", "ytmusicapi", "google-genai") }
else { $licenses = @("--ffmpeg-license", (Join-Path $vendor "ffmpeg\LICENSE")) }
Invoke-Python (@((Join-Path $backend "packaging\third_party.py"), (Join-Path $repo "build\THIRD-PARTY.txt")) + $licenses)

# 4. Freeze. Run from backend\ so the relative paths in the spec resolve.
Write-Host "[build] Running PyInstaller (this takes a few minutes)..."
Push-Location $backend
$env:HUMSHELF_STORE = if ($Store) { "1" } else { "" }
try {
    Invoke-Python @("-m", "PyInstaller", "desktop.spec", "--noconfirm", "--log-level", "WARN",
        "--distpath", (Join-Path $repo "dist"), "--workpath", (Join-Path $repo $(if ($Store) { "build\pyinstaller-store" } else { "build\pyinstaller" })))
} finally {
    $env:HUMSHELF_STORE = ""
    Pop-Location
}

$out = Join-Path $repo $(if ($Store) { "dist\HumShelf-Store" } else { "dist\HumShelf" })
Copy-Item (Join-Path $repo "LICENSE") (Join-Path $out "LICENSE.txt")
Copy-Item (Join-Path $repo "build\THIRD-PARTY.txt") $out
$mb = [math]::Round((Get-ChildItem $out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "== Build complete: $out ($mb MB) ==" -ForegroundColor Green
