"""Cookie settings helpers: browser tokens and Netscape cookie files."""

from __future__ import annotations

from pathlib import Path

COOKIE_SOURCES = ("none", "browser", "file")
SUPPORTED_BROWSERS = (
    "chrome",
    "chromium",
    "brave",
    "edge",
    "firefox",
    "safari",
    "opera",
    "vivaldi",
)
COOKIE_FILE_NAME = "cookies.txt"
COOKIE_FILE_MAX_BYTES = 2 * 1024 * 1024
PROFILE_MAX_CHARS = 120


class CookiesError(Exception):
    """Expected cookie configuration error with a status code and Russian message."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def normalize_browser(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CookiesError("Выберите браузер.")
    browser = value.strip().lower()
    if browser not in SUPPORTED_BROWSERS:
        raise CookiesError("Этот браузер не поддерживается.")
    return browser


def normalize_profile(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise CookiesError("Имя профиля должно быть строкой.")
    profile = value.strip()
    if not profile:
        return ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in profile):
        raise CookiesError("Имя профиля содержит недопустимые символы.")
    if ":" in profile:
        raise CookiesError("Имя профиля не должно содержать «:».")
    if len(profile) > PROFILE_MAX_CHARS:
        raise CookiesError("Имя профиля слишком длинное (до 120 символов).")
    return profile


def build_browser_token(browser: str, profile: str = "") -> str:
    """Return the value for yt-dlp's --cookies-from-browser option."""

    return f"{browser}:{profile}" if profile else browser


def _is_cookie_data_line(line: str) -> bool:
    if line.startswith("#HttpOnly_"):
        return len(line.split("\t")) >= 7
    return not line.startswith("#") and len(line.split("\t")) >= 7


def validate_cookie_file(data: bytes) -> None:
    """Check that bytes look like a Netscape cookies.txt export."""

    if not data:
        raise CookiesError("Файл cookies пуст.")
    if len(data) > COOKIE_FILE_MAX_BYTES:
        limit_mb = COOKIE_FILE_MAX_BYTES // (1024 * 1024)
        raise CookiesError(f"Файл cookies слишком большой (до {limit_mb} МБ).", 413)
    if b"\x00" in data:
        raise CookiesError("Файл не похож на cookies.txt (формат Netscape).")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    lines = [line for line in text.splitlines() if line.strip()]
    if not any(_is_cookie_data_line(line) for line in lines):
        raise CookiesError(
            "Файл не похож на cookies.txt (формат Netscape). "
            "Экспортируйте cookies расширением «Get cookies.txt LOCALLY»."
        )


def read_cookie_file(raw_path: object) -> bytes:
    """Read and validate a user-selected cookies.txt file."""

    if not isinstance(raw_path, str) or not raw_path.strip():
        raise CookiesError("Укажите путь к файлу cookies.txt.")
    text = raw_path.strip()
    if "\x00" in text:
        raise CookiesError("Некорректный путь к файлу.")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise CookiesError("Путь к файлу должен быть абсолютным.")
    try:
        if not path.is_file():
            raise CookiesError("Файл cookies.txt не найден.")
        if path.stat().st_size > COOKIE_FILE_MAX_BYTES:
            limit_mb = COOKIE_FILE_MAX_BYTES // (1024 * 1024)
            raise CookiesError(f"Файл cookies слишком большой (до {limit_mb} МБ).", 413)
        with path.open("rb") as handle:
            data = handle.read(COOKIE_FILE_MAX_BYTES + 1)
    except CookiesError:
        raise
    except OSError as exc:
        raise CookiesError("Не удалось прочитать файл cookies.txt.") from exc
    validate_cookie_file(data)
    return data
