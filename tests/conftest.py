from __future__ import annotations

import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

FAKE_YTDLP_SOURCE = r'''#!__PYTHON__
import sys
import time
from pathlib import Path

args = sys.argv[1:]
home = None
temp = None
url = ""
i = 0
VALUE_OPTIONS = {"-o", "-f", "-S", "--audio-format", "--audio-quality", "--progress-template", "--print", "-P", "--cookies", "--cookies-from-browser"}
while i < len(args):
    arg = args[i]
    if arg == "--paths" and i + 1 < len(args):
        value = args[i + 1]
        i += 2
        if value.startswith("home:"):
            home = value[5:]
        elif value.startswith("temp:"):
            temp = value[5:]
        continue
    if arg in VALUE_OPTIONS and i + 1 < len(args):
        i += 2
        continue
    if arg.startswith("-"):
        i += 1
        continue
    url = arg
    i += 1

mode = "audio" if "--audio-format" in args else "video"
home_path = Path(home)
temp_path = Path(temp)


def emit(line: str) -> None:
    print(line, flush=True)


if "/fail" in url:
    emit("ERROR: [generic] Video unavailable: fake failure")
    sys.exit(1)

if "/slow" in url:
    title = "Медленная загрузка"
    (temp_path / "slow.part").write_bytes(b"x" * 1024)
    emit("@YTDLP_TITLE@" + title)
    emit("@YTDLP_PROGRESS@downloading|512|1024|NA|128.0|8|" + title)
    time.sleep(60)
    sys.exit(0)

ext = "mp3" if mode == "audio" else "mp4"

if "/exists" in url:
    title = "Уже существует"
    final = home_path / f"{title} [exists].{ext}"
    emit("@YTDLP_TITLE@" + title)
    emit("@YTDLP_FILE@" + str(final))
    sys.exit(0)

title = "Тестовое видео"
final = home_path / f"{title} [fake123].{ext}"

emit("@YTDLP_TITLE@" + title)
emit("@YTDLP_PROGRESS@downloading|1024|2048|NA|512.0|2|" + title)
emit("@YTDLP_PROGRESS@downloading|2048|2048|NA|1024.0|0|" + title)

if mode == "audio":
    (temp_path / "audio.part").write_bytes(b"a" * 16)
    final.write_bytes(b"fake mp3 data")
    emit("@YTDLP_PROGRESS@finished|2048|2048|NA|NA|NA|" + title)
    emit("@YTDLP_PP@ExtractAudio|started")
    emit("@YTDLP_PP@ExtractAudio|finished")
    emit("@YTDLP_PP@MoveFiles|started")
    emit("@YTDLP_PP@MoveFiles|finished")
else:
    final.write_bytes(b"fake mp4 data")
    emit("@YTDLP_PROGRESS@finished|2048|2048|NA|NA|NA|" + title)

emit("@YTDLP_FILE@" + str(final))
'''


@pytest.fixture
def fake_ytdlp(tmp_path: Path) -> Path:
    script = tmp_path / "fake-ytdlp"
    script.write_text(
        FAKE_YTDLP_SOURCE.replace("__PYTHON__", sys.executable), encoding="utf-8"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return script


@pytest.fixture
def env(tmp_path: Path, fake_ytdlp: Path) -> SimpleNamespace:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "Видео" / "Фильмы").mkdir(parents=True)
    (downloads / "Музыка").mkdir()
    (downloads / "файл.txt").write_text("not a dir", encoding="utf-8")
    settings = Settings(
        downloads_dir=downloads,
        data_dir=tmp_path / "data",
        ytdlp_bin=str(fake_ytdlp),
        cleanup_interval_seconds=3600,
        progress_update_interval=0.0,
    )
    return SimpleNamespace(
        settings=settings,
        downloads=downloads,
        data_dir=tmp_path / "data",
        fake_bin=fake_ytdlp,
        tmp_path=tmp_path,
    )


@pytest.fixture
def app(env: SimpleNamespace):
    return create_app(env.settings)


@pytest.fixture
def client(app, env: SimpleNamespace):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def wait_until():
    def _wait(predicate, timeout: float = 8.0, interval: float = 0.04):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = predicate()
            if last:
                return last
            time.sleep(interval)
        raise AssertionError(f"Condition not met within {timeout}s (last={last!r})")

    return _wait
