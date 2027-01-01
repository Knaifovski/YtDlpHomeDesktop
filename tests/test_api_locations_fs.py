from __future__ import annotations


def test_health_index_and_static(client):
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    index = client.get("/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "Медиа-загрузчик" in index.text

    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]

    js = client.get("/static/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]


def test_locations_crud(client):
    assert client.get("/api/locations").json() == []

    created = client.post("/api/locations", json={"name": "  Фильмы  ", "rel_path": "Видео/Фильмы"})
    assert created.status_code == 201
    loc = created.json()
    assert loc["name"] == "Фильмы"
    assert loc["rel_path"] == "Видео/Фильмы"
    assert loc["created_at"] and loc["updated_at"]

    root_loc = client.post("/api/locations", json={"name": "Корень", "rel_path": ""})
    assert root_loc.status_code == 201
    assert root_loc.json()["rel_path"] == ""

    listed = client.get("/api/locations").json()
    assert [item["name"] for item in listed] == ["Фильмы", "Корень"]

    updated = client.put(
        f"/api/locations/{loc['id']}", json={"name": "Кино", "rel_path": "Видео"}
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Кино"
    assert updated.json()["rel_path"] == "Видео"

    deleted = client.delete(f"/api/locations/{loc['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.delete(f"/api/locations/{loc['id']}").status_code == 404
    assert client.put(
        f"/api/locations/{loc['id']}", json={"name": "X", "rel_path": ""}
    ).status_code == 404


def test_location_validation_errors_are_russian_strings(client):
    base = {"name": "Фильмы", "rel_path": "Видео/Фильмы"}
    assert client.post("/api/locations", json=base).status_code == 201

    duplicate = client.post("/api/locations", json={"name": "фильмы", "rel_path": "Музыка"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Локация с таким названием уже существует."

    empty_name = client.post("/api/locations", json={"name": "   ", "rel_path": ""})
    assert empty_name.status_code == 422
    assert isinstance(empty_name.json()["detail"], str)
    assert "пустым" in empty_name.json()["detail"]

    long_name = client.post("/api/locations", json={"name": "я" * 61, "rel_path": ""})
    assert long_name.status_code == 422
    assert isinstance(long_name.json()["detail"], str)

    missing_name = client.post("/api/locations", json={"rel_path": ""})
    assert missing_name.status_code == 422
    assert "обязательно" in missing_name.json()["detail"]

    traversal = client.post("/api/locations", json={"name": "Зло", "rel_path": "../outside"})
    assert traversal.status_code == 400
    assert isinstance(traversal.json()["detail"], str)

    missing_folder = client.post(
        "/api/locations", json={"name": "Нет", "rel_path": "Нет такой папки"}
    )
    assert missing_folder.status_code == 404

    service_dir = client.post("/api/locations", json={"name": "Служебная", "rel_path": ".ytdlp-tmp"})
    assert service_dir.status_code == 400

    file_path = client.post("/api/locations", json={"name": "Файл", "rel_path": "файл.txt"})
    assert file_path.status_code == 400

    # Update must respect the same uniqueness rules (excluding itself).
    second = client.post("/api/locations", json={"name": "Музыка", "rel_path": "Музыка"}).json()
    conflict = client.put(
        f"/api/locations/{second['id']}", json={"name": "ФИЛЬМЫ", "rel_path": "Музыка"}
    )
    assert conflict.status_code == 409
    self_rename = client.put(
        f"/api/locations/{second['id']}", json={"name": "Музыка", "rel_path": ""}
    )
    assert self_rename.status_code == 200


def test_fs_browsing_and_mkdir(client, env):
    root = client.get("/api/fs")
    assert root.status_code == 200
    root_data = root.json()
    assert root_data["path"] == ""
    assert root_data["parent"] is None
    assert root_data["writable"] is True
    assert [d["name"] for d in root_data["dirs"]] == ["Видео", "Музыка"]
    assert ".ytdlp-tmp" not in [d["name"] for d in root_data["dirs"]]

    nested = client.get("/api/fs", params={"path": "Видео/Фильмы"})
    assert nested.status_code == 200
    assert nested.json()["parent"] == "Видео"
    assert [b["name"] for b in nested.json()["breadcrumbs"]] == [
        "Хранилище",
        "Видео",
        "Фильмы",
    ]

    created = client.post("/api/fs/mkdir", json={"path": "Видео", "name": "Сериалы"})
    assert created.status_code == 201
    assert created.json()["path"] == "Видео/Сериалы"
    assert (env.downloads / "Видео" / "Сериалы").is_dir()

    conflict = client.post("/api/fs/mkdir", json={"path": "Видео", "name": "Сериалы"})
    assert conflict.status_code == 409

    bad = client.post("/api/fs/mkdir", json={"path": "", "name": "a/b"})
    assert bad.status_code == 400

    reserved = client.post("/api/fs/mkdir", json={"path": "", "name": ".ytdlp-tmp"})
    assert reserved.status_code == 400

    for bad_path in ["../", "/etc", "Видео/../Музыка", ".ytdlp-tmp", ".ytdlp-tmp/1"]:
        response = client.get("/api/fs", params={"path": bad_path})
        assert response.status_code == 400, bad_path
        assert isinstance(response.json()["detail"], str)

    missing = client.get("/api/fs", params={"path": "Нет такой"})
    assert missing.status_code == 404


def test_errors_are_json_strings_and_cors_is_disabled(client):
    response = client.post(
        "/api/locations",
        content="{not json",
        headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Некорректный JSON в запросе."
    assert "access-control-allow-origin" not in response.headers

    plain = client.post(
        "/api/locations",
        content='{"name": "X", "rel_path": ""}',
        headers={"Content-Type": "text/plain"},
    )
    # FastAPI will parse the JSON body even with text/plain, which is fine for a
    # non-browser client; what matters for CSRF is that CORS is never enabled.
    assert "access-control-allow-origin" not in plain.headers

    preflight = client.options(
        "/api/locations",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers
