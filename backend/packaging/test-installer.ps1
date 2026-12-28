<#
.SYNOPSIS
  Install the newest build into a temporary folder, start it, and uninstall it.

.DESCRIPTION
  The app runs with its own temporary data folder and without the programs in PATH, as on a PC without Python and
  FFmpeg. Refuses to run where HumShelf is installed, because setup would replace that installation.
#>
[CmdletBinding()]
param([int]$Port = 8791)

$ErrorActionPreference = "Stop"
$repo = Split-Path (Split-Path $PSScriptRoot)
$key = "Software\Microsoft\Windows\CurrentVersion\Uninstall\{8F3A1B2C-9D4E-4F5A-AB6C-1234567890AB}_is1"
if ((Test-Path "HKCU:\$key") -or (Test-Path "HKLM:\$key")) { throw "HumShelf is installed on this PC." }

$setup = Get-ChildItem (Join-Path $repo "dist\installer\HumShelf-Setup-*.exe") |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$root = Join-Path ([IO.Path]::GetTempPath()) "humshelf-test-$([guid]::NewGuid().ToString('N'))"
$app = Join-Path $root "app"
$data = Join-Path $root "data"
New-Item -ItemType Directory $data | Out-Null
$running = $null
$saved = $env:PATH

function Wait-Exit($Process, [int]$Seconds, [string]$Name) {
    if (-not $Process.WaitForExit($Seconds * 1000)) { throw "$Name did not finish in $Seconds seconds." }
}

try {
    $install = Start-Process $setup.FullName -PassThru -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/NOICONS", "/DIR=`"$app`""
    Wait-Exit $install 180 "Setup"
    foreach ($file in "HumShelf.exe", "LICENSE.txt", "THIRD-PARTY.txt") {
        if (-not (Test-Path (Join-Path $app $file))) { throw "$file was not installed." }
    }

    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $env:DATA_DIR = $data
    $env:HUMSHELF_PORT = "$Port"
    $env:HUMSHELF_NO_BROWSER = "1"
    $running = Start-Process (Join-Path $app "HumShelf.exe") -PassThru
    $healthy = $false
    foreach ($second in 1..90) {
        try {
            Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 3 | Out-Null
            $healthy = $true
            break
        } catch { Start-Sleep 1 }
        if ($running.HasExited) { break }
    }
    Get-Content (Join-Path $data "logs\start.log") -ErrorAction SilentlyContinue
    if (-not $healthy) { throw "The installed app did not start." }
    $page = Invoke-WebRequest "http://127.0.0.1:$Port/" -UseBasicParsing
    if ($page.Content -notmatch "HumShelf") { throw "The web page is missing." }

    $second = Start-Process (Join-Path $app "HumShelf.exe") -PassThru
    Wait-Exit $second 60 "The second start"
    Write-Host "Installed, started, and refused a second start."
} finally {
    $env:PATH = $saved
    if ($running -and -not $running.HasExited) { $running.Kill(); $running.WaitForExit() }
    $uninstaller = Join-Path $app "unins000.exe"
    if (Test-Path $uninstaller) {
        Wait-Exit (Start-Process $uninstaller -PassThru -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES") 120 "Uninstall"
    }
}
foreach ($wait in 1..20) { if (-not (Test-Path (Join-Path $app "HumShelf.exe"))) { break }; Start-Sleep 1 }
if (Test-Path (Join-Path $app "HumShelf.exe")) { throw "The app was not removed." }
if (-not (Test-Path (Join-Path $data "db"))) { throw "Uninstalling must keep the data." }
Remove-Item $root -Recurse -Force
Write-Host "Uninstalled. The data was kept."
