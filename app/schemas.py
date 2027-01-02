"""Pydantic schemas for the HTTP API."""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import ALLOWED_MAX_HEIGHTS

_NAME_MAX_LENGTH = 60
_CONFLICT_POLICIES = ("fail", "overwrite", "rename")


def _validate_on_conflict(value: object) -> str:
    if not isinstance(value, str) or value not in _CONFLICT_POLICIES:
        raise ValueError("Способ разрешения конфликта: fail, overwrite или rename.")
    return value


def _validate_location_name(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Название должно быть строкой.")
    name = value.strip()
    if not name:
        raise ValueError("Название не может быть пустым.")
    if len(name) > _NAME_MAX_LENGTH:
        raise ValueError(f"Название не должно превышать {_NAME_MAX_LENGTH} символов.")
    return name


def _validate_url(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Ссылка должна быть строкой.")
    url = value.strip()
    if not url:
        raise ValueError("Вставьте ссылку.")
    if any(ch.isspace() for ch in url):
        raise ValueError("Ссылка не должна содержать пробелы.")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise ValueError("Некорректная ссылка.") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("Ссылка должна начинаться с http:// или https://.")
    return url


class LocationCreate(BaseModel):
    name: str
    rel_path: str = ""

    _validate_name = field_validator("name", mode="before")(_validate_location_name)


class LocationUpdate(BaseModel):
    name: str
    rel_path: str = ""

    _validate_name = field_validator("name", mode="before")(_validate_location_name)


class LocationOut(BaseModel):
    id: int
    name: str
    rel_path: str
    created_at: str
    updated_at: str


class MkdirRequest(BaseModel):
    path: str = ""
    name: str


class FsBreadcrumb(BaseModel):
    name: str
    path: str


class FsDir(BaseModel):
    name: str
    path: str


class FsResponse(BaseModel):
    path: str
    parent: str | None
    breadcrumbs: list[FsBreadcrumb]
    dirs: list[FsDir]
    writable: bool


class DownloadCreate(BaseModel):
    url: str
    mode: str = "video"
    location_id: int
    max_height: int | None = None
    filename: str | None = None
    on_conflict: str = "fail"

    _validate_url = field_validator("url", mode="before")(_validate_url)
    _validate_conflict = field_validator("on_conflict", mode="before")(_validate_on_conflict)

    @field_validator("mode", mode="before")
    @classmethod
    def validate_mode(cls, value: object) -> str:
        if not isinstance(value, str) or value not in ("video", "audio"):
            raise ValueError("Формат должен быть «video» или «audio».")
        return value

    @field_validator("max_height")
    @classmethod
    def validate_max_height(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if value not in ALLOWED_MAX_HEIGHTS:
            allowed = ", ".join(str(v) for v in ALLOWED_MAX_HEIGHTS)
            raise ValueError(
                f"Недопустимое разрешение. Допустимо: «Максимальное» или {allowed}."
            )
        return value

    @model_validator(mode="after")
    def validate_audio_height(self) -> "DownloadCreate":
        if self.mode == "audio" and self.max_height is not None:
            raise ValueError("Для аудио разрешение не задаётся.")
        return self


class DownloadOut(BaseModel):
    id: int
    url: str
    mode: str
    max_height: int | None
    location_id: int | None
    location_name: str
    rel_path: str
    status: str
    progress: float | None
    speed: float | None
    eta: float | None
    title: str | None
    error: str | None
    output_file: str | None
    already_existed: bool
    custom_filename: str | None = None
    created_at: str
    started_at: str | None
    finished_at: str | None


class DownloadListOut(BaseModel):
    active: list[DownloadOut]
    unresolved_errors: list[DownloadOut] = Field(default_factory=list)
    finished: list[DownloadOut]
    finished_total: int
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class DesktopRootUpdate(BaseModel):
    path: str


class DesktopTrayUpdate(BaseModel):
    enabled: bool


class DesktopAutostartUpdate(BaseModel):
    enabled: bool


class DesktopCookiesUpdate(BaseModel):
    source: str
    browser: str | None = None
    profile: str | None = None


class DesktopCookiesFileImport(BaseModel):
    path: str


class ImageCreate(BaseModel):
    location_id: int
    data_base64: str
    filename: str | None = None
    on_conflict: str = "fail"

    _validate_conflict = field_validator("on_conflict", mode="before")(_validate_on_conflict)

    @field_validator("data_base64", mode="before")
    @classmethod
    def validate_data_base64(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Некорректные данные картинки.")
        cleaned = "".join(value.split())
        if not cleaned:
            raise ValueError("Пустые данные картинки.")
        return cleaned


class ImageOut(BaseModel):
    output_file: str
    filename: str
    size: int
    mime: str
    location_id: int
    location_name: str
    rel_path: str
