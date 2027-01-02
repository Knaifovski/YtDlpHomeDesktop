# YtDlpHomeDesktop

Настольное приложение для локальных загрузок видео, аудио и картинок по ссылке (macOS arm64 и Windows 11 x64). Переиспользует Python-бэкенд (FastAPI, SQLite, очередь `yt-dlp`) и статический интерфейс; окно — pywebview (системный WKWebView на macOS, WebView2 на Windows), упаковка — PyInstaller. Без Docker, сервера, Node.js и Rust.

Загрузки идут из сети компьютера, поэтому VPN на компьютере решает вопрос доступности YouTube.

Документация: [требования](desktop/docs/requirements.md), [решения](desktop/docs/decisions.md), [сторонние компоненты и лицензии](THIRD_PARTY_NOTICES.md).

## Структура

- `app/` — Python-бэкенд и статический интерфейс: FastAPI, SQLite-очередь, локации, история, угловая очередь, картинки из буфера, темы; `app/desktop.py` и `app/api/desktop.py` — десктоп-контекст и desktop-only API.
- `desktop/launcher.py` — запуск локального Uvicorn на `127.0.0.1:<свободный порт>` и окна pywebview; JS-API `choose_folder` для нативного выбора папки; флаг `--minimized`.
- `desktop/tray.py` — нативный значок в трее (macOS `NSStatusBar`, Windows `Shell_NotifyIconW`) с меню «Открыть»/«Выход».
- `desktop/autostart.py` — автозапуск при входе в систему (LaunchAgent на macOS, `HKCU\...\Run` на Windows); доступен только в собранном приложении.
- `desktop/instance.py` — single-instance защита: повторный запуск показывает окно уже работающего приложения.
- `desktop/__main__.py` — запуск в разработке: `python -m desktop`.
- `desktop/fetch_vendor.py` — скачивание бинарников `yt-dlp`, `ffmpeg`, `ffprobe`, `deno` в `desktop/vendor/` с проверкой SHA-256.
- `desktop/make_icon.py` — генерация `desktop/assets/icon.png`, `icon.ico`, `icon.icns` без Pillow и iconutil.
- `desktop/ytdlp_home.spec` — спека PyInstaller.
- `desktop/build_macos.sh`, `desktop/build_windows.ps1` — сборка приложения.
- `desktop/requirements-desktop.txt` — зависимости приложения; `requirements-dev.txt` — зависимости для тестов.
- `desktop/docs/` — требования и принятые решения.

## Запуск и сборка

### macOS (arm64)

```bash
uv venv --python 3.12 .venv-desktop
uv pip install --python .venv-desktop/bin/python -r desktop/requirements-desktop.txt
PYTHON=.venv-desktop/bin/python bash desktop/build_macos.sh
open dist/YtDlpHomeDesktop.app
```

Скрипт скачивает `yt-dlp` (2026.12.12), `ffmpeg`/`ffprobe` (b6.0) и `deno` (2.9.8) в `desktop/vendor/` с проверкой SHA-256, генерирует иконку и собирает `dist/YtDlpHomeDesktop.app` с ad-hoc подписью. Если macOS предупредит о неизвестном разработчике: правый клик по приложению → «Открыть» → «Открыть» (или `xattr -dr com.apple.quarantine dist/YtDlpHomeDesktop.app`).

### Windows 11 x64

Установите Python 3.12 x64, затем в PowerShell из корня репозитория:

```powershell
py -3.12 -m venv .venv-desktop
.venv-desktop\Scripts\pip install -r desktop\requirements-desktop.txt
powershell -ExecutionPolicy Bypass -File desktop\build_windows.ps1
dist\YtDlpHomeDesktop\YtDlpHomeDesktop.exe
```

