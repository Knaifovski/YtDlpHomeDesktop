"""Desktop launcher: runs the FastAPI backend locally and opens a pywebview window.

Run in development with ``python -m desktop`` from the repository root.
The frozen application uses this file as its PyInstaller entry point.
"""

from __future__ import annotations

import html
import os
import socket
import sys
import threading
import time
from pathlib import Path

from app.desktop import APP_NAME, DesktopContext, DesktopError
from desktop.instance import SingleInstance
from desktop.tray import SystemTray, run_on_main

WINDOW_TITLE = APP_NAME
HOST = "127.0.0.1"
WINDOW_WIDTH = 1180
WINDOW_HEIGHT = 860
WINDOW_MIN_SIZE = (900, 620)


def _exe(name: str) -> str:
    return f"{name}.exe" if sys.platform.startswith("win") else name


def start_minimized(argv: list[str] | None = None) -> bool:
    args = sys.argv[1:] if argv is None else argv
    return "--minimized" in args


def should_hide_on_close(tray_enabled: bool, tray_active: bool, quitting: bool) -> bool:
    return bool(tray_enabled and tray_active and not quitting)


def _resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def vendor_dir() -> Path:
    """Return the directory with bundled yt-dlp/ffmpeg/ffprobe/deno binaries."""

    return _resource_dir() / "vendor"


def assets_dir() -> Path:
    """Return the directory with generated icon assets."""

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).resolve().parent / "assets"


