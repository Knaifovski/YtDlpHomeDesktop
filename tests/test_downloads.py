from __future__ import annotations

import shutil

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import utc_now
from app.downloader import INTERRUPTED_MESSAGE
from app.main import create_app


def create_location(client, name: str = "Фильмы", rel_path: str = "Видео/Фильмы") -> dict:
    response = client.post("/api/locations", json={"name": name, "rel_path": rel_path})
    assert response.status_code == 201, response.text
    return response.json()


def enqueue(
    client,
    location_id: int,
    url: str = "https://example.com/ok",
    *,
    mode: str = "video",
    max_height: int | None = None,
    filename: str | None = None,
    on_conflict: str | None = None,
) -> dict:
    payload = {"url": url, "mode": mode, "location_id": location_id}
    if max_height is not None:
        payload["max_height"] = max_height
    if filename is not None:
        payload["filename"] = filename
    if on_conflict is not None:
        payload["on_conflict"] = on_conflict
    response = client.post("/api/downloads", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def get_job(client, job_id: int) -> dict | None:
    data = client.get("/api/downloads", params={"limit": 200, "offset": 0}).json()
    for group in ("active", "finished"):
        for job in data[group]:
            if job["id"] == job_id:
                return job
    return None


def wait_job(client, wait_until, job_id: int, statuses: set[str]) -> dict:
    def check():
        job = get_job(client, job_id)
        if job and job["status"] in statuses:
            return job
        return None

    return wait_until(check)


# ---------------------------------------------------------------------------
# API validation
# ---------------------------------------------------------------------------
def test_download_validation_errors_do_not_create_jobs(client, env):
    loc = create_location(client)

    invalid_payloads = [
        ({"url": "", "mode": "video", "location_id": loc["id"]}, 422),
        ({"url": "ftp://example.com/x", "mode": "video", "location_id": loc["id"]}, 422),
        ({"url": "javascript:alert(1)", "mode": "video", "location_id": loc["id"]}, 422),
        ({"url": "not a url", "mode": "video", "location_id": loc["id"]}, 422),
        ({"url": "https://example.com/v", "mode": "photo", "location_id": loc["id"]}, 422),
        (
            {"url": "https://example.com/v", "mode": "video", "location_id": loc["id"], "max_height": 12345},
            422,
        ),
        (
            {"url": "https://example.com/v", "mode": "audio", "location_id": loc["id"], "max_height": 1080},
            422,
        ),
        ({"url": "https://example.com/v", "mode": "video", "location_id": 999}, 404),
    ]
    for payload, expected_status in invalid_payloads:
        response = client.post("/api/downloads", json=payload)
        assert response.status_code == expected_status, (payload, response.text)
        assert isinstance(response.json()["detail"], str)

    # Destination disappeared after the location was created.
    other = create_location(client, "Музыка", "Музыка")
    shutil.rmtree(env.downloads / "Музыка")
    missing_dest = client.post(
        "/api/downloads",
        json={"url": "https://example.com/v", "mode": "video", "location_id": other["id"]},
    )
    assert missing_dest.status_code == 409
    assert "Папка назначения недоступна" in missing_dest.json()["detail"]

    data = client.get("/api/downloads").json()
    assert data["active"] == []
    assert data["finished"] == []
    assert data["finished_total"] == 0


def test_download_defaults_and_audio_max_height(client, wait_until):
    loc = create_location(client)
    video_job = enqueue(client, loc["id"], "https://example.com/ok")
    assert video_job["max_height"] is None
    assert video_job["mode"] == "video"
    assert video_job["location_name"] == "Фильмы"
    assert video_job["rel_path"] == "Видео/Фильмы"
    assert video_job["status"] == "queued"
    wait_job(client, wait_until, video_job["id"], {"done"})

    audio_job = enqueue(client, loc["id"], "https://example.com/audio", mode="audio")
    assert audio_job["max_height"] is None
    assert audio_job["mode"] == "audio"
    done = wait_job(client, wait_until, audio_job["id"], {"done"})
    assert done["output_file"].endswith(".mp3")


# ---------------------------------------------------------------------------
# Happy paths and result fields
# ---------------------------------------------------------------------------
def test_video_download_success(client, env, wait_until):
    loc = create_location(client)
    job = enqueue(client, loc["id"], "https://example.com/ok", max_height=1080)
    assert job["max_height"] == 1080

    done = wait_job(client, wait_until, job["id"], {"done"})
    assert done["progress"] == 100.0
    assert done["title"] == "Тестовое видео"
    assert done["output_file"] == "Видео/Фильмы/Тестовое видео [fake123].mp4"
    assert done["already_existed"] is False
    assert done["error"] is None
    assert done["started_at"] and done["finished_at"]
    final = env.downloads / done["output_file"]
    assert final.is_file()
    assert final.read_bytes() == b"fake mp4 data"
    assert not (env.downloads / ".ytdlp-tmp" / str(job["id"])).exists()
    listed = client.get("/api/downloads").json()
    assert listed["active"] == []
    assert listed["finished_total"] == 1
    assert listed["finished"][0]["id"] == job["id"]


def test_existing_file_is_not_overwritten_and_is_marked(client, env, wait_until):
    loc = create_location(client)
    existing = env.downloads / "Видео" / "Фильмы" / "Уже существует [exists].mp4"
    existing.write_bytes(b"old data")

    job = enqueue(client, loc["id"], "https://example.com/exists")
    done = wait_job(client, wait_until, job["id"], {"done"})
    assert done["already_existed"] is True
    assert done["output_file"] == "Видео/Фильмы/Уже существует [exists].mp4"
    assert existing.read_bytes() == b"old data"
    assert not (env.downloads / ".ytdlp-tmp" / str(job["id"])).exists()


def test_audio_download_success(client, env, wait_until):
    loc = create_location(client)
    job = enqueue(client, loc["id"], "https://example.com/audio", mode="audio")
    done = wait_job(client, wait_until, job["id"], {"done"})
    assert done["output_file"] == "Видео/Фильмы/Тестовое видео [fake123].mp3"
    assert (env.downloads / done["output_file"]).read_bytes() == b"fake mp3 data"
    assert done["already_existed"] is False
    assert not (env.downloads / ".ytdlp-tmp" / str(job["id"])).exists()


def test_failed_download_reports_hint_and_cleans_temp(client, env, wait_until):
    loc = create_location(client)
    job = enqueue(client, loc["id"], "https://example.com/fail")
    failed = wait_job(client, wait_until, job["id"], {"error"})
    assert "Видео недоступно" in failed["error"]
    assert "fake failure" in failed["error"]
    assert failed["output_file"] is None
    assert failed["progress"] is None
    assert not (env.downloads / ".ytdlp-tmp" / str(job["id"])).exists()
    assert list((env.downloads / "Видео" / "Фильмы").iterdir()) == []


# ---------------------------------------------------------------------------
# Optional custom file name and conflict resolution
# ---------------------------------------------------------------------------
def test_custom_filename_success_for_video_and_audio(client, env, wait_until):
    loc = create_location(client)
    video = enqueue(client, loc["id"], filename="Отпуск.MP4")
    assert video["custom_filename"] == "Отпуск"
    done = wait_job(client, wait_until, video["id"], {"done"})
    assert done["output_file"] == "Видео/Фильмы/Отпуск.mp4"
    assert done["already_existed"] is False
    assert (env.downloads / done["output_file"]).read_bytes() == b"fake mp4 data"
    assert not (env.downloads / "Видео/Фильмы/Тестовое видео [fake123].mp4").exists()

    audio = enqueue(client, loc["id"], "https://example.com/audio", mode="audio", filename="Песня")
    assert audio["custom_filename"] == "Песня"
    audio_done = wait_job(client, wait_until, audio["id"], {"done"})
    assert audio_done["output_file"] == "Видео/Фильмы/Песня.mp3"
    assert (env.downloads / audio_done["output_file"]).read_bytes() == b"fake mp3 data"


def test_filename_conflict_returns_409_and_supports_rename_and_overwrite(
    client, env, wait_until
):
    loc = create_location(client)
    dest = env.downloads / "Видео" / "Фильмы"
    existing = dest / "Отпуск.mp4"
    existing.write_bytes(b"old data")

    conflict = client.post(
        "/api/downloads",
        json={"url": "https://example.com/ok", "mode": "video", "location_id": loc["id"], "filename": "Отпуск"},
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "file_exists"
    assert detail["existing"] == "Отпуск.mp4"
    assert detail["suggested"] == "Отпуск-2"
    assert detail["location_name"] == "Фильмы"
    assert client.get("/api/downloads").json()["finished_total"] == 0

    renamed = enqueue(client, loc["id"], filename="Отпуск", on_conflict="rename")
    renamed_done = wait_job(client, wait_until, renamed["id"], {"done"})
    assert renamed_done["output_file"] == "Видео/Фильмы/Отпуск-2.mp4"
    assert existing.read_bytes() == b"old data"
    assert (dest / "Отпуск-2.mp4").read_bytes() == b"fake mp4 data"

    # Suggest skips occupied suffixes too.
    conflict_again = client.post(
        "/api/downloads",
        json={"url": "https://example.com/ok", "mode": "video", "location_id": loc["id"], "filename": "Отпуск"},
    )
    assert conflict_again.status_code == 409
    assert conflict_again.json()["detail"]["suggested"] == "Отпуск-3"

    overwritten = enqueue(client, loc["id"], filename="Отпуск", on_conflict="overwrite")
    overwrite_done = wait_job(client, wait_until, overwritten["id"], {"done"})
    assert overwrite_done["output_file"] == "Видео/Фильмы/Отпуск.mp4"
    assert overwrite_done["already_existed"] is False
    assert existing.read_bytes() == b"fake mp4 data"
    assert (dest / "Отпуск-2.mp4").read_bytes() == b"fake mp4 data"

    # Audio conflicts are matched against its final extension.
    (dest / "Песня.mp3").write_bytes(b"old mp3")
    audio_conflict = client.post(
        "/api/downloads",
        json={
            "url": "https://example.com/audio",
            "mode": "audio",
            "location_id": loc["id"],
            "filename": "Песня",
        },
    )
    assert audio_conflict.status_code == 409
    assert audio_conflict.json()["detail"]["existing"] == "Песня.mp3"

    # Unrelated extensions for the mode do not count as a conflict.
    (dest / "Заметка.txt").write_text("keep", encoding="utf-8")
    unrelated = enqueue(client, loc["id"], filename="Заметка")
    unrelated_done = wait_job(client, wait_until, unrelated["id"], {"done"})
    assert unrelated_done["output_file"] == "Видео/Фильмы/Заметка.mp4"
    assert (dest / "Заметка.txt").read_text(encoding="utf-8") == "keep"


def test_overwrite_failed_download_keeps_existing_file(client, env, wait_until):
    loc = create_location(client)
    existing = env.downloads / "Видео" / "Фильмы" / "Отпуск.mp4"
    existing.write_bytes(b"old data")

    job = enqueue(
        client,
        loc["id"],
        "https://example.com/fail",
        filename="Отпуск",
        on_conflict="overwrite",
    )
    failed = wait_job(client, wait_until, job["id"], {"error"})
    assert failed["output_file"] is None
    assert existing.read_bytes() == b"old data"


def test_retry_preserves_custom_filename_and_policy(client, env, app, wait_until):
    loc = create_location(client)
    (env.downloads / "Видео" / "Фильмы" / "Отпуск.mp4").write_bytes(b"old data")
    job = enqueue(
        client,
        loc["id"],
        "https://example.com/fail",
        filename="Отпуск",
        on_conflict="overwrite",
    )
    wait_job(client, wait_until, job["id"], {"error"})

    retried = client.post(f"/api/downloads/{job['id']}/retry")
    assert retried.status_code == 201
    body = retried.json()
    assert body["custom_filename"] == "Отпуск"
    stored = app.state.db.get_job(body["id"])
    assert stored["conflict_policy"] == "overwrite"
    wait_job(client, wait_until, body["id"], {"error"})


def test_invalid_download_filenames_are_rejected(client, env):
    loc = create_location(client)
    for filename in [".hidden", "a/b", "a\\b", "bad\x01name", "x" * 121, "名前" * 70]:
        response = client.post(
            "/api/downloads",
            json={
                "url": "https://example.com/ok",
                "mode": "video",
                "location_id": loc["id"],
                "filename": filename,
            },
        )
        assert response.status_code == 422, (filename, response.text)
        assert isinstance(response.json()["detail"], str)
    bad_policy = client.post(
        "/api/downloads",
        json={
            "url": "https://example.com/ok",
            "mode": "video",
            "location_id": loc["id"],
            "filename": "Имя",
            "on_conflict": "delete",
        },
    )
    assert bad_policy.status_code == 422
    assert client.get("/api/downloads").json()["finished_total"] == 0


# ---------------------------------------------------------------------------
# Cancel / retry / queue
# ---------------------------------------------------------------------------
def test_cancel_active_and_queued_retry_flow(client, env, wait_until):
    loc = create_location(client)
    slow = enqueue(client, loc["id"], "https://example.com/slow", max_height=1080)
    partial = env.downloads / ".ytdlp-tmp" / str(slow["id"]) / "slow.part"
    wait_until(lambda: partial.exists())
    wait_job(client, wait_until, slow["id"], {"downloading"})

    queued = enqueue(client, loc["id"], "https://example.com/ok", max_height=720)
    cancelled = client.post(f"/api/downloads/{queued['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    retried = client.post(f"/api/downloads/{queued['id']}/retry")
    assert retried.status_code == 201
    retry_job = retried.json()
    assert retry_job["id"] != queued["id"]
    assert retry_job["url"] == queued["url"]
    assert retry_job["mode"] == "video"
    assert retry_job["max_height"] == 720
    assert retry_job["location_name"] == "Фильмы"
    assert retry_job["rel_path"] == "Видео/Фильмы"

    active_cancel = client.post(f"/api/downloads/{slow['id']}/cancel")
    assert active_cancel.status_code == 200
    slow_done = wait_job(client, wait_until, slow["id"], {"cancelled"})
    assert slow_done["output_file"] is None
    assert not (env.downloads / ".ytdlp-tmp" / str(slow["id"])).exists()
    assert not any(p.name.startswith("Медленная загрузка") for p in (env.downloads / "Видео" / "Фильмы").iterdir())

    retry_done = wait_job(client, wait_until, retry_job["id"], {"done"})
    assert retry_done["output_file"].endswith(".mp4")
    assert not (env.downloads / ".ytdlp-tmp" / str(retry_job["id"])).exists()
    assert client.get("/api/downloads").json()["active"] == []

    # Finished jobs cannot be cancelled or retried.
    assert client.post(f"/api/downloads/{retry_job['id']}/cancel").status_code == 409
    assert client.post(f"/api/downloads/{retry_job['id']}/retry").status_code == 409
    assert client.post("/api/downloads/99999/cancel").status_code == 404
    assert client.post("/api/downloads/99999/retry").status_code == 404


def test_destination_removed_at_start_marks_job_error(client, env, wait_until):
    loc_a = create_location(client, "Фильмы", "Видео/Фильмы")
    loc_b = create_location(client, "Музыка", "Музыка")

    slow = enqueue(client, loc_a["id"], "https://example.com/slow")
    partial = env.downloads / ".ytdlp-tmp" / str(slow["id"]) / "slow.part"
    wait_until(lambda: partial.exists())

    job_b = enqueue(client, loc_b["id"], "https://example.com/ok")
    shutil.rmtree(env.downloads / "Музыка")
    assert client.post(f"/api/downloads/{slow['id']}/cancel").status_code == 200

    failed = wait_job(client, wait_until, job_b["id"], {"error"})
    assert "Папка назначения недоступна" in failed["error"]
    assert not (env.downloads / ".ytdlp-tmp" / str(job_b["id"])).exists()
    assert not (env.downloads / ".ytdlp-tmp" / str(slow["id"])).exists()


def test_retry_requires_existing_writable_destination(client, env, wait_until):
    loc = create_location(client, "Музыка", "Музыка")
    job = enqueue(client, loc["id"], "https://example.com/fail")
    wait_job(client, wait_until, job["id"], {"error"})
    shutil.rmtree(env.downloads / "Музыка")

    retry = client.post(f"/api/downloads/{job['id']}/retry")
    assert retry.status_code == 409
    assert "Папка назначения недоступна" in retry.json()["detail"]
    assert client.get("/api/downloads").json()["finished_total"] == 1


def test_location_delete_keeps_job_snapshot(client, wait_until):
    loc = create_location(client)
    job = enqueue(client, loc["id"], "https://example.com/fail")
    wait_job(client, wait_until, job["id"], {"error"})

    assert client.delete(f"/api/locations/{loc['id']}").status_code == 204
    stored = get_job(client, job["id"])
    assert stored["location_id"] is None
    assert stored["location_name"] == "Фильмы"
    assert stored["rel_path"] == "Видео/Фильмы"


# ---------------------------------------------------------------------------
# History pagination (unlimited storage)
# ---------------------------------------------------------------------------
def test_history_pagination_and_no_pruning(client, app):
    loc = create_location(client)
    db = app.state.db
    created_ids: list[int] = []
    for index in range(55):
        job = db.create_job(
            url=f"https://example.com/n{index}",
            mode="video",
            max_height=None,
            location_id=loc["id"],
            location_name=loc["name"],
            rel_path=loc["rel_path"],
        )
        db.update_job(
            job["id"],
            status="done",
            progress=100.0,
            output_file=f"Видео/Фильмы/file-{index}.mp4",
            finished_at=f"2027-01-01T00:00:{index:02d}+00:00",
        )
        created_ids.append(job["id"])

    first = client.get("/api/downloads").json()
    assert first["active"] == []
    assert first["finished_total"] == 55
    assert len(first["finished"]) == 50
    assert first["limit"] == 50
    assert first["offset"] == 0
    assert [j["id"] for j in first["finished"]] == list(reversed(created_ids))[:50]

    second = client.get("/api/downloads", params={"limit": 50, "offset": 50}).json()
    assert second["finished_total"] == 55
    assert [j["id"] for j in second["finished"]] == list(reversed(created_ids))[50:]
    assert len(second["finished"]) == 5

    too_large = client.get("/api/downloads", params={"limit": 201})
    assert too_large.status_code == 422
    assert isinstance(too_large.json()["detail"], str)
    negative = client.get("/api/downloads", params={"offset": -1})
    assert negative.status_code == 422

    # No automatic history pruning happened.
    assert db.count_finished_jobs() == 55
    assert get_job(client, created_ids[0])["id"] == created_ids[0]


# ---------------------------------------------------------------------------
# Restart recovery and daily cleanup
# ---------------------------------------------------------------------------
def test_restart_marks_active_jobs_error_and_processes_queued(app, env, wait_until):
    db = app.state.db
    storage = app.state.storage
    db.init()
    storage.ensure_root()
    loc = db.create_location("Фильмы", "Видео/Фильмы")

    active = db.create_job(
        url="https://example.com/interrupted",
        mode="video",
        max_height=None,
        location_id=loc["id"],
        location_name=loc["name"],
        rel_path=loc["rel_path"],
    )
    db.update_job(active["id"], status="downloading", started_at=utc_now())
    temp_dir = storage.prepare_job_temp(active["id"])
    (temp_dir / "interrupted.part").write_text("partial", encoding="utf-8")
    orphan = storage.temp_root / "999"
    orphan.mkdir()
    (orphan / "old.part").write_text("old", encoding="utf-8")

    queued = db.create_job(
        url="https://example.com/after-restart",
        mode="video",
        max_height=1080,
        location_id=loc["id"],
        location_name=loc["name"],
        rel_path=loc["rel_path"],
    )

    with TestClient(app) as client:
        interrupted = wait_job(client, wait_until, active["id"], {"error"})
        assert interrupted["error"] == INTERRUPTED_MESSAGE
        assert interrupted["output_file"] is None
        assert not (storage.temp_root / str(active["id"])).exists()
        assert not orphan.exists()

        done = wait_job(client, wait_until, queued["id"], {"done"})
        assert done["output_file"] == "Видео/Фильмы/Тестовое видео [fake123].mp4"
        assert (env.downloads / done["output_file"]).is_file()
        assert client.get("/api/downloads").json()["finished_total"] == 2


def test_unresolved_errors_dismiss_and_retry_semantics(client, env, wait_until):
    loc = create_location(client)

    first = enqueue(client, loc["id"], "https://example.com/fail")
    wait_job(client, wait_until, first["id"], {"error"})
    listing = client.get("/api/downloads").json()
    assert [job["id"] for job in listing["unresolved_errors"]] == [first["id"]]
    assert listing["finished_total"] == 1

    # Dismissing hides the notification but keeps the job in history.
    dismissed = client.post(f"/api/downloads/{first['id']}/dismiss")
    assert dismissed.status_code == 200
    assert dismissed.json()["status"] == "error"
    listing = client.get("/api/downloads").json()
    assert listing["unresolved_errors"] == []
    assert [job["id"] for job in listing["finished"]] == [first["id"]]
    # Idempotent for an already dismissed error.
    assert client.post(f"/api/downloads/{first['id']}/dismiss").status_code == 200

    # Retry marks the old error as handled and creates a new job.
    second = enqueue(client, loc["id"], "https://example.com/fail")
    wait_job(client, wait_until, second["id"], {"error"})
    assert [job["id"] for job in client.get("/api/downloads").json()["unresolved_errors"]] == [second["id"]]
    retried = client.post(f"/api/downloads/{second['id']}/retry")
    assert retried.status_code == 201
    third = retried.json()
    assert third["id"] not in (first["id"], second["id"])
    assert third["url"] == second["url"]
    assert [job["id"] for job in client.get("/api/downloads").json()["unresolved_errors"]] == []

    wait_job(client, wait_until, third["id"], {"error"})
    listing = client.get("/api/downloads").json()
    assert [job["id"] for job in listing["unresolved_errors"]] == [third["id"]]
    assert listing["finished_total"] == 3
    assert {job["id"] for job in listing["finished"]} == {first["id"], second["id"], third["id"]}

    # Dismiss is only for errors; retry validates destination before dismissing.
    done = enqueue(client, loc["id"], "https://example.com/ok")
    wait_job(client, wait_until, done["id"], {"done"})
    assert client.post(f"/api/downloads/{done['id']}/dismiss").status_code == 409
    assert client.post("/api/downloads/99999/dismiss").status_code == 404

    shutil.rmtree(env.downloads / "Видео" / "Фильмы")
    failed_retry = client.post(f"/api/downloads/{third['id']}/retry")
    assert failed_retry.status_code == 409
    assert [job["id"] for job in client.get("/api/downloads").json()["unresolved_errors"]] == [third["id"]]


def test_interrupted_job_appears_in_unresolved_errors(app, wait_until):
    db = app.state.db
    db.init()
    app.state.storage.ensure_root()
    loc = db.create_location("Фильмы", "Видео/Фильмы")
    active = db.create_job(
        url="https://example.com/interrupted",
        mode="video",
        max_height=None,
        location_id=loc["id"],
        location_name=loc["name"],
        rel_path=loc["rel_path"],
    )
    db.update_job(active["id"], status="downloading", started_at=utc_now())

    with TestClient(app) as client:
        wait_job(client, wait_until, active["id"], {"error"})
        listing = client.get("/api/downloads").json()
        assert [job["id"] for job in listing["unresolved_errors"]] == [active["id"]]
        assert client.post(f"/api/downloads/{active['id']}/dismiss").status_code == 200
        listing = client.get("/api/downloads").json()
        assert listing["unresolved_errors"] == []
        assert listing["finished_total"] == 1


def test_database_migration_adds_queue_dismissed(tmp_path):
    import sqlite3

    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            mode TEXT NOT NULL,
            max_height INTEGER,
            location_id INTEGER,
            location_name TEXT NOT NULL,
            rel_path TEXT NOT NULL,
            status TEXT NOT NULL,
            progress REAL,
            speed REAL,
            eta REAL,
            title TEXT,
            error TEXT,
            output_file TEXT,
            already_existed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT
        );
        INSERT INTO jobs (url, mode, location_name, rel_path, status, error, created_at, finished_at)
        VALUES ('https://example.com/old', 'video', 'Фильмы', '', 'error', 'boom',
                '2027-01-01T00:00:00+00:00', '2027-01-01T00:00:05+00:00');
        """
    )
    conn.commit()
    conn.close()

    from app.db import Database

    db = Database(db_path)
    db.init()
    with sqlite3.connect(db_path) as check:
        columns = {row[1] for row in check.execute("PRAGMA table_info(jobs)")}
    assert "queue_dismissed" in columns
    assert "custom_filename" in columns
    assert "conflict_policy" in columns
    unresolved = db.list_unresolved_errors()
    assert [job["url"] for job in unresolved] == ["https://example.com/old"]
    db.update_job(unresolved[0]["id"], queue_dismissed=True)
    assert db.list_unresolved_errors() == []


def test_background_cleanup_removes_orphans_and_keeps_outside_files(env, wait_until):
    settings = Settings(
        downloads_dir=env.downloads,
        data_dir=env.data_dir,
        ytdlp_bin=str(env.fake_bin),
        cleanup_interval_seconds=0.05,
        progress_update_interval=0.0,
    )
    app = create_app(settings)
    outside = env.downloads / "user.part"
    outside.write_text("keep me", encoding="utf-8")

    with TestClient(app):
        temp_root = env.downloads / ".ytdlp-tmp"
        orphan_dir = temp_root / "777"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        (orphan_dir / "leftover.part").write_text("leftover", encoding="utf-8")
        orphan_file = temp_root / "loose.part"
        orphan_file.write_text("loose", encoding="utf-8")

        wait_until(lambda: not orphan_dir.exists() and not orphan_file.exists(), timeout=3.0)
        assert outside.exists() and outside.read_text(encoding="utf-8") == "keep me"
