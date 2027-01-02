from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.desktop import (
    CONFIG_FILENAME,
    DesktopContext,
    app_data_dir,
    default_downloads_root,
)
from app.main import create_app


def make_desktop_app(tmp_path: Path, env) -> tuple:
    config_dir = tmp_path / "appdata"
    default_root = tmp_path / "default-downloads"
    context = DesktopContext(config_dir / CONFIG_FILENAME, default_root)
    settings = Settings(
        downloads_dir=context.downloads_root,
        data_dir=env.data_dir,
        ytdlp_bin=env.settings.ytdlp_bin,
        cleanup_interval_seconds=3600,
        progress_update_interval=0.0,
    )
    application = create_app(settings)
    application.state.desktop = context
    return application, context


def test_settings_from_env_reads_binary_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOADS_DIR", str(tmp_path / "dl"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("YTDLP_BIN", "/opt/vendor/yt-dlp")
    monkeypatch.setenv("FFMPEG_LOCATION", "/opt/vendor")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(tmp_path / "cookies.txt"))
    monkeypatch.setenv("YTDLP_COOKIES_FROM_BROWSER", "chrome:Default")
    settings = Settings.from_env()
    assert settings.downloads_dir == tmp_path / "dl"
    assert settings.data_dir == tmp_path / "data"
    assert settings.ytdlp_bin == "/opt/vendor/yt-dlp"
    assert settings.ffmpeg_location == "/opt/vendor"
    assert settings.cookies_file == tmp_path / "cookies.txt"
    assert settings.cookies_from_browser == "chrome:Default"

    monkeypatch.setenv("YTDLP_BIN", "  ")
    monkeypatch.setenv("FFMPEG_LOCATION", "")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", "")
    monkeypatch.setenv("YTDLP_COOKIES_FROM_BROWSER", "  ")
    settings = Settings.from_env()
    assert settings.ytdlp_bin == "yt-dlp"
    assert settings.ffmpeg_location is None
    assert settings.cookies_file is None
    assert settings.cookies_from_browser is None


def test_app_data_dir_per_platform(tmp_path):
    home = tmp_path / "home"
    assert app_data_dir("darwin", home=home, env={}) == (
        home / "Library" / "Application Support" / "YtDlpHomeDesktop"
    )
    assert app_data_dir("win32", home=home, env={"LOCALAPPDATA": str(tmp_path / "Local")}) == (
        tmp_path / "Local" / "YtDlpHomeDesktop"
    )
    assert app_data_dir("linux", home=home, env={}) == (
        home / ".local" / "share" / "YtDlpHomeDesktop"
    )
    assert app_data_dir("linux", home=home, env={"XDG_DATA_HOME": str(tmp_path / "xdg")}) == (
        tmp_path / "xdg" / "YtDlpHomeDesktop"
    )
    assert default_downloads_root(home) == home / "Downloads" / "YtDlpHomeDesktop"


