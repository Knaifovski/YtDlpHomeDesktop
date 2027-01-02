from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.downloader import (
    MARK_FILE,
    MARK_POSTPROCESS,
    MARK_PROGRESS,
    MARK_TITLE,
    OUTPUT_TEMPLATE,
    build_ytdlp_args,
    extract_error_detail,
    parse_file_marker,
    parse_postprocess_marker,
    parse_progress_marker,
    parse_title_marker,
)


def make_job(**overrides):
    job = {
        "url": "https://example.com/watch?v=abc",
        "mode": "video",
        "max_height": None,
    }
    job.update(overrides)
    return job


def test_build_args_video_maximum():
    settings = Settings()
    args = build_ytdlp_args(settings, make_job(), Path("/downloads/Фильмы"), Path("/downloads/.ytdlp-tmp/1"))

    assert args[0] == "yt-dlp"
    assert "--ignore-config" in args
    assert "--no-playlist" in args
    assert "--no-overwrites" in args
    assert "--no-simulate" in args
    # Explicitly no playlist-item limit (D-19).
    assert not any("playlist-items" in arg for arg in args)
    assert "--paths" in args
    assert "home:/downloads/Фильмы" in args
    assert "temp:/downloads/.ytdlp-tmp/1" in args
    assert "-o" in args
    assert OUTPUT_TEMPLATE in args
    assert args[-1] == "https://example.com/watch?v=abc"
    assert "--audio-format" not in args
    fmt_index = args.index("-f")
    assert args[fmt_index + 1] == "bv*+ba/b"
    sort_index = args.index("-S")
    assert args[sort_index + 1] == "res,fps,vcodec:h264,acodec:aac,ext:mp4:m4a"


def test_build_args_video_with_height_cap():
    args = build_ytdlp_args(Settings(), make_job(max_height=1080), Path("/d"), Path("/t"))
    fmt_index = args.index("-f")
    assert args[fmt_index + 1] == "bv*[height<=1080]+ba/b[height<=1080]"


def test_build_args_audio():
    settings = Settings(audio_quality="320K")
    args = build_ytdlp_args(settings, make_job(mode="audio"), Path("/d"), Path("/t"))
    assert "-x" in args
    assert "--audio-format" in args
    assert args[args.index("--audio-format") + 1] == "mp3"
    assert args[args.index("--audio-quality") + 1] == "320K"
    assert args[args.index("-f") + 1] == "ba/b"
    assert "-S" not in args
    assert "--no-playlist" in args


def test_build_args_ffmpeg_location():
    default_args = build_ytdlp_args(Settings(), make_job(), Path("/d"), Path("/t"))
    assert "--ffmpeg-location" not in default_args

    args = build_ytdlp_args(
        Settings(ffmpeg_location="/opt/ytdlp-home/vendor"), make_job(), Path("/d"), Path("/t")
    )
    index = args.index("--ffmpeg-location")
    assert args[index + 1] == "/opt/ytdlp-home/vendor"
    assert args[0] == "yt-dlp"


def test_build_args_cookies_from_browser():
    args = build_ytdlp_args(
        Settings(cookies_from_browser="chrome:Profile 1"),
        make_job(),
        Path("/d"),
        Path("/t"),
    )
    index = args.index("--cookies-from-browser")
    assert args[index + 1] == "chrome:Profile 1"
    assert "--cookies" not in args


def test_build_args_cookies_file():
    args = build_ytdlp_args(
        Settings(cookies_file=Path("/data/cookies.txt")),
        make_job(),
        Path("/d"),
        Path("/t"),
    )
    index = args.index("--cookies")
    assert args[index + 1] == "/data/cookies.txt"
    assert "--cookies-from-browser" not in args


def test_build_args_without_cookies_has_no_cookie_flags():
    args = build_ytdlp_args(Settings(), make_job(), Path("/d"), Path("/t"))
    assert "--cookies" not in args
    assert "--cookies-from-browser" not in args


