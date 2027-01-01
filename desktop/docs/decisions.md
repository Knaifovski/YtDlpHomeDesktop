# Решения YtDlpHomeDesktop

## D-01. Настольное приложение на Python + pywebview + PyInstaller — Базовое

**Решение.**

- YtDlpHomeDesktop — отдельное настольное приложение для macOS (arm64) и Windows 11 x64 с локальными загрузками на компьютер. Существующий Python-бэкенд (FastAPI, SQLite, очередь `yt-dlp`, статический интерфейс) переиспользуется целиком; окно — pywebview (системный WKWebView на macOS, WebView2 на Windows), упаковка — PyInstaller. Без Tauri, Electron, Swift, Node.js и сборщика фронтенда. Локальный HTTP-сервер слушает только `127.0.0.1` на случайном свободном порту.
- **Локальный режим:** SQLite, `config.json` и кэш Deno хранятся в каталоге данных приложения (`~/Library/Application Support/YtDlpHomeDesktop`, `%LOCALAPPDATA%\YtDlpHomeDesktop`). Корень загрузок по умолчанию — `~/Downloads/YtDlpHomeDesktop`. Внутри корня действуют локации, «Обзор», `.ytdlp-tmp` и проверка путей.
- **Первый запуск:** мастер с папкой по умолчанию; можно выбрать другую нативным диалогом; `POST /api/desktop/complete` сохраняет настройку.
- **Смена папки:** кнопка в шапке, нативный диалог, предупреждение; локации очищаются, история сохраняется, смена запрещена при активных задачах (409), старые файлы остаются на месте.
- **Desktop-only API:** `GET /api/desktop`, `PUT /api/desktop/root`, `POST /api/desktop/complete`. Контекст `DesktopContext` (`app/desktop.py`) создаётся лаунчером и кладётся в `app.state.desktop`; в серверном контексте эндпоинты отвечают 404. Десктоп-элементы интерфейса скрыты, если API недоступен.
- **Бинарники:** standalone `yt-dlp` 2026.12.12, `ffmpeg`/`ffprobe` b6.0, `deno` 2.9.8; `desktop/fetch_vendor.py` скачивает их в gitignored `desktop/vendor/` с проверкой SHA-256. Лаунчер задаёт `YTDLP_BIN`, `FFMPEG_LOCATION` (`--ffmpeg-location`), `PATH` (Deno) и `DENO_DIR`. Кнопка обновления `yt-dlp` отложена.
- **Сборка:** macOS arm64 — локально `desktop/build_macos.sh` (Python 3.12 venv, PyInstaller, ad-hoc `codesign`), результат `dist/YtDlpHomeDesktop.app`; Windows x64 — на Windows-ПК `desktop/build_windows.ps1`, результат `dist\YtDlpHomeDesktop\YtDlpHomeDesktop.exe`. GitHub Actions не используются; подписи Apple Developer и Windows-сертификаты для личного использования не нужны. Артефакты сборки и `desktop/vendor/` в Git не попадают.

**Почему.** Нужно локальное приложение под macOS и Windows, чтобы загрузки шли из сети компьютера (где доступен VPN), без настройки роутера и переписывания продукта с нуля. Переиспользование Python-бэкенда и статического интерфейса даёт паритет по функциям (история, угловая очередь, картинки, темы) при минимальной поддержке; pywebview не требует Swift/Node/Rust, а трей и глобальные хоткеи не нужны.

**Следствия.** Добавляются `app/desktop.py`, `app/api/desktop.py`, `desktop/` (лаунчер, `fetch_vendor.py`, `make_icon.py`, `ytdlp_home.spec`, скрипты сборки, `requirements-desktop.txt`, `docs/`), десктоп-модалки и кнопка в интерфейсе, поля `Settings.ffmpeg_location`/`YTDLP_BIN`, метод `Storage.set_root`, `Database.clear_locations`. Локальные загрузки используют сеть компьютера — VPN на компьютере решает вопрос доступности YouTube. Вне первой версии: переключение «локально/сервер», трей, хоткеи, автозапуск, кнопка обновления `yt-dlp`, Linux-сборка, подписанные установщики и автообновление приложения.