def test_desktop_context_ignores_corrupt_config(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text("{not json", encoding="utf-8")
    context = DesktopContext(config_path, tmp_path / "default")
    assert context.configured is False
    assert context.downloads_root == tmp_path / "default"

    # Relative configured paths are rejected on write, and bad values are ignored.
    config_path.write_text('{"downloads_root": 5, "configured": "yes"}', encoding="utf-8")
    context = DesktopContext(config_path, tmp_path / "default")
    assert context.configured is True
    assert context.downloads_root == tmp_path / "default"


def test_desktop_endpoints_disabled_in_server_mode(client):
    assert client.get("/api/desktop").status_code == 404
    assert client.put("/api/desktop/root", json={"path": "/tmp/x"}).status_code == 404
    assert client.post("/api/desktop/complete").status_code == 404
    assert client.put("/api/desktop/tray", json={"enabled": False}).status_code == 404
    assert client.put("/api/desktop/autostart", json={"enabled": True}).status_code == 404
    assert client.put("/api/desktop/cookies", json={"source": "none"}).status_code == 404
    assert client.post("/api/desktop/cookies/file", json={"path": "/tmp/x"}).status_code == 404
    assert client.delete("/api/desktop/cookies/file").status_code == 404


def test_desktop_context_tray_setting_persists(tmp_path):
    config_path = tmp_path / "config.json"
    context = DesktopContext(config_path, tmp_path / "default")
    assert context.tray_enabled is True
    assert context.state()["tray_enabled"] is True

    state = context.set_tray_enabled(False)
    assert state["tray_enabled"] is False
    reloaded = DesktopContext(config_path, tmp_path / "default")
    assert reloaded.tray_enabled is False

    config_path.write_text('{"tray_enabled": "no"}', encoding="utf-8")
    fallback = DesktopContext(config_path, tmp_path / "default")
    assert fallback.tray_enabled is True


class _FakeKey:
    def __init__(self, store: dict, path: str) -> None:
        self.store = store
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False


class _FakeWinreg:
    HKEY_CURRENT_USER = object()
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], tuple[str, int]] = {}

    def CreateKeyEx(self, _root, path, _reserved, _access):
        return _FakeKey(self.store, path)

    def OpenKey(self, _root, path, _reserved=0, _access=0):
        return _FakeKey(self.store, path)

    def SetValueEx(self, key, name, _reserved, kind, value):
        self.store[(key.path, name)] = (value, kind)

    def QueryValueEx(self, key, name):
        try:
            return self.store[(key.path, name)]
        except KeyError as exc:
            raise FileNotFoundError(name) from exc

    def DeleteValue(self, key, name):
        try:
            del self.store[(key.path, name)]
        except KeyError as exc:
            raise FileNotFoundError(name) from exc


def test_autostart_macos_plist(tmp_path, monkeypatch):
    from desktop import autostart

    command = [
        "/Applications/YtDlpHomeDesktop.app/Contents/MacOS/YtDlpHomeDesktop",
        "--minimized",
    ]
    monkeypatch.setattr(autostart, "current_command", lambda: command)
    home = tmp_path / "home"

    assert autostart.supported("darwin") is True
    assert autostart.is_enabled("darwin", home) is False
    autostart.enable("darwin", home)

    plist_path = autostart.launch_agent_path(home)
    assert plist_path.is_file()
    payload = plistlib.loads(plist_path.read_bytes())
    assert payload["Label"] == autostart.APP_LABEL
    assert payload["ProgramArguments"] == command
    assert payload["RunAtLoad"] is True
    assert autostart.is_enabled("darwin", home) is True
    assert autostart.state("darwin", home) == {"supported": True, "enabled": True}

    autostart.disable("darwin", home)
    assert autostart.is_enabled("darwin", home) is False
    autostart.disable("darwin", home)


def test_autostart_windows_registry(monkeypatch):
    from desktop import autostart

    command = [r"C:\Program Files\YtDlpHomeDesktop\YtDlpHomeDesktop.exe", "--minimized"]
    monkeypatch.setattr(autostart, "current_command", lambda: command)
    fake = _FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", fake)

    assert autostart.supported("win32") is True
    autostart.enable("win32")
    value, kind = fake.store[(autostart.RUN_KEY, autostart.RUN_VALUE)]
    assert kind == fake.REG_SZ
    assert value == subprocess.list2cmdline(command)
    assert autostart.is_enabled("win32") is True

    autostart.disable("win32")
    assert autostart.is_enabled("win32") is False
    autostart.disable("win32")


def test_autostart_unavailable_in_dev(tmp_path, monkeypatch):
    from desktop import autostart

    monkeypatch.delattr(sys, "frozen", raising=False)
    assert autostart.current_command() is None
    assert autostart.supported("darwin") is False
    with pytest.raises(autostart.AutostartError):
        autostart.enable("darwin", tmp_path)


