#!/usr/bin/env bash
# Build YtDlpHomeDesktop.app on macOS arm64.
# Prerequisites: Python 3.12 environment with desktop/requirements-desktop.txt
# installed (recommended: uv venv --python 3.12 .venv-desktop).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-.venv-desktop/bin/python}"
if [ ! -x "$PYTHON" ]; then
  echo "Не найдено окружение $PYTHON." >&2
  echo "Создайте его: uv venv --python 3.12 .venv-desktop && .venv-desktop/bin/pip install -r desktop/requirements-desktop.txt" >&2
  exit 1
fi

if [ ! -f desktop/vendor/yt-dlp ] || [ ! -f desktop/vendor/ffmpeg ] || [ ! -f desktop/vendor/ffprobe ] || [ ! -f desktop/vendor/deno ]; then
  "$PYTHON" desktop/fetch_vendor.py --platform macos-arm64
fi

"$PYTHON" desktop/make_icon.py --icns desktop/assets/icon.icns

export PYINSTALLER_CONFIG_DIR="$ROOT/build/pyinstaller-cache"
"$PYTHON" -m PyInstaller --noconfirm --clean \
  --distpath dist --workpath build/pyinstaller \
  desktop/ytdlp_home.spec

APP="dist/YtDlpHomeDesktop.app"
# Ad-hoc signature for personal use (no Apple Developer certificate needed).
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
echo "Готово: $APP"
