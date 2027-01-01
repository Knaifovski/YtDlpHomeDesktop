"""Launch-at-login management for the packaged desktop application.

macOS uses a LaunchAgent plist in ``~/Library/LaunchAgents``; Windows uses the
``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` registry value. The
actual OS registration is the source of truth for the enabled state. Autostart
is only available in a frozen build: in development the interpreter path would
point into a virtual environment.
"""

from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Sequence

APP_LABEL = "com.ytdlphomedesktop"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "YtDlpHomeDesktop"
MINIMIZED_FLAG = "--minimized"


class AutostartError(Exception):
    """Expected autostart failure with an HTTP status and Russian message."""

    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def current_command() -> list[str] | None:
    """Return the command that launches the app minimized in the tray."""

    if not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable)
    return [str(executable), MINIMIZED_FLAG]


def _platform(platform_name: str | None = None) -> str:
    return platform_name if platform_name is not None else sys.platform


def supported(platform_name: str | None = None) -> bool:
    plat = _platform(platform_name)
    return current_command() is not None and (
        plat == "darwin" or plat.startswith("win")
    )


def launch_agent_path(home: Path | None = None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / f"{APP_LABEL}.plist"


def launch_agent_plist(command: Sequence[str]) -> bytes:
    payload = {
        "Label": APP_LABEL,
        "ProgramArguments": list(command),
        "RunAtLoad": True,
        "LimitLoadToSessionType": "Aqua",
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)


def windows_run_value(command: Sequence[str]) -> str:
    return subprocess.list2cmdline(list(command))


def is_enabled(platform_name: str | None = None, home: Path | None = None) -> bool:
    plat = _platform(platform_name)
    if plat == "darwin":
        return launch_agent_path(home).is_file()
    if plat.startswith("win"):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, RUN_VALUE)
            return True
        except OSError:
            return False
    return False


def enable(platform_name: str | None = None, home: Path | None = None) -> None:
    plat = _platform(platform_name)
    command = current_command()
    if command is None:
        raise AutostartError(
            "Автозапуск доступен только в собранном приложении."
        )
    if plat == "darwin":
        path = launch_agent_path(home)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(launch_agent_plist(command))
        except OSError as exc:
            raise AutostartError("Не удалось включить автозапуск.") from exc
        return
    if plat.startswith("win"):
        import winreg

        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(
                    key,
                    RUN_VALUE,
                    0,
                    winreg.REG_SZ,
                    windows_run_value(command),
                )
        except OSError as exc:
            raise AutostartError("Не удалось включить автозапуск.") from exc
        return
    raise AutostartError("Автозапуск не поддерживается на этой платформе.")


def disable(platform_name: str | None = None, home: Path | None = None) -> None:
    plat = _platform(platform_name)
    if plat == "darwin":
        try:
            launch_agent_path(home).unlink(missing_ok=True)
        except OSError as exc:
            raise AutostartError("Не удалось выключить автозапуск.") from exc
        return
    if plat.startswith("win"):
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, RUN_VALUE)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise AutostartError("Не удалось выключить автозапуск.") from exc
        return
    raise AutostartError("Автозапуск не поддерживается на этой платформе.")


def state(platform_name: str | None = None, home: Path | None = None) -> dict[str, bool]:
    return {
        "supported": supported(platform_name),
        "enabled": is_enabled(platform_name, home),
    }