def test_desktop_tray_and_autostart_endpoints(env, tmp_path, monkeypatch):
    from desktop import autostart

    application, context = make_desktop_app(tmp_path, env)

    class FakeTray:
        def __init__(self) -> None:
            self.calls: list[bool] = []

        def set_enabled(self, enabled: bool) -> None:
            self.calls.append(enabled)

    tray = FakeTray()
    application.state.tray = tray
    with TestClient(application) as client:
        initial = client.get("/api/desktop").json()
        assert initial["tray_enabled"] is True
        assert initial["autostart"] == {"supported": False, "enabled": False}

        updated = client.put("/api/desktop/tray", json={"enabled": False})
        assert updated.status_code == 200
        assert updated.json()["tray_enabled"] is False
        assert tray.calls == [False]
        assert context.tray_enabled is False

        calls: list[bool] = []
        monkeypatch.setattr(autostart, "enable", lambda *a, **k: calls.append(True))
        monkeypatch.setattr(autostart, "disable", lambda *a, **k: calls.append(False))
        monkeypatch.setattr(
            autostart, "state", lambda *a, **k: {"supported": True, "enabled": True}
        )
        response = client.put("/api/desktop/autostart", json={"enabled": True})
        assert response.status_code == 200
        assert response.json()["autostart"] == {"supported": True, "enabled": True}
        assert calls == [True]

    reloaded = DesktopContext(context.config_path, tmp_path / "default-downloads")
    assert reloaded.tray_enabled is False


def test_desktop_autostart_reports_unavailable_in_dev(env, tmp_path, monkeypatch):
    from desktop import autostart

    application, _context = make_desktop_app(tmp_path, env)
    monkeypatch.delattr(sys, "frozen", raising=False)
    with TestClient(application) as client:
        response = client.put("/api/desktop/autostart", json={"enabled": True})
        assert response.status_code == 409
        assert "собранном приложении" in response.json()["detail"]


def test_single_instance_guard():
    from desktop.instance import SingleInstance
    from desktop.launcher import find_free_port

    port = find_free_port()
    first = SingleInstance(port=port)
    second = SingleInstance(port=port)
    assert first.acquire() is True
    try:
        assert second.acquire() is False
        shown = threading.Event()
        first.serve(shown.set)
        assert second.notify_existing(timeout=2.0) is True
        assert shown.wait(timeout=2.0)
    finally:
        second.close()
        first.close()


def test_launcher_flags_and_close_behavior():
    from desktop.launcher import should_hide_on_close, start_minimized

    assert start_minimized([]) is False
    assert start_minimized(["--minimized"]) is True
    assert should_hide_on_close(True, True, False) is True
    assert should_hide_on_close(False, True, False) is False
    assert should_hide_on_close(True, False, False) is False
    assert should_hide_on_close(True, True, True) is False


def test_system_tray_unsupported_platform_noop(tmp_path):
    from desktop.tray import SystemTray

    tray = SystemTray(lambda: None, lambda: None, tmp_path, platform_name="linux")
    assert tray.supported is False
    tray.set_enabled(True)
    assert tray.enabled is False


def test_desktop_first_run_complete_flow(env, tmp_path):
    application, context = make_desktop_app(tmp_path, env)
    with TestClient(application) as client:
        state = client.get("/api/desktop").json()
        assert state["enabled"] is True
        assert state["configured"] is False
        assert state["downloads_root"] == str(tmp_path / "default-downloads")

        completed = client.post("/api/desktop/complete")
        assert completed.status_code == 200
        assert completed.json()["configured"] is True
        assert Path(completed.json()["downloads_root"]).is_dir()
        assert application.state.db.list_locations() == []

    saved = context.config_path.read_text(encoding="utf-8")
    assert "default-downloads" in saved
    reloaded = DesktopContext(context.config_path, tmp_path / "default-downloads")
    assert reloaded.configured is True
    assert reloaded.downloads_root == tmp_path / "default-downloads"


