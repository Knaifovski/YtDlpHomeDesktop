"""Validation and collision helpers for optional custom file names."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

NAME_MAX_CHARS = 120
NAME_MAX_BYTES = 200
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
MEDIA_EXTENSIONS = (
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".m4v",
    ".avi",
    ".flv",
    ".ts",
    ".3gp",
    ".mp3",
    ".m4a",
    ".opus",
    ".ogg",
    ".wav",
    ".aac",
)
DOWNLOAD_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "video": (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".ts", ".3gp"),
    "audio": (".mp3",),
}


class FilenameValidationError(Exception):
    """Expected filename validation error with a status code and Russian message."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def normalize_file_basename(
    value: str | None,
    *,
    strip_extensions: Iterable[str] = (),
    max_chars: int = NAME_MAX_CHARS,
    max_bytes: int = NAME_MAX_BYTES,
) -> str | None:
    """Validate an optional user-provided base name and strip known extensions."""

    if value is None:
        return None
    if not isinstance(value, str):
        raise FilenameValidationError("Имя файла должно быть строкой.")
    raw = value.strip()
    if not raw:
        return None
    if raw.startswith("."):
        raise FilenameValidationError("Имя файла не может начинаться с точки.")
    if "/" in raw or "\\" in raw:
        raise FilenameValidationError("Имя файла не должно содержать «/» или «\\».")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise FilenameValidationError("Имя файла содержит недопустимые символы.")

    base = raw
    lower = base.lower()
    for extension in strip_extensions:
        suffix = extension.lower()
        if suffix and lower.endswith(suffix):
            base = base[: -len(suffix)]
            break
    base = base.rstrip(" .")
    if not base:
        raise FilenameValidationError("Введите имя файла или оставьте поле пустым.")
    if base.startswith("."):
        raise FilenameValidationError("Имя файла не может начинаться с точки.")
    if len(base) > max_chars or len(base.encode("utf-8")) > max_bytes:
        raise FilenameValidationError("Имя файла слишком длинное (до 120 символов).")
    return base


def extensions_for_mode(mode: str) -> tuple[str, ...]:
    """Return plausible final extensions for a download mode."""

    return DOWNLOAD_EXTENSIONS.get(mode, ())


def find_conflicting_file(
    dest_dir: Path, base: str, extensions: Iterable[str]
) -> str | None:
    """Return the name of an existing file with the same base and an allowed ext."""

    wanted = {ext.lower() for ext in extensions}
    if not wanted:
        return None
    base_key = base.casefold()
    try:
        with os.scandir(dest_dir) as entries:
            for entry in entries:
                stem, ext = os.path.splitext(entry.name)
                if ext.lower() in wanted and stem.casefold() == base_key:
                    return entry.name
    except OSError:
        return None
    return None


def suggest_available_base(
    dest_dir: Path, base: str, extensions: Iterable[str]
) -> str:
    """Suggest the first free ``base-N`` variant for the destination folder."""

    extensions = tuple(extensions)
    for attempt in range(2, 1002):
        candidate = f"{base}-{attempt}"
        if find_conflicting_file(dest_dir, candidate, extensions) is None:
            return candidate
    return base
