"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .images import MAX_IMAGE_BYTES

#: Video height limits accepted by the API. ``None`` means "maximum available".
ALLOWED_MAX_HEIGHTS: tuple[int, ...] = (360, 480, 720, 1080, 1440, 2160)

#: Reserved service directory inside the downloads root for temporary files.
TEMP_DIR_NAME = ".ytdlp-tmp"

#: Root breadcrumb label shown in the folder browser.
ROOT_LABEL = "Хранилище"

DEFAULT_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60


@dataclass(slots=True)
class Settings:
    """Runtime settings. Tests construct this directly; production loads env."""

    downloads_dir: Path = Path("/downloads")
    data_dir: Path = Path("/data")
    audio_quality: str = "192K"
    ytdlp_bin: str = "yt-dlp"
    ffmpeg_location: str | None = None
    cleanup_interval_seconds: float = DEFAULT_CLEANUP_INTERVAL_SECONDS
    progress_update_interval: float = 0.35
    max_image_bytes: int = MAX_IMAGE_BYTES
    cookies_from_browser: str | None = None
    cookies_file: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @classmethod
    def from_env(cls) -> "Settings":
        ffmpeg_location = (os.getenv("FFMPEG_LOCATION") or "").strip() or None
        cookies_from_browser = (
            os.getenv("YTDLP_COOKIES_FROM_BROWSER") or ""
        ).strip() or None
        cookies_file_raw = (os.getenv("YTDLP_COOKIES_FILE") or "").strip()
        return cls(
            downloads_dir=Path(os.getenv("DOWNLOADS_DIR", "/downloads")),
            data_dir=Path(os.getenv("DATA_DIR", "/data")),
            audio_quality=os.getenv("AUDIO_QUALITY", "192K") or "192K",
            ytdlp_bin=(os.getenv("YTDLP_BIN") or "").strip() or "yt-dlp",
            ffmpeg_location=ffmpeg_location,
            cookies_from_browser=cookies_from_browser,
            cookies_file=Path(cookies_file_raw) if cookies_file_raw else None,
        )