def test_desktop_set_root_resets_locations_and_keeps_history(env, tmp_path):
    application, context = make_desktop_app(tmp_path, env)
    with TestClient(application) as client:
        created = client.post("/api/locations", json={"name": "Фильмы", "rel_path": ""})
        assert created.status_code == 201

        db = application.state.db
        job = db.create_job(
            url="https://example.com/watch?v=abc",
            mode="video",
            max_height=None,
            location_id=created.json()["id"],
            location_name="Фильмы",
            rel_path="",
        )
        db.update_job(job["id"], status="done", output_file="video.mp4", finished_at="2027-01-01T00:00:00+00:00")

        new_root = tmp_path / "new-downloads"
        response = client.put("/api/desktop/root", json={"path": str(new_root)})
        assert response.status_code == 200
        body = response.json()
        assert body["configured"] is True
        assert Path(body["downloads_root"]) == new_root.resolve()
        assert new_root.is_dir()
        assert client.get("/api/locations").json() == []
        assert application.state.settings.downloads_dir == new_root
        assert application.state.storage.root_resolved() == new_root.resolve()

        history = client.get("/api/downloads").json()
        assert history["finished_total"] == 1
        assert history["finished"][0]["location_name"] == "Фильмы"
        assert history["finished"][0]["location_id"] is None

        # New locations are resolved inside the new root.
        new_location = client.post("/api/locations", json={"name": "Музыка", "rel_path": ""})
        assert new_location.status_code == 201
        assert client.get("/api/fs").json()["path"] == ""

    reloaded = DesktopContext(context.config_path, tmp_path / "default-downloads")
    assert reloaded.downloads_root == new_root.resolve()
    assert reloaded.configured is True


def test_desktop_set_root_rejects_active_jobs(env, tmp_path):
    application, _context = make_desktop_app(tmp_path, env)
    with TestClient(application) as client:
        assert client.post("/api/desktop/complete").status_code == 200
        db = application.state.db
        db.create_job(
            url="https://example.com/watch?v=abc",
            mode="video",
            max_height=None,
            location_id=None,
            location_name="Хранилище",
            rel_path="",
        )
        before = application.state.storage.root_resolved()
        response = client.put("/api/desktop/root", json={"path": str(tmp_path / "other")})
        assert response.status_code == 409
        assert "активные загрузки" in response.json()["detail"]
        assert application.state.storage.root_resolved() == before


def test_desktop_set_root_validates_path(env, tmp_path):
    application, _context = make_desktop_app(tmp_path, env)
    with TestClient(application) as client:
        assert client.post("/api/desktop/complete").status_code == 200
        before = application.state.storage.root_resolved()

        relative = client.put("/api/desktop/root", json={"path": "relative/dir"})
        assert relative.status_code == 400
        assert "абсолютным" in relative.json()["detail"]

        empty = client.put("/api/desktop/root", json={"path": "   "})
        assert empty.status_code == 400

        root_dir = client.put("/api/desktop/root", json={"path": "/"})
        assert root_dir.status_code == 400

        service_dir = client.put(
            "/api/desktop/root", json={"path": str(application.state.desktop.app_data_dir)}
        )
        assert service_dir.status_code == 400

        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_text("x", encoding="utf-8")
        file_response = client.put("/api/desktop/root", json={"path": str(not_a_dir)})
        assert file_response.status_code in (400, 409)

        read_only = tmp_path / "readonly"
        read_only.mkdir()
        read_only.chmod(0o500)
        try:
            denied = client.put("/api/desktop/root", json={"path": str(read_only)})
            assert denied.status_code == 409
        finally:
            read_only.chmod(0o700)

        assert application.state.storage.root_resolved() == before
        assert client.get("/api/desktop").json()["configured"] is True


COOKIE_FILE_CONTENT = (
    "# Netscape HTTP Cookie File\n"
    "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tsecret-value\n"
)


