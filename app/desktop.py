"""Desktop (local) mode context: per-user config and downloads root management.

The desktop launcher stores its configuration next to the SQLite database in
the OS application data directory. The server deployment never creates this
context, so all desktop-only endpoints stay disabled there.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .config import Settings
from .cookies import (
    COOKIE_FILE_NAME,
    COOKIE_SOURCES,
    CookiesError,
    build_browser_token,
    normalize_browser,
    normalize_profile,
    validate_cookie_file,
)
from .db import Database
from .paths import PathError, Storage

APP_NAME = "YtDlpHomeDesktop"
CONFIG_FILENAME = "config.json"


def app_data_dir(
    platform_name: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Return the per-user application data directory for the current OS."""

    plat = platform_name if platform_name is not None else sys.platform
    home_path = Path(home) if home is not None else Path.home()
    env_map = os.environ if env is None else env
    if plat == "darwin":
        return home_path / "Library" / "Application Support" / APP_NAME
    if plat.startswith("win"):
        base = env_map.get("LOCALAPPDATA") or env_map.get("APPDATA")
        if base:
            return Path(base) / APP_NAME
        return home_path / "AppData" / "Local" / APP_NAME
    base = env_map.get("XDG_DATA_HOME")
    if base:
        return Path(base) / APP_NAME
    return home_path / ".local" / "share" / APP_NAME


def default_downloads_root(home: Path | None = None) -> Path:
    """Return the default downloads root (~/Downloads/YtDlpHomeDesktop)."""

    home_path = Path(home) if home is not None else Path.home()
    return home_path / "Downloads" / APP_NAME


