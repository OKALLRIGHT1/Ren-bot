<#
.SYNOPSIS
Build Ren-bot / Live2D-Suzu v2.0 lightweight Windows EXE launchers.

.DESCRIPTION
Compiles launcher.py once with PyInstaller (using Live2D-Suzu.spec) and emits
four role-aware Windows executables into dist\launchers\:
  - Live2D-Suzu.exe         (default single-PC all-in-one, or follows launch_mode.json)
  - Live2D-Suzu-Brain.exe   (independent 24/7 headless brain server)
  - Live2D-Suzu-Client.exe  (independent remote Qt desktop client + SSH tunnel + Live2D)
  - Live2D-Suzu-Setup.exe   (visual Tkinter launch-mode configuration wizard)
#>
[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$CopyToRoot
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location -LiteralPath $root
try {
    Write-Host "[1/2] Building Live2D-Suzu.exe via PyInstaller..." -ForegroundColor Cyan
    & $Python -m PyInstaller --noconfirm --clean Live2D-Suzu.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }

    $builtExe = Join-Path $root "dist\Live2D-Suzu.exe"
    if (-not (Test-Path -LiteralPath $builtExe)) {
        throw "Expected launcher binary not found: $builtExe"
    }

    $outDir = Join-Path $root "dist\launchers"
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null

    $targets = @(
        "Live2D-Suzu.exe",
        "Live2D-Suzu-Brain.exe",
        "Live2D-Suzu-Client.exe",
        "Live2D-Suzu-Setup.exe"
    )
    Write-Host "[2/2] Emitting role-aware EXE launchers to $outDir..." -ForegroundColor Cyan
    foreach ($name in $targets) {
        $dst = Join-Path $outDir $name
        Copy-Item -LiteralPath $builtExe -Destination $dst -Force
        Write-Host "  + $dst" -ForegroundColor Green
    }

    if ($CopyToRoot) {
        foreach ($name in $targets) {
            Copy-Item -LiteralPath (Join-Path $outDir $name) -Destination (Join-Path $root $name) -Force
        }
        Write-Host "Copied all 4 launchers to repository root." -ForegroundColor Yellow
    }
} finally {
    Pop-Location
}