def test_desktop_cookies_settings_and_import(env, tmp_path):
    application, context = make_desktop_app(tmp_path, env)
    settings = application.state.settings
    with TestClient(application) as client:
        initial = client.get("/api/desktop").json()["cookies"]
        assert initial["source"] == "none"
        assert initial["browser"] == "chrome"
        assert initial["profile"] == ""
        assert initial["file_exists"] is False
        assert settings.cookies_from_browser is None
        assert settings.cookies_file is None

        browser = client.put(
            "/api/desktop/cookies",
            json={"source": "browser", "browser": "chrome", "profile": "Profile 1"},
        )
        assert browser.status_code == 200, browser.text
        cookies = browser.json()["cookies"]
        assert cookies["source"] == "browser"
        assert cookies["browser"] == "chrome"
        assert cookies["profile"] == "Profile 1"
        assert settings.cookies_from_browser == "chrome:Profile 1"
        assert settings.cookies_file is None

        no_profile = client.put(
            "/api/desktop/cookies",
            json={"source": "browser", "browser": "firefox", "profile": ""},
        )
        assert no_profile.status_code == 200
        assert no_profile.json()["cookies"]["profile"] == ""
        assert settings.cookies_from_browser == "firefox"

        bad_browser = client.put(
            "/api/desktop/cookies", json={"source": "browser", "browser": "netscape"}
        )
        assert bad_browser.status_code == 400
        bad_profile = client.put(
            "/api/desktop/cookies",
            json={"source": "browser", "browser": "chrome", "profile": "a:b"},
        )
        assert bad_profile.status_code == 400
        bad_source = client.put("/api/desktop/cookies", json={"source": "other"})
        assert bad_source.status_code == 400

        missing_file_mode = client.put("/api/desktop/cookies", json={"source": "file"})
        assert missing_file_mode.status_code == 400
        assert "Сначала загрузите файл" in missing_file_mode.json()["detail"]

        source_file = tmp_path / "exported-cookies.txt"
        source_file.write_text(COOKIE_FILE_CONTENT, encoding="utf-8")
        imported = client.post(
            "/api/desktop/cookies/file", json={"path": str(source_file)}
        )
        assert imported.status_code == 200, imported.text
        cookies = imported.json()["cookies"]
        assert cookies["source"] == "file"
        assert cookies["file_exists"] is True
        assert cookies["file_size"] == len(COOKIE_FILE_CONTENT.encode("utf-8"))
        assert cookies["file_updated_at"]
        stored = context.cookies_file_path
        assert stored.is_file()
        assert stored.read_text(encoding="utf-8") == COOKIE_FILE_CONTENT
        assert stored.stat().st_mode & 0o777 == 0o600
        assert settings.cookies_file == stored
        assert settings.cookies_from_browser is None
        assert context.state()["cookies"]["source"] == "file"

        disabled = client.put("/api/desktop/cookies", json={"source": "none"})
        assert disabled.status_code == 200
        assert disabled.json()["cookies"]["source"] == "none"
        assert settings.cookies_file is None
        assert settings.cookies_from_browser is None

        invalid_file = tmp_path / "not-cookies.txt"
        invalid_file.write_text("hello world", encoding="utf-8")
        rejected = client.post(
            "/api/desktop/cookies/file", json={"path": str(invalid_file)}
        )
        assert rejected.status_code == 400
        assert "cookies.txt" in rejected.json()["detail"]
        empty_file = tmp_path / "empty.txt"
        empty_file.write_text("", encoding="utf-8")
        assert (
            client.post("/api/desktop/cookies/file", json={"path": str(empty_file)}).status_code
            == 400
        )
        relative = client.post(
            "/api/desktop/cookies/file", json={"path": "relative-cookies.txt"}
        )
        assert relative.status_code == 400
        missing = client.post(
            "/api/desktop/cookies/file", json={"path": str(tmp_path / "nope.txt")}
        )
        assert missing.status_code == 400
        assert stored.stat().st_mode & 0o777 == 0o600

        removed = client.delete("/api/desktop/cookies/file")
        assert removed.status_code == 200
        assert removed.json()["cookies"]["file_exists"] is False
        assert removed.json()["cookies"]["source"] == "none"
        assert not stored.exists()
        assert settings.cookies_file is None

    reloaded = DesktopContext(context.config_path, tmp_path / "default-downloads")
    assert reloaded.state()["cookies"]["source"] == "none"
    assert reloaded.state()["cookies"]["browser"] == "firefox"
    assert reloaded.state()["cookies"]["profile"] == ""


