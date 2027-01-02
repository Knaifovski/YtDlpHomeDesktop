"""SQLite persistence for locations and download jobs."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

JOB_STATUSES = ("queued", "downloading", "processing", "done", "error", "cancelled")
ACTIVE_STATUSES = ("queued", "downloading", "processing")
FINISHED_STATUSES = ("done", "error", "cancelled")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    rel_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('video', 'audio')),
    max_height INTEGER CHECK (
        max_height IS NULL OR max_height IN (360, 480, 720, 1080, 1440, 2160)
    ),
    location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
    location_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'downloading', 'processing', 'done', 'error', 'cancelled')
    ),
    progress REAL,
    speed REAL,
    eta REAL,
    title TEXT,
    error TEXT,
    output_file TEXT,
    already_existed INTEGER NOT NULL DEFAULT 0,
    queue_dismissed INTEGER NOT NULL DEFAULT 0,
    custom_filename TEXT,
    conflict_policy TEXT NOT NULL DEFAULT 'fail',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, id);
CREATE INDEX IF NOT EXISTS idx_jobs_finished ON jobs(finished_at DESC, id DESC);
"""

_JOB_FIELDS = (
    "id",
    "url",
    "mode",
    "max_height",
    "location_id",
    "location_name",
    "rel_path",
    "status",
    "progress",
    "speed",
    "eta",
    "title",
    "error",
    "output_file",
    "already_existed",
    "queue_dismissed",
    "custom_filename",
    "conflict_policy",
    "created_at",
    "started_at",
    "finished_at",
)

_UPDATABLE_JOB_FIELDS = {
    "status",
    "progress",
    "speed",
    "eta",
    "title",
    "error",
    "output_file",
    "already_existed",
    "queue_dismissed",
    "custom_filename",
    "conflict_policy",
    "started_at",
    "finished_at",
    "location_id",
    "location_name",
    "rel_path",
    "max_height",
}


def utc_now() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DuplicateLocationName(Exception):
    """Raised when a location name is already in use (case-insensitive)."""