def test_marker_templates_present():
    args = build_ytdlp_args(Settings(), make_job(), Path("/d"), Path("/t"))
    progress_templates = [args[i + 1] for i, arg in enumerate(args) if arg == "--progress-template"]
    assert any(t.startswith("download:" + MARK_PROGRESS) for t in progress_templates)
    assert any(t.startswith("postprocess:" + MARK_POSTPROCESS) for t in progress_templates)
    prints = [args[i + 1] for i, arg in enumerate(args) if arg == "--print"]
    assert any(p.startswith("before_dl:" + MARK_TITLE) for p in prints)
    assert any(p.startswith("after_move:" + MARK_FILE) for p in prints)


def test_parse_progress_marker():
    line = MARK_PROGRESS + "downloading|1024|2048|NA|512.5|9|Название | с трубой"
    parsed = parse_progress_marker(line)
    assert parsed == {
        "status": "downloading",
        "progress": 50.0,
        "speed": 512.5,
        "eta": 9.0,
        "title": "Название | с трубой",
    }


def test_parse_progress_marker_uses_estimate_and_unknown_total():
    estimate = parse_progress_marker(MARK_PROGRESS + "downloading|500|NA|1000|NA|NA|T")
    assert estimate["progress"] == 50.0
    assert estimate["speed"] is None and estimate["eta"] is None

    unknown = parse_progress_marker(MARK_PROGRESS + "downloading|500|NA|NA|NA|NA|T")
    assert unknown["progress"] is None

    finished = parse_progress_marker(MARK_PROGRESS + "finished|500|NA|NA|NA|NA|T")
    assert finished["progress"] == 100.0

    assert parse_progress_marker("обычная строка") is None
    assert parse_progress_marker(MARK_PROGRESS + "слишком|мало") is None


def test_parse_other_markers():
    assert parse_title_marker(MARK_TITLE + "Заголовок") == "Заголовок"
    assert parse_title_marker(MARK_TITLE + "NA") is None
    assert parse_file_marker(MARK_FILE + "/downloads/Видео/файл [id].mp4") == "/downloads/Видео/файл [id].mp4"
    assert parse_postprocess_marker(MARK_POSTPROCESS + "ExtractAudio|started") == (
        "ExtractAudio",
        "started",
    )
    assert parse_postprocess_marker("nope") is None


def test_extract_error_detail_hints():
    assert "Ссылка не поддерживается" in extract_error_detail(
        ["ERROR: Unsupported URL: https://example.com/x"]
    )
    assert "требует вход" in extract_error_detail(
        ["ERROR: [youtube] Sign in to confirm you're not a bot. Use --cookies"]
    )
    assert "Нет прав на запись" in extract_error_detail(
        ["ERROR: unable to create directory: Permission denied"]
    )
    assert "Недостаточно свободного места" in extract_error_detail(
        ["OSError: [Errno 28] No space left on device"]
    )
    assert "нет доступного формата" in extract_error_detail(
        ["ERROR: Requested format is not available. Use --list-formats"]
    )
    assert "Видео недоступно" in extract_error_detail(
        ["ERROR: [youtube] xyz: Video unavailable"]
    )
    cookie_error = extract_error_detail(
        ["ERROR: Failed to decrypt with DPAPI. See https://github.com/yt-dlp/yt-dlp/issues/10927"]
    )
    assert "Не удалось прочитать cookies из браузера" in cookie_error
    bad_cookie_file = extract_error_detail(
        ["ERROR: 'cookies.txt' does not look like a Netscape format cookies file"]
    )
    assert "не в формате Netscape" in bad_cookie_file
    sign_in = extract_error_detail(["ERROR: [youtube] Sign in to confirm your age"])
    assert "Включите cookies" in sign_in
    generic = extract_error_detail(["WARNING: something", "ERROR: Something else broke"])
    assert generic == "ERROR: Something else broke"
    assert extract_error_detail([MARK_PROGRESS + "downloading|1|2|NA|NA|NA|T"]) is None
    assert extract_error_detail([]) is None