def test_desktop_cookies_config_loads_and_applies_on_startup(env, tmp_path):
    config_dir = tmp_path / "appdata"
    config_dir.mkdir(parents=True)
    config_path = config_dir / CONFIG_FILENAME
    config_path.write_text(
        '{"cookies_source": "browser", "cookies_browser": "firefox", '
        '"cookies_profile": "Work"}',
        encoding="utf-8",
    )
    context = DesktopContext(config_path, tmp_path / "default-downloads")
    settings = Settings(
        downloads_dir=context.downloads_root,
        data_dir=env.data_dir,
        ytdlp_bin=env.settings.ytdlp_bin,
    )
    context.apply_cookies(settings)
    assert settings.cookies_from_browser == "firefox:Work"
    assert settings.cookies_file is None

    context.cookies_file_path.write_text(COOKIE_FILE_CONTENT, encoding="utf-8")
    context.set_cookies("file", settings=settings)
    assert settings.cookies_file == context.cookies_file_path
    assert settings.cookies_from_browser is None

    # Config values with invalid browser/profile fall back to safe defaults.
    config_path.write_text(
        '{"cookies_source": "browser", "cookies_browser": "bad", "cookies_profile": "a:b"}',
        encoding="utf-8",
    )
    fallback = DesktopContext(config_path, tmp_path / "default-downloads")
    state = fallback.state()["cookies"]
    assert state["browser"] == "chrome"
    assert state["profile"] == ""
    assert state["source"] == "browser"


def test_launcher_prepare_environment(env, tmp_path, monkeypatch):
    from desktop.launcher import prepare_environment

    vendor = tmp_path / "vendor"
    vendor.mkdir()
    for name in ("yt-dlp", "ffmpeg", "deno"):
        (vendor / name).write_text("x", encoding="utf-8")
    context = DesktopContext(tmp_path / "appdata" / CONFIG_FILENAME, tmp_path / "dl")
    environment: dict[str, str] = {"PATH": "/usr/bin"}
    prepare_environment(context, vendor=vendor, env=environment)
    assert environment["DOWNLOADS_DIR"] == str(tmp_path / "dl")
    assert environment["DATA_DIR"] == str(tmp_path / "appdata")
    assert environment["YTDLP_BIN"] == str(vendor / "yt-dlp")
    assert environment["FFMPEG_LOCATION"] == str(vendor)
    assert environment["PATH"].startswith(str(vendor) + os.pathsep)
    assert environment["DENO_DIR"] == str(tmp_path / "appdata" / "deno")
    assert (tmp_path / "appdata").is_dir()

    missing_vendor = tmp_path / "no-vendor"
    other: dict[str, str] = {"PATH": "/usr/bin"}
    prepare_environment(context, vendor=missing_vendor, env=other)
    assert "YTDLP_BIN" not in other
    assert "FFMPEG_LOCATION" not in other
    assert other["PATH"] == "/usr/bin"


def test_local_server_serves_healthz(env, tmp_path):
    import urllib.request

    from desktop.launcher import LocalServer, find_free_port

    application, _context = make_desktop_app(tmp_path, env)
    port = find_free_port()
    server = LocalServer(application, port)
    server.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as response:
            assert response.status == 200
            assert b'"ok"' in response.read()
    finally:
        server.stop()
