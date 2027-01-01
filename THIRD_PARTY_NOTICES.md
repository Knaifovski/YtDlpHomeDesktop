# Сторонние компоненты

YtDlpHomeDesktop распространяется под Apache License 2.0 (см. `LICENSE`).
В собранное приложение (и в `desktop/vendor/` при сборке) попадают сторонние
бинарники и библиотеки, перечисленные ниже.

## Бинарники из `desktop/fetch_vendor.py`

### yt-dlp 2026.12.12

- Исходный код yt-dlp: <https://github.com/yt-dlp/yt-dlp> — лицензия **Unlicense**
  (текст: `licenses/Unlicense-yt-dlp.txt`).
- Используемые файлы `yt-dlp_macos` и `yt-dlp.exe` — это PyInstaller-сборки.
  По данным проекта yt-dlp (`README.md`, раздел Licensing) они включают код под
  **GPLv3+**, поэтому распространяются как составное произведение под
  **GPLv3+** (текст: `licenses/GPL-3.0.txt`).
- Исходники именно этой версии: <https://github.com/yt-dlp/yt-dlp/tree/2026.12.12>
- Список лицензий встроенных компонентов:
  <https://github.com/yt-dlp/yt-dlp/blob/2026.12.12/THIRD_PARTY_LICENSES.txt>

### ffmpeg и ffprobe (b6.0, сборки eugeneware/ffmpeg-static)

- Проект FFmpeg: <https://ffmpeg.org> — лицензия зависит от сборки.
- Windows x64 (`ffmpeg-win32-x64`, `ffprobe-win32-x64`): сборка gyan.dev
  `6.0-essentials_build`, лицензия **GPLv3**
  (`licenses/GPL-3.0.txt`), исходники:
  <https://github.com/FFmpeg/FFmpeg/commit/ea3d24bbe3>
- macOS arm64 (`ffmpeg-darwin-arm64`, `ffprobe-darwin-arm64`): сборка с
  `--enable-gpl --enable-version3 --enable-nonfree`. Бинарник содержит
  nonfree-компоненты и **не предназначен для распространения** — перед
  публикацией сборки приложения замените его на перераспространяемую сборку
  FFmpeg (GPL или LGPL).
- Исходники FFmpeg: <https://github.com/FFmpeg/FFmpeg>

### Deno 2.9.8

- Проект Deno: <https://github.com/denoland/deno>
- Лицензия **MIT** (Copyright 2018-2026 the Deno authors), текст:
  `licenses/MIT-Deno.txt`.
- Исходники этой версии:
  <https://github.com/denoland/deno/releases/tag/v2.9.8>

## Python-зависимости собранного приложения

Точные версии заданы в `desktop/requirements-desktop.txt`; полные тексты
лицензий находятся в метаданных соответствующих пакетов.

- FastAPI — MIT
- Uvicorn — BSD-3-Clause
- Pydantic — MIT
- pywebview — BSD-3-Clause
- PyInstaller — GPL-2.0-or-later с исключением для загрузчика (Bootloader
  Exception); не распространяется на лицензию собранного приложения
- Python — PSF License Agreement
- zstandard, httptools, websockets, watchfiles, python-dotenv и другие
  транзитивные зависимости `uvicorn[standard]` — BSD/MIT/Apache-2.0/PSF
  (см. метаданные пакетов)

## Примечание

Полные тексты лицензий, на которые есть ссылки выше, лежат в каталоге
`licenses/` и включаются в собранное приложение вместе с этим файлом.