def prepare_environment(
    context: DesktopContext,
    vendor: str | Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Export backend settings for the current desktop configuration."""

    environment = os.environ if env is None else env
    data_dir = context.app_data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    environment["DOWNLOADS_DIR"] = str(context.downloads_root)
    environment["DATA_DIR"] = str(data_dir)
    environment.setdefault("AUDIO_QUALITY", "192K")
    vdir = Path(vendor) if vendor is not None else vendor_dir()
    if vdir.is_dir():
        current_path = environment.get("PATH", "")
        environment["PATH"] = str(vdir) + (
            os.pathsep + current_path if current_path else ""
        )
        ytdlp = vdir / _exe("yt-dlp")
        if ytdlp.exists():
            environment["YTDLP_BIN"] = str(ytdlp)
        ffmpeg = vdir / _exe("ffmpeg")
        if ffmpeg.exists():
            environment["FFMPEG_LOCATION"] = str(vdir)
    environment["DENO_DIR"] = str(data_dir / "deno")
    return environment


def find_free_port(host: str = HOST) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class LocalServer:
    """Runs the ASGI app with uvicorn in a background thread."""

    def __init__(self, asgi_app: object, port: int) -> None:
        self.asgi_app = asgi_app
        self.port = port
        self.server = None
        self.thread: threading.Thread | None = None

    def start(self, timeout: float = 20.0) -> None:
        import uvicorn

        config = uvicorn.Config(
            self.asgi_app,
            host=HOST,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        self.server = server
        self.thread = threading.Thread(
            target=server.run, name="ytdlp-home-http", daemon=True
        )
        self.thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if getattr(server, "started", False):
                return
            if not self.thread.is_alive():
                break
            time.sleep(0.05)
        self.stop()
        raise RuntimeError("Локальный HTTP-сервер не запустился.")

    def stop(self) -> None:
        server, thread = self.server, self.thread
        self.server = None
        self.thread = None
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=8.0)


class DesktopBridge:
    """Methods exposed to JavaScript as ``window.pywebview.api``."""

    def choose_folder(self, current_path: str | None = None) -> str | None:
        import webview

        windows = getattr(webview, "windows", [])
        if not windows:
            return None
        window = windows[0]
        dialog_type = getattr(webview, "FOLDER_DIALOG", None)
        if dialog_type is None:
            file_dialog = getattr(webview, "FileDialog", None)
            dialog_type = getattr(file_dialog, "FOLDER", None) if file_dialog else None
        if dialog_type is None:
            return None
        kwargs: dict[str, str] = {}
        if current_path:
            candidate = Path(current_path).expanduser()
            if candidate.is_dir():
                kwargs["directory"] = str(candidate)
        try:
            result = window.create_file_dialog(dialog_type, **kwargs)
        except TypeError:
            result = window.create_file_dialog(dialog_type)
        if isinstance(result, (list, tuple)):
            result = result[0] if result else None
        if not result:
            return None
        return str(result)

    def choose_file(self, current_path: str | None = None) -> str | None:
        import webview

        windows = getattr(webview, "windows", [])
        if not windows:
            return None
        window = windows[0]
        dialog_type = getattr(webview, "OPEN_DIALOG", None)
        if dialog_type is None:
            file_dialog = getattr(webview, "FileDialog", None)
            dialog_type = getattr(file_dialog, "OPEN", None) if file_dialog else None
        if dialog_type is None:
            return None
        kwargs: dict[str, object] = {}
        if current_path:
            candidate = Path(current_path).expanduser()
            directory = candidate if candidate.is_dir() else candidate.parent
            if directory.is_dir():
                kwargs["directory"] = str(directory)
        kwargs["file_types"] = ("Cookies (*.txt)", "All files (*.*)")
        try:
            result = window.create_file_dialog(dialog_type, **kwargs)
        except TypeError:
            result = window.create_file_dialog(dialog_type)
        if isinstance(result, (list, tuple)):
            result = result[0] if result else None
        if not result:
            return None
        return str(result)


def _show_fatal(message: str) -> None:
    print(f"{APP_NAME}: {message}", file=sys.stderr)
    try:
        import webview

        body = (
            "<html><body style=\"font-family: -apple-system, 'Segoe UI', sans-serif;"
            "padding: 24px; line-height: 1.5;\">"
            f"<h2>Не удалось запустить {html.escape(APP_NAME)}</h2>"
            f"<p>{html.escape(message)}</p></body></html>"
        )
        webview.create_window(WINDOW_TITLE, html=body, width=640, height=340)
        webview.start()
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    minimized = start_minimized(argv)
    instance = SingleInstance()
    if not instance.acquire():
        instance.notify_existing()
        return 0

    context = DesktopContext.for_current_user()
    server: LocalServer | None = None
    tray: SystemTray | None = None
    try:
        try:
            context.ensure_root()
        except DesktopError as exc:
            _show_fatal(exc.message)
            return 1
        prepare_environment(context)

        # Import after environment setup: app.main builds the module-level app
        # from Settings.from_env() at import time.
        from app.main import app  # noqa: PLC0415

        app.state.desktop = context
        context.apply_cookies(app.state.settings)
        port = find_free_port()
        server = LocalServer(app, port)

        windows: dict[str, object] = {}
        quitting = {"value": False}

        def show_window() -> None:
            def _show() -> None:
                window = windows.get("window")
                if window is None:
                    return
                try:
                    window.show()
                except Exception:
                    pass
                try:
                    window.restore()
                except Exception:
                    pass
                if sys.platform == "darwin":
                    try:
                        from AppKit import NSApplication  # noqa: PLC0415

                        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                    except Exception:
                        pass

            run_on_main(_show)

        def quit_app() -> None:
            quitting["value"] = True

            def _quit() -> None:
                window = windows.get("window")
                if window is not None:
                    try:
                        window.destroy()
                    except Exception:
                        pass

            run_on_main(_quit)

        tray = SystemTray(show_window, quit_app, assets_dir())
        app.state.tray = tray
        if context.tray_enabled:
            try:
                tray.set_enabled(True)
            except Exception as exc:  # pragma: no cover - platform failure
                print(f"{APP_NAME}: не удалось включить трей: {exc}", file=sys.stderr)

        try:
            server.start()
        except Exception as exc:  # pragma: no cover - startup failure path
            _show_fatal(f"Не удалось запустить локальный сервер: {exc}")
            return 1

        import webview  # noqa: PLC0415

        url = f"http://{HOST}:{port}/"
        tray_available = tray.enabled
        start_hidden = minimized and context.tray_enabled and tray_available
        window = webview.create_window(
            WINDOW_TITLE,
            url,
            width=WINDOW_WIDTH,
            height=WINDOW_HEIGHT,
            min_size=WINDOW_MIN_SIZE,
            js_api=DesktopBridge(),
            hidden=start_hidden,
        )
        windows["window"] = window

        def on_closing():
            if should_hide_on_close(
                context.tray_enabled,
                tray is not None and tray.enabled,
                quitting["value"],
            ):
                try:
                    window.hide()
                except Exception:
                    pass
                return False
            return True

        window.events.closing += on_closing
        instance.serve(show_window)
        webview.start()
        return 0
    finally:
        if tray is not None:
            try:
                tray.set_enabled(False)
            except Exception:
                pass
        if server is not None:
            server.stop()
        instance.close()


if __name__ == "__main__":
    raise SystemExit(main())
