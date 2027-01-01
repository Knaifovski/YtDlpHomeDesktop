"""Single-instance guard for the desktop application.

The first instance binds a fixed loopback port. A second instance fails to
bind it, asks the running instance to show its window over the same socket and
exits.
"""

from __future__ import annotations

import socket
import threading
from typing import Callable

HOST = "127.0.0.1"
LOCK_PORT = 47311


class SingleInstance:
    def __init__(self, host: str = HOST, port: int = LOCK_PORT) -> None:
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def acquire(self) -> bool:
        """Bind the lock port. Returns False when another instance holds it."""

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((self.host, self.port))
            sock.listen(5)
        except OSError:
            sock.close()
            return False
        self._sock = sock
        return True

    def serve(self, on_show: Callable[[], None]) -> None:
        """Accept ``show`` commands from later instances in a background thread."""

        sock = self._sock
        if sock is None:
            return
        sock.settimeout(0.5)

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    conn, _addr = sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    try:
                        conn.settimeout(1.0)
                        data = conn.recv(64)
                    except OSError:
                        continue
                if data.startswith(b"show"):
                    try:
                        on_show()
                    except Exception:
                        pass

        self._thread = threading.Thread(
            target=loop, name="ytdlp-home-instance", daemon=True
        )
        self._thread.start()

    def notify_existing(self, timeout: float = 1.0) -> bool:
        """Ask the running instance to show its window."""

        try:
            with socket.create_connection((self.host, self.port), timeout=timeout) as conn:
                conn.sendall(b"show\n")
        except OSError:
            return False
        return True

    def close(self) -> None:
        self._stop.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
