# Build YtDlpHomeDesktop for Windows 11 x64.
# Prerequisites: Python 3.12 x64 with desktop/requirements-desktop.txt installed
# (for example: py -3.12 -m venv .venv-desktop; .venv-desktop\Scripts\pip install -r desktop\requirements-desktop.txt).
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = if ($env:PYTHON) { $env:PYTHON } else { ".venv-desktop\Scripts\python.exe" }
if (-not (Test-Path $Python)) {
    throw "Не найдено окружение $Python. Создайте .venv-desktop на Python 3.12 и установите desktop\requirements-desktop.txt."
}

if (-not (Test-Path "desktop\vendor\yt-dlp.exe") -or
    -not (Test-Path "desktop\vendor\ffmpeg.exe") -or
    -not (Test-Path "desktop\vendor\ffprobe.exe") -or
    -not (Test-Path "desktop\vendor\deno.exe")) {
    & $Python desktop\fetch_vendor.py --platform windows-x64
}

& $Python desktop\make_icon.py

$env:PYINSTALLER_CONFIG_DIR = Join-Path $Root "build\pyinstaller-cache"
& $Python -m PyInstaller --noconfirm --clean `
    --distpath dist --workpath build\pyinstaller `
    desktop\ytdlp_home.spec

Write-Host "Готово: dist\YtDlpHomeDesktop\YtDlpHomeDesktop.exe"