Скрипт скачивает Windows-бинарники в `desktop\vendor\`, собирает `dist\YtDlpHomeDesktop\` и запускает `YtDlpHomeDesktop.exe` оттуда (рядом должны лежать остальные файлы папки). При предупреждении SmartScreen — «Подробнее» → «Всё равно запустить». Нужен WebView2 Runtime (в Windows 11 обычно уже установлен).

### Разработка

```bash
.venv-desktop/bin/python desktop/fetch_vendor.py --platform macos-arm64   # или windows-x64
.venv-desktop/bin/python -m desktop
```

Без `desktop/vendor/` можно использовать системные `yt-dlp`, `ffmpeg` и `deno` из `PATH`.

Тесты:

```bash
uv pip install --python .venv-desktop/bin/python -r requirements-dev.txt
.venv-desktop/bin/python -m pytest -q
```

## Обновление

### После изменений кода

Пересоберите приложение: `bash desktop/build_macos.sh` (macOS) или
`desktop\build_windows.ps1` (Windows). В dev-режиме (`python -m desktop`)
пересборка не нужна. История, локации и настройки хранятся в каталоге данных
приложения и при обновлении сохраняются.

### Обновление бинарников (yt-dlp, ffmpeg, ffprobe, deno)

Версии зафиксированы в `desktop/fetch_vendor.py`:

1. Обновите `VERSION_YTDLP`, `VERSION_DENO` или `FFMPEG_TAG` и URL в `SPECS`.
2. Впишите новые SHA-256 скачанных файлов в `CHECKSUMS` (при несовпадении
   `fetch_vendor.py` остановится с ошибкой).
3. Скачайте новые файлы:
   `python desktop/fetch_vendor.py --platform macos-arm64 --force`
   (или `windows-x64`).
4. Пересоберите приложение — собранная версия использует файлы из
   `desktop/vendor/`.
5. Если обновляли yt-dlp, обновите версию и ссылки на исходники в
   `THIRD_PARTY_NOTICES.md`.

## Поведение приложения

- **Первый запуск:** мастер настройки предлагает папку загрузок по умолчанию `~/Downloads/YtDlpHomeDesktop` (Windows: `%USERPROFILE%\Downloads\YtDlpHomeDesktop`), можно выбрать другую нативным диалогом. «Продолжить» сохраняет настройку; при следующих запусках мастер не показывается. Закрыть мастер по Escape/клику мимо окна нельзя.
- **Смена папки:** кнопка «Папка загрузок» в шапке. Выбор новой папки — нативным диалогом, сохранение — с предупреждением: список локаций очищается, история загрузок сохраняется, старые файлы остаются в прежней папке. Пока есть активные задачи, смена запрещена (409).
- **Данные:** SQLite, `config.json` и кэш Deno — в каталоге данных приложения (`~/Library/Application Support/YtDlpHomeDesktop` на macOS, `%LOCALAPPDATA%\YtDlpHomeDesktop` на Windows). Внутри выбранной папки действуют локации, «Обзор», `.ytdlp-tmp` и защита путей.
- **Имя файла:** необязательное поле «Имя файла» работает для видео, аудио и картинок (расширение подставляется автоматически по формату). Если файл с таким именем уже есть в локации, приложение предлагает перезаписать его, переименовать новый файл (суффикс `-2`, `-3`, …) или отменить загрузку. При перезаписи старый файл остаётся нетронутым до успешного завершения новой загрузки.
- **Локальный сервер:** слушает только `127.0.0.1` на случайном свободном порту; в интерфейсе доступны история, угловая очередь, картинки из буфера и темы.
- **Бинарники:** версии зафиксированы в `desktop/fetch_vendor.py`; обновление — правка версии/URL/SHA-256 и пересборка. Кнопка обновления `yt-dlp` внутри приложения — вне первой версии.
- **Трей и закрытие окна:** трей включён по умолчанию — закрытие окна сворачивает приложение в трей (загрузки продолжаются), выход — через меню трея или ⌘Q на macOS. Переключатель «Сворачивать в трей при закрытии окна» и «Запускать при входе в систему» — в кнопке «Настройки» в шапке. Автозапуск стартует приложение свёрнутым в трей и настраивается только в собранной версии; в dev-режиме переключатель недоступен.
- **Cookies:** в «Настройках» можно выбрать глобальный источник cookies для видео и аудио — не использовать, читать напрямую из браузера (Chrome, Chromium, Brave, Edge, Firefox, Safari, Opera, Vivaldi; профиль необязателен) или загрузить файл `cookies.txt` в формате Netscape. Импортированный файл копируется в папку данных приложения и хранится с правами `0600`. В серверном режиме без UI доступны переменные `YTDLP_COOKIES_FILE` и `YTDLP_COOKIES_FROM_BROWSER`.
- **Артефакты:** `desktop/vendor/`, `desktop/assets/icon.*`, `build/`, `dist/`, `.venv-desktop/` в Git не попадают.

## Чек-лист проверки после сборки

1. Первый запуск: мастер настройки, папка по умолчанию, «Продолжить».
2. Смена папки: предупреждение, локации очищены, история сохранена; при активной загрузке — ошибка.
3. Локации и «Обзор», загрузка видео/аудио (YouTube — при доступе к нему на компьютере), картинка и текст из буфера (`Ctrl+V`/`⌘V`), темы, история и угловая очередь, перезапуск приложения.
4. На Windows 11 x64 — тот же сценарий после сборки `desktop\build_windows.ps1`.
5. Трей и автозапуск: закрыть окно (сворачивается в трей), «Открыть» из меню трея, «Выход»; в «Настройках» выключить/включить трей и автозапуск, проверить запуск свёрнутым после перезахода в систему (Windows: значение в `HKCU\...\Run`, macOS: `~/Library/LaunchAgents/com.ytdlphomedesktop.plist`).