class DesktopError(Exception):
    """Expected desktop-mode error with an HTTP status and Russian message."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class DesktopContext:
    """Holds desktop configuration persisted in ``config.json``."""

    def __init__(
        self,
        config_path: str | Path,
        default_root: str | Path,
        app_data_dir: str | Path | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.default_root = Path(default_root)
        self.app_data_dir = (
            Path(app_data_dir) if app_data_dir is not None else self.config_path.parent
        )
        self._configured = False
        self._tray_enabled = True
        self._downloads_root = self.default_root
        self._cookies_source = "none"
        self._cookies_browser = "chrome"
        self._cookies_profile = ""
        self._load()

    @classmethod
    def for_current_user(cls) -> "DesktopContext":
        data_dir = app_data_dir()
        return cls(data_dir / CONFIG_FILENAME, default_downloads_root())

    def _load(self) -> None:
        try:
            raw = self.config_path.read_text(encoding="utf-8")
        except OSError:
            return
        try:
            data = json.loads(raw)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        root_value = data.get("downloads_root")
        if isinstance(root_value, str) and root_value.strip():
            self._downloads_root = Path(root_value).expanduser()
        self._configured = bool(data.get("configured"))
        tray_value = data.get("tray_enabled")
        if isinstance(tray_value, bool):
            self._tray_enabled = tray_value
        source_value = data.get("cookies_source")
        if isinstance(source_value, str) and source_value in COOKIE_SOURCES:
            self._cookies_source = source_value
        browser_value = data.get("cookies_browser")
        if isinstance(browser_value, str):
            try:
                self._cookies_browser = normalize_browser(browser_value)
            except CookiesError:
                pass
        profile_value = data.get("cookies_profile")
        if isinstance(profile_value, str):
            try:
                self._cookies_profile = normalize_profile(profile_value)
            except CookiesError:
                pass

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "downloads_root": str(self._downloads_root),
            "configured": bool(self._configured),
            "tray_enabled": bool(self._tray_enabled),
            "cookies_source": self._cookies_source,
            "cookies_browser": self._cookies_browser,
            "cookies_profile": self._cookies_profile,
        }
        temp_path = self.config_path.with_name(self.config_path.name + ".tmp")
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temp_path, self.config_path)

    @property
    def downloads_root(self) -> Path:
        return self._downloads_root

    @property
    def configured(self) -> bool:
        return self._configured

    @property
    def tray_enabled(self) -> bool:
        return self._tray_enabled

    @property
    def cookies_file_path(self) -> Path:
        return self.app_data_dir / COOKIE_FILE_NAME

    def cookies_state(self) -> dict[str, Any]:
        path = self.cookies_file_path
        file_exists = path.is_file()
        file_size: int | None = None
        file_updated_at: str | None = None
        if file_exists:
            try:
                stat_result = path.stat()
                file_size = stat_result.st_size
                file_updated_at = datetime.fromtimestamp(
                    stat_result.st_mtime, timezone.utc
                ).isoformat(timespec="seconds")
            except OSError:
                file_exists = False
        source = self._cookies_source
        if source == "file" and not file_exists:
            source = "none"
        return {
            "source": source,
            "browser": self._cookies_browser,
            "profile": self._cookies_profile,
            "file_exists": file_exists,
            "file_size": file_size,
            "file_updated_at": file_updated_at,
        }

    def state(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "configured": self._configured,
            "downloads_root": str(self._downloads_root),
            "default_root": str(self.default_root),
            "tray_enabled": self._tray_enabled,
            "cookies": self.cookies_state(),
        }

    def apply_cookies(self, settings: Settings) -> None:
        """Mirror the active cookie configuration into runtime settings."""

        cookies = self.cookies_state()
        source = cookies["source"]
        if source == "browser":
            settings.cookies_from_browser = build_browser_token(
                cookies["browser"], cookies["profile"]
            )
            settings.cookies_file = None
        elif source == "file":
            settings.cookies_from_browser = None
            settings.cookies_file = self.cookies_file_path
        else:
            settings.cookies_from_browser = None
            settings.cookies_file = None

    def set_cookies(
        self,
        source: object,
        browser: object = None,
        profile: object = None,
        *,
        settings: Settings,
    ) -> dict[str, Any]:
        """Persist the global cookie source and apply it to runtime settings."""

        if not isinstance(source, str) or source not in COOKIE_SOURCES:
            raise DesktopError("Недопустимый источник cookies.", 400)
        browser_value = self._cookies_browser
        profile_value = self._cookies_profile
        if browser is not None:
            try:
                browser_value = normalize_browser(browser)
            except CookiesError as exc:
                raise DesktopError(exc.message, exc.status_code) from exc
        if profile is not None:
            try:
                profile_value = normalize_profile(profile)
            except CookiesError as exc:
                raise DesktopError(exc.message, exc.status_code) from exc
        if source == "file" and not self.cookies_file_path.is_file():
            raise DesktopError("Сначала загрузите файл cookies.txt.", 400)
        self._cookies_source = source
        self._cookies_browser = browser_value
        self._cookies_profile = profile_value
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки cookies.", 409) from exc
        self.apply_cookies(settings)
        return self.state()

    def import_cookies_file(self, data: bytes, *, settings: Settings) -> dict[str, Any]:
        """Validate and atomically store cookies.txt, activating file mode."""

        try:
            validate_cookie_file(data)
        except CookiesError as exc:
            raise DesktopError(exc.message, exc.status_code) from exc
        path = self.cookies_file_path
        temp_path: Path | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=".cookies-", dir=path.parent)
            temp_path = Path(temp_name)
            os.chmod(temp_path, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(temp_path, path)
            temp_path = None
            os.chmod(path, 0o600)
        except OSError as exc:
            raise DesktopError("Не удалось сохранить файл cookies.txt.", 409) from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        self._cookies_source = "file"
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки cookies.", 409) from exc
        self.apply_cookies(settings)
        return self.state()

    def delete_cookies_file(self, *, settings: Settings) -> dict[str, Any]:
        """Remove the imported cookies.txt and disable file mode."""

        try:
            self.cookies_file_path.unlink(missing_ok=True)
        except OSError as exc:
            raise DesktopError("Не удалось удалить файл cookies.txt.", 409) from exc
        if self._cookies_source == "file":
            self._cookies_source = "none"
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки cookies.", 409) from exc
        self.apply_cookies(settings)
        return self.state()

    def set_tray_enabled(self, enabled: bool) -> dict[str, Any]:
        """Persist whether closing the window hides it to the system tray."""

        self._tray_enabled = bool(enabled)
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки приложения.", 409) from exc
        return self.state()

    def ensure_root(self) -> Path:
        """Create and verify the configured downloads root."""

        try:
            self._downloads_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DesktopError("Не удалось создать папку загрузок.", 409) from exc
        if not self._downloads_root.is_dir():
            raise DesktopError("Папка загрузок не является папкой.", 400)
        try:
            resolved = self._downloads_root.resolve(strict=True)
        except OSError as exc:
            raise DesktopError("Папка загрузок недоступна.", 400) from exc
        if not Storage.is_writable_dir(resolved):
            raise DesktopError("Папка загрузок недоступна для записи.", 409)
        return resolved

    def complete_setup(self) -> dict[str, Any]:
        """Mark the first-run setup as finished."""

        self.ensure_root()
        self._configured = True
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки приложения.", 409) from exc
        return self.state()

    def _normalize_new_root(self, raw: object) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise DesktopError("Укажите папку загрузок.", 400)
        text = raw.strip()
        if "\x00" in text:
            raise DesktopError("Некорректный путь к папке.", 400)
        path = Path(text).expanduser()
        if not path.is_absolute():
            raise DesktopError("Путь к папке должен быть абсолютным.", 400)
        try:
            path = path.resolve(strict=False)
        except OSError as exc:
            raise DesktopError("Некорректный путь к папке.", 400) from exc
        if path == path.parent:
            raise DesktopError("Нельзя выбрать корень файловой системы.", 400)
        try:
            data_dir = self.app_data_dir.resolve(strict=False)
        except OSError:
            data_dir = self.app_data_dir
        if path == data_dir or path.is_relative_to(data_dir):
            raise DesktopError("Нельзя выбрать служебную папку приложения.", 400)
        return path

    def set_root(
        self,
        raw: object,
        *,
        storage: Storage,
        db: Database,
        settings: Settings,
    ) -> dict[str, Any]:
        """Change the downloads root, clearing locations but keeping history."""

        if db.list_active_jobs():
            raise DesktopError(
                "Нельзя сменить папку, пока есть активные загрузки. "
                "Дождитесь их завершения или отмените их.",
                409,
            )
        new_root = self._normalize_new_root(raw)
        try:
            storage.set_root(new_root)
        except PathError as exc:
            raise DesktopError(exc.message, exc.status_code) from exc
        db.clear_locations()
        settings.downloads_dir = new_root
        self._downloads_root = new_root
        self._configured = True
        try:
            storage.ensure_temp_root()
        except (PathError, OSError):
            pass
        try:
            self._save()
        except OSError as exc:
            raise DesktopError("Не удалось сохранить настройки приложения.", 409) from exc
        return self.state()
