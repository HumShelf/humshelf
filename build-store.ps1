<#
.SYNOPSIS
  Build the package for the Microsoft Store (dist\store\HumShelf-x.y.z.msix).

.DESCRIPTION
  This version of HumShelf plays only the user's own music: it is built without the parts for YouTube, and without
  FFmpeg, Deno and the yt-dlp updater, which only YouTube needs. Hum to search is left out too, because of Google's terms.

  The package is not signed, because the Store signs it. To try it on this PC, turn on Developer Mode in the Windows
  settings and register the folder that the package is made of:

      Add-AppxPackage -Register dist\store\package\AppxManifest.xml

  To remove it again, with its data:  Get-AppxPackage HumShelf.Test | Remove-AppxPackage

.NOTES
  Run from the repository root:  ./build-store.ps1
  Requires the Windows SDK. The values for a real submission are in Partner Center, under Product identity.
#>
[CmdletBinding()]
param(
    [string]$Name = "HumShelf.Test",
    [string]$Publisher = "CN=HumShelf Test",
    [string]$PublisherName = "HumShelf",
    # Python for the build environment, see build-standalone.ps1.
    [string]$Python,
    # Package the dist\HumShelf-Store folder as it is, without building it again.
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$app = Join-Path $repo "dist\HumShelf-Store"
$out = Join-Path $repo "dist\store"
$package = Join-Path $out "package"
$icons = Join-Path $repo "build\store-icons"

function Find-SdkTool([string]$File) {
    $found = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\$File" -ErrorAction SilentlyContinue |
        Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
    if (-not $found) { throw "$File was not found. Install the Windows SDK: winget install Microsoft.WindowsSDK.10.0.26100" }
    $found.FullName
}

function Invoke-Tool([string]$File, [string[]]$Arguments) {
    # Windows PowerShell takes messages on stderr for errors if the output is redirected. The exit code decides.
    $ErrorActionPreference = "Continue"
    $output = & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed: $File`n$($output -join "`n")" }
}

$makeappx = Find-SdkTool "makeappx.exe"
$makepri = Find-SdkTool "makepri.exe"
if ((Get-Content (Join-Path $repo "HumShelf.iss") -Raw) -notmatch '#define MyAppVersion "([\d.]+)"') { throw "No version found." }
$version = $Matches[1]

if (-not $SkipBuild) { & (Join-Path $repo "build-standalone.ps1") -Store -Python $Python }

# 1. Manifest and icons. makepri lists the sizes of the icons, so that Windows picks the right ones.
foreach ($folder in $package, $icons) { if (Test-Path $folder) { Remove-Item $folder -Recurse -Force } }
New-Item -ItemType Directory -Force -Path $package, $icons | Out-Null
$manifest = Get-Content (Join-Path $repo "backend\packaging\store\AppxManifest.xml") -Raw -Encoding UTF8
$values = @{ NAME = $Name; PUBLISHER = $Publisher; PUBLISHER_NAME = $PublisherName; VERSION = "$version.0" }
foreach ($key in $values.Keys) {
    $manifest = $manifest.Replace("@$key@", [Security.SecurityElement]::Escape($values[$key]))
}
[IO.File]::WriteAllText((Join-Path $icons "AppxManifest.xml"), $manifest)
Invoke-Tool (Join-Path $repo "build\venv\Scripts\python.exe") @((Join-Path $repo "backend\packaging\store\icons.py"),
    (Join-Path $repo "icon.png"), (Join-Path $icons "Assets"))
$config = Join-Path $repo "build\priconfig.xml"
Invoke-Tool $makepri @("createconfig", "/cf", $config, "/dq", "en-US", "/pv", "10.0.0", "/o")
# Without this part, makepri would put the icon sizes into separate packages.
$xml = [xml](Get-Content $config -Raw)
$split = $xml.SelectSingleNode("/resources/packaging")
if ($split) { [void]$split.ParentNode.RemoveChild($split) }
$xml.Save($config)
Invoke-Tool $makepri @("new", "/pr", $icons, "/cf", $config, "/mn", (Join-Path $icons "AppxManifest.xml"),
    "/of", (Join-Path $icons "resources.pri"), "/o")

# 2. Package
Copy-Item (Join-Path $app "*") $package -Recurse
Copy-Item (Join-Path $icons "*") $package -Recurse
$msix = Join-Path $out "HumShelf-$version.msix"
Invoke-Tool $makeappx @("pack", "/d", $package, "/p", $msix, "/o")
Write-Host "== Store package ready: $msix ($([math]::Round((Get-Item $msix).Length / 1MB)) MB) ==" -ForegroundColor Green