class Database:
    """Small SQLite wrapper. Every operation opens its own connection."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    # -- low level ---------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def init(self) -> None:
        """Create directories, schema and pragmas. Safe to call repeatedly."""

        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.executescript(_SCHEMA)
                columns = {
                    row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()
                }
                if "queue_dismissed" not in columns:
                    conn.execute(
                        "ALTER TABLE jobs ADD COLUMN queue_dismissed INTEGER NOT NULL DEFAULT 0"
                    )
                if "custom_filename" not in columns:
                    conn.execute("ALTER TABLE jobs ADD COLUMN custom_filename TEXT")
                if "conflict_policy" not in columns:
                    conn.execute(
                        "ALTER TABLE jobs ADD COLUMN conflict_policy TEXT NOT NULL DEFAULT 'fail'"
                    )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _location(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "rel_path": row["rel_path"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _job(row: sqlite3.Row) -> dict[str, Any]:
        data = {field: row[field] for field in _JOB_FIELDS}
        data["already_existed"] = bool(data["already_existed"])
        data["queue_dismissed"] = bool(data.get("queue_dismissed", 0))
        return data

    # -- locations ---------------------------------------------------------
    def list_locations(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM locations ORDER BY created_at ASC, id ASC"
                ).fetchall()
                return [self._location(row) for row in rows]
            finally:
                conn.close()

    def get_location(self, location_id: int) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM locations WHERE id = ?", (location_id,)
                ).fetchone()
                return self._location(row) if row else None
            finally:
                conn.close()

    def create_location(self, name: str, rel_path: str) -> dict[str, Any]:
        now = utc_now()
        name_key = name.casefold()
        with self._lock:
            conn = self._connect()
            try:
                try:
                    cur = conn.execute(
                        "INSERT INTO locations (name, name_key, rel_path, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (name, name_key, rel_path, now, now),
                    )
                    conn.commit()
                except sqlite3.IntegrityError as exc:
                    conn.rollback()
                    raise DuplicateLocationName(name) from exc
                row = conn.execute(
                    "SELECT * FROM locations WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                return self._location(row)
            finally:
                conn.close()

    def update_location(
        self, location_id: int, name: str, rel_path: str
    ) -> dict[str, Any] | None:
        now = utc_now()
        name_key = name.casefold()
        with self._lock:
            conn = self._connect()
            try:
                try:
                    cur = conn.execute(
                        "UPDATE locations SET name = ?, name_key = ?, rel_path = ?, updated_at = ?"
                        " WHERE id = ?",
                        (name, name_key, rel_path, now, location_id),
                    )
                    conn.commit()
                except sqlite3.IntegrityError as exc:
                    conn.rollback()
                    raise DuplicateLocationName(name) from exc
                if cur.rowcount == 0:
                    return None
                row = conn.execute(
                    "SELECT * FROM locations WHERE id = ?", (location_id,)
                ).fetchone()
                return self._location(row)
            finally:
                conn.close()

    def delete_location(self, location_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM locations WHERE id = ?", (location_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def clear_locations(self) -> int:
        """Delete all saved locations (history jobs keep their snapshots)."""

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM locations")
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    # -- jobs --------------------------------------------------------------
    def create_job(
        self,
        *,
        url: str,
        mode: str,
        max_height: int | None,
        location_id: int | None,
        location_name: str,
        rel_path: str,
        custom_filename: str | None = None,
        conflict_policy: str = "fail",
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO jobs (
                        url, mode, max_height, location_id, location_name, rel_path,
                        custom_filename, conflict_policy, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)
                    """,
                    (
                        url,
                        mode,
                        max_height,
                        location_id,
                        location_name,
                        rel_path,
                        custom_filename,
                        conflict_policy,
                        now,
                    ),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                return self._job(row)
            finally:
                conn.close()

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                return self._job(row) if row else None
            finally:
                conn.close()

    def list_active_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status IN ('queued', 'downloading', 'processing')"
                    " ORDER BY id ASC"
                ).fetchall()
                return [self._job(row) for row in rows]
            finally:
                conn.close()

    def list_unresolved_errors(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = 'error' AND queue_dismissed = 0"
                    " ORDER BY finished_at DESC, id DESC"
                ).fetchall()
                return [self._job(row) for row in rows]
            finally:
                conn.close()

    def list_finished_jobs(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status IN ('done', 'error', 'cancelled')"
                    " ORDER BY finished_at DESC, id DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
                return [self._job(row) for row in rows]
            finally:
                conn.close()

    def count_finished_jobs(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM jobs"
                    " WHERE status IN ('done', 'error', 'cancelled')"
                ).fetchone()
                return int(row["cnt"])
            finally:
                conn.close()

    def next_queued_job(self) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE status = 'queued' ORDER BY id ASC LIMIT 1"
                ).fetchone()
                return self._job(row) if row else None
            finally:
                conn.close()

    def update_job(self, job_id: int, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_job(job_id)
        unknown = set(fields) - _UPDATABLE_JOB_FIELDS
        if unknown:
            raise ValueError(f"Unsupported job fields: {sorted(unknown)}")
        values = []
        assignments = []
        for key, value in fields.items():
            if key in ("already_existed", "queue_dismissed"):
                value = int(bool(value))
            assignments.append(f"{key} = ?")
            values.append(value)
        values.append(job_id)
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ?", values
                )
                conn.commit()
                if cur.rowcount == 0:
                    return None
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                return self._job(row) if row else None
            finally:
                conn.close()

    def mark_interrupted(self, message: str) -> list[int]:
        """Mark jobs interrupted by a restart as failed; return their ids."""

        now = utc_now()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id FROM jobs WHERE status IN ('downloading', 'processing')"
                ).fetchall()
                ids = [int(row["id"]) for row in rows]
                if ids:
                    placeholders = ",".join("?" for _ in ids)
                    conn.execute(
                        f"UPDATE jobs SET status = 'error', error = ?, finished_at = ?,"
                        f" speed = NULL, eta = NULL, progress = NULL"
                        f" WHERE id IN ({placeholders})",
                        [message, now, *ids],
                    )
                    conn.commit()
                return ids
            finally:
                conn.close()

    def ping(self) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("SELECT 1").fetchone()
                return True
            finally:
                conn.close()
