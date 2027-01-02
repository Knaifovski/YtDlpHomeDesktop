from __future__ import annotations

import base64
import re
import shutil
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-payload"
JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-payload"
GIF = b"GIF89a" + b"fake-gif-payload"
WEBP = b"RIFF" + b"\x24\x00\x00\x00" + b"WEBP" + b"fake-webp-payload"

FORMATS = [
    (PNG, "image/png", "png"),
    (JPEG, "image/jpeg", "jpg"),
    (GIF, "image/gif", "gif"),
    (WEBP, "image/webp", "webp"),
]


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def create_location(client, name: str = "Фильмы", rel_path: str = "Видео/Фильмы") -> dict:
    response = client.post("/api/locations", json={"name": name, "rel_path": rel_path})
    assert response.status_code == 201, response.text
    return response.json()


def post_image(
    client,
    location_id: int,
    data: bytes,
    filename: str | None = None,
    *,
    raw=None,
    on_conflict: str | None = None,
):
    payload = {"location_id": location_id, "data_base64": b64(data) if raw is None else raw}
    if filename is not None:
        payload["filename"] = filename
    if on_conflict is not None:
        payload["on_conflict"] = on_conflict
    return client.post("/api/images", json=payload)


@pytest.mark.parametrize("data,mime,ext", FORMATS)
def test_save_supported_formats_with_auto_names(client, env, data, mime, ext):
    loc = create_location(client)
    response = post_image(client, loc["id"], data)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["mime"] == mime
    assert body["size"] == len(data)
    assert body["location_id"] == loc["id"]
    assert body["location_name"] == "Фильмы"
    assert body["rel_path"] == "Видео/Фильмы"
    assert re.fullmatch(
        rf"image-\d{{4}}-\d{{2}}-\d{{2}}_\d{{2}}-\d{{2}}-\d{{2}}(?:-\d+)?\.{ext}",
        body["filename"],
    ), body["filename"]
    assert body["output_file"] == f"Видео/Фильмы/{body['filename']}"
    saved = env.downloads / body["output_file"]
    assert saved.is_file()
    assert saved.read_bytes() == data


def test_auto_name_collision_adds_suffix(client, env):
    loc = create_location(client)
    first = post_image(client, loc["id"], PNG + b"-one").json()
    second = post_image(client, loc["id"], PNG + b"-two").json()
    assert first["filename"] != second["filename"]
    assert (env.downloads / first["output_file"]).read_bytes() == PNG + b"-one"
    assert (env.downloads / second["output_file"]).read_bytes() == PNG + b"-two"


def test_custom_filename_extension_and_collision(client, env):
    loc = create_location(client)
    first = post_image(client, loc["id"], PNG + b"-one", "Мой скриншот")
    assert first.status_code == 201
    assert first.json()["filename"] == "Мой скриншот.png"

    # Default conflict policy asks the client instead of overwriting.
    conflict = post_image(client, loc["id"], PNG + b"-two", "Мой скриншот.png")
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "file_exists"
    assert detail["existing"] == "Мой скриншот.png"
    assert detail["suggested"] == "Мой скриншот-2"
    assert detail["location_name"] == "Фильмы"
    assert (env.downloads / "Видео/Фильмы/Мой скриншот.png").read_bytes() == PNG + b"-one"

    second = post_image(
        client, loc["id"], PNG + b"-two", "Мой скриншот.png", on_conflict="rename"
    )
    assert second.status_code == 201
    assert second.json()["filename"] == "Мой скриншот-2.png"
    assert (env.downloads / "Видео/Фильмы/Мой скриншот.png").read_bytes() == PNG + b"-one"
    assert (env.downloads / "Видео/Фильмы/Мой скриншот-2.png").read_bytes() == PNG + b"-two"

    overwritten = post_image(
        client, loc["id"], PNG + b"-three", "Мой скриншот.png", on_conflict="overwrite"
    )
    assert overwritten.status_code == 201
    assert overwritten.json()["filename"] == "Мой скриншот.png"
    assert (env.downloads / "Видео/Фильмы/Мой скриншот.png").read_bytes() == PNG + b"-three"

    # Extension is chosen from the actual bytes, not from the typed name.
    jpg_name = post_image(client, loc["id"], PNG, "фото.JPG")
    assert jpg_name.status_code == 201
    assert jpg_name.json()["mime"] == "image/png"
    assert jpg_name.json()["filename"] == "фото.png"

    trailing = post_image(client, loc["id"], PNG, "  имя .  ")
    assert trailing.status_code == 201
    assert trailing.json()["filename"] == "имя.png"


@pytest.mark.parametrize(
    "filename",
    [".hidden", ".png", "a/b", "a\\b", "bad\x01name", "x" * 121, "名前" * 70],
)
def test_invalid_filenames_are_rejected(client, env, filename):
    loc = create_location(client)
    response = post_image(client, loc["id"], PNG, filename)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert list((env.downloads / "Видео" / "Фильмы").iterdir()) == []


@pytest.mark.parametrize(
    "raw,expected_status",
    [
        ("", 422),
        ("   ", 422),
        ("!!!not-base64!!!", 422),
        (b64(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"), 422),
        (b64(b"%PDF-1.7 not an image"), 422),
        (b64(b""), 422),
    ],
)
def test_invalid_payloads_are_rejected(client, env, raw, expected_status):
    loc = create_location(client)
    response = post_image(client, loc["id"], b"", raw=raw)
    assert response.status_code == expected_status
    assert isinstance(response.json()["detail"], str)
    assert list((env.downloads / "Видео" / "Фильмы").iterdir()) == []


def test_missing_location_and_removed_destination(client, env):
    missing = post_image(client, 999, PNG)
    assert missing.status_code == 404

    loc = create_location(client, "Музыка", "Музыка")
    shutil.rmtree(env.downloads / "Музыка")
    gone = post_image(client, loc["id"], PNG)
    assert gone.status_code == 409
    assert "Папка назначения недоступна" in gone.json()["detail"]


def test_size_limit_returns_413(env):
    settings = replace(env.settings, max_image_bytes=32)
    app = create_app(settings)
    with TestClient(app) as client:
        loc = create_location(client)
        too_big = PNG + b"x" * 25  # 8 + 12 + 25 = 45 bytes > 32
        response = post_image(client, loc["id"], too_big)
        assert response.status_code == 413
        assert "размер" in response.json()["detail"]
        assert list((env.downloads / "Видео" / "Фильмы").iterdir()) == []

        exact = b"\x89PNG\r\n\x1a\n" + b"x" * 24  # 32 bytes
        ok = post_image(client, loc["id"], exact)
        assert ok.status_code == 201
        assert ok.json()["size"] == 32


def test_images_are_not_jobs_and_leave_no_temp_files(client, env):
    loc = create_location(client)
    saved = post_image(client, loc["id"], PNG, "картинка")
    assert saved.status_code == 201
    listing = client.get("/api/downloads").json()
    assert listing["active"] == []
    assert listing["unresolved_errors"] == []
    assert listing["finished"] == []
    assert listing["finished_total"] == 0
    dest = env.downloads / "Видео" / "Фильмы"
    assert sorted(p.name for p in dest.iterdir()) == ["картинка.png"]
    assert not (env.downloads / ".ytdlp-tmp" / "1").exists()
