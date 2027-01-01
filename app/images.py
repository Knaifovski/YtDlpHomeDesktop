"""Validation and naming helpers for images pasted from the clipboard."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime

MAX_IMAGE_BYTES = 50 * 1024 * 1024
IMAGE_NAME_MAX_CHARS = 120
IMAGE_NAME_MAX_BYTES = 200
ALLOWED_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif")


class ImageValidationError(Exception):
    """Expected image validation error with a status code and Russian message."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sniff_image(data: bytes) -> tuple[str, str] | None:
    """Return (mime, extension) by magic bytes for supported raster formats."""

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def _limit_label(max_bytes: int) -> str:
    if max_bytes % (1024 * 1024) == 0:
        return f"{max_bytes // (1024 * 1024)} МБ"
    return f"{max_bytes} байт"


def too_large_message(max_bytes: int) -> str:
    return f"Картинка больше допустимого размера ({_limit_label(max_bytes)})."


def decode_image_payload(
    data_base64: str, max_bytes: int = MAX_IMAGE_BYTES
) -> tuple[bytes, str, str]:
    """Decode and validate base64 image data; return (bytes, mime, extension)."""

    if not isinstance(data_base64, str):
        raise ImageValidationError("Некорректные данные картинки.")
    cleaned = "".join(data_base64.split())
    if not cleaned:
        raise ImageValidationError("Пустые данные картинки.")
    max_encoded_len = ((max_bytes + 2) // 3) * 4 + 4
    if len(cleaned) > max_encoded_len:
        raise ImageValidationError(too_large_message(max_bytes), 413)
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageValidationError("Некорректные данные картинки (base64).") from exc
    if not raw:
        raise ImageValidationError("Пустые данные картинки.")
    if len(raw) > max_bytes:
        raise ImageValidationError(too_large_message(max_bytes), 413)
    kind = sniff_image(raw)
    if kind is None:
        raise ImageValidationError(
            "Формат картинки не поддерживается. Допустимы PNG, JPEG, WebP и GIF."
        )
    return raw, kind[0], kind[1]


def auto_image_basename(now: datetime | None = None) -> str:
    """Return an automatic file name without extension."""

    moment = now or datetime.now()
    return moment.strftime("image-%Y-%m-%d_%H-%M-%S")


def normalize_image_basename(filename: str | None) -> str | None:
    """Validate an optional user-provided base name and strip a known extension."""

    if filename is None:
        return None
    if not isinstance(filename, str):
        raise ImageValidationError("Имя файла должно быть строкой.")
    raw = filename.strip()
    if not raw:
        return None
    if raw.startswith("."):
        raise ImageValidationError("Имя файла не может начинаться с точки.")
    if "/" in raw or "\\" in raw:
        raise ImageValidationError("Имя файла не должно содержать «/» или «\\».")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ImageValidationError("Имя файла содержит недопустимые символы.")

    base = raw
    lower = base.lower()
    for extension in ALLOWED_IMAGE_EXTENSIONS:
        if lower.endswith(extension):
            base = base[: -len(extension)]
            break
    base = base.rstrip(" .")
    if not base:
        raise ImageValidationError(
            "Введите имя файла или оставьте поле пустым для автоимени."
        )
    if base.startswith("."):
        raise ImageValidationError("Имя файла не может начинаться с точки.")
    if (
        len(base) > IMAGE_NAME_MAX_CHARS
        or len(base.encode("utf-8")) > IMAGE_NAME_MAX_BYTES
    ):
        raise ImageValidationError("Имя файла слишком длинное (до 120 символов).")
    return base
