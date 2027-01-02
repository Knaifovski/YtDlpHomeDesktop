"""FIFO download queue backed by yt-dlp subprocesses."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import logging
import os
import signal
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from .config import Settings, TEMP_DIR_NAME
from .db import Database, utc_now
from .paths import PathError, Storage

logger = logging.getLogger("ytdlp_home.downloader")

MARK_PROGRESS = "@YTDLP_PROGRESS@"
MARK_TITLE = "@YTDLP_TITLE@"
MARK_POSTPROCESS = "@YTDLP_PP@"
MARK_FILE = "@YTDLP_FILE@"

INTERRUPTED_MESSAGE = "Загрузка прервана перезапуском приложения."
OUTPUT_TEMPLATE = "%(title).150B [%(id)s].%(ext)s"
VIDEO_SORT = "res,fps,vcodec:h264,acodec:aac,ext:mp4:m4a"

def configure_logging(log: logging.Logger | None = None) -> None:
    """Configure a stdout handler for the application logger."""

    target = log or logging.getLogger("ytdlp_home")
    if target.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    target.addHandler(handler)
    target.setLevel(logging.INFO)
    target.propagate = False


class JobActionError(Exception):
    """Invalid cancel/retry action; carries an HTTP status and Russian message."""

    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Pure parsing / argument helpers (unit-testable)
# ---------------------------------------------------------------------------
def _na(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if value in ("", "NA", "N/A", "None", "null"):
        return None
    return value


def _to_float(value: str | None) -> float | None:
    cleaned = _na(value)
    if cleaned is None:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_progress_marker(line: str) -> dict[str, Any] | None:
    """Parse ``@YTDLP_PROGRESS@status|...|title`` into normalized values."""

    if not line.startswith(MARK_PROGRESS):
        return None
    payload = line[len(MARK_PROGRESS) :]
    parts = payload.split("|", 6)
    if len(parts) != 7:
        return None
    status, downloaded_raw, total_raw, total_est_raw, speed_raw, eta_raw, title = parts
    downloaded = _to_float(downloaded_raw)
    total = _to_float(total_raw)
    if total is None or total <= 0:
        total = _to_float(total_est_raw)
    progress: float | None = None
    if downloaded is not None and total is not None and total > 0:
        progress = max(0.0, min(100.0, downloaded / total * 100.0))
    if status == "finished" and progress is None:
        progress = 100.0
    return {
        "status": status,
        "progress": progress,
        "speed": _to_float(speed_raw),
        "eta": _to_float(eta_raw),
        "title": _na(title),
    }


def parse_title_marker(line: str) -> str | None:
    if not line.startswith(MARK_TITLE):
        return None
    return _na(line[len(MARK_TITLE) :])


def parse_file_marker(line: str) -> str | None:
    if not line.startswith(MARK_FILE):
        return None
    return _na(line[len(MARK_FILE) :])


def parse_postprocess_marker(line: str) -> tuple[str, str] | None:
    if not line.startswith(MARK_POSTPROCESS):
        return None
    payload = line[len(MARK_POSTPROCESS) :]
    if "|" not in payload:
        return None
    name, status = payload.split("|", 1)
    return name.strip(), status.strip()


_ERROR_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("unsupported url", "is not a valid url"),
        "Ссылка не поддерживается.",
    ),
    (
        (
            "failed to decrypt",
            "could not copy chrome cookie database",
            "unable to open the cookie database",
            "failed to load cookies",
            "cookies database",
            "cookies from browser",
            "dpapi",
            "keyring",
        ),
        "Не удалось прочитать cookies из браузера. Проверьте браузер и профиль, закройте браузер или загрузите файл cookies.txt в настройках.",
    ),
    (
        ("not a netscape", "netscape format"),
        "Файл cookies повреждён или не в формате Netscape. Загрузите cookies.txt заново в настройках.",
    ),
    (
        ("sign in", "log in", "login required", "cookies", "age-restricted", "age restricted"),
        "Похоже, сайт требует вход или подтверждение возраста. Включите cookies в настройках приложения (из браузера или файл cookies.txt).",
    ),
    (
        ("permission denied", "errno 13", "unable to create directory"),
        "Нет прав на запись в папку назначения.",
    ),
    (
        ("no space left", "errno 28"),
        "Недостаточно свободного места на диске.",
    ),
    (
        ("requested format is not available",),
        "Для выбранного разрешения нет доступного формата.",
    ),
    (
        ("video unavailable", "private video", "has been removed", "this video is unavailable"),
        "Видео недоступно (удалено, приватное или ограничено).",
    ),
)


def extract_error_detail(lines: list[str]) -> str | None:
    """Return a concise Russian-hinted error from yt-dlp output lines."""

    clean: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith((MARK_PROGRESS, MARK_TITLE, MARK_POSTPROCESS, MARK_FILE)):
            continue
        clean.append(line)
    if not clean:
        return None
    error_lines = [line for line in clean if "ERROR:" in line]
    core_candidates = error_lines[-3:] if error_lines else clean[-5:]
    searchable = "\n".join(core_candidates).lower()
    hint = None
    for needles, text in _ERROR_HINTS:
        if any(needle in searchable for needle in needles):
            hint = text
            break
    core = (error_lines[-1] if error_lines else clean[-1])[:600]
    if len(core_candidates) > 1 and not error_lines:
        core = " | ".join(line[:200] for line in core_candidates[-3:])
    if hint:
        return f"{hint} Исходная ошибка: {core}"
    return core


def build_ytdlp_args(
    settings: Settings,
    job: dict[str, Any],
    home_dir: Path,
    temp_dir: Path,
) -> list[str]:
    """Build deterministic yt-dlp arguments for a job."""

    args: list[str] = [
        settings.ytdlp_bin,
        "--ignore-config",
        "--newline",
        "--no-color",
        "--progress",
        "--no-playlist",
        "--no-overwrites",
        "--no-simulate",
        "--paths",
        f"home:{home_dir}",
        "--paths",
        f"temp:{temp_dir}",
        "-o",
        OUTPUT_TEMPLATE,
        "--progress-template",
        "download:"
        + MARK_PROGRESS
        + "%(progress.status)s|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|"
        "%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s|%(info.title)s",
        "--progress-template",
        "postprocess:" + MARK_POSTPROCESS + "%(progress.postprocessor)s|%(progress.status)s",
        "--print",
        "before_dl:" + MARK_TITLE + "%(title)s",
        "--print",
        "after_move:" + MARK_FILE + "%(filepath)s",
    ]
    if settings.ffmpeg_location:
        args.extend(["--ffmpeg-location", settings.ffmpeg_location])
    if settings.cookies_from_browser:
        args.extend(["--cookies-from-browser", settings.cookies_from_browser])
    elif settings.cookies_file:
        args.extend(["--cookies", str(settings.cookies_file)])
    if job["mode"] == "video":
        max_height = job.get("max_height")
        if max_height:
            fmt = f"bv*[height<={max_height}]+ba/b[height<={max_height}]"
        else:
            fmt = "bv*+ba/b"
        args.extend(["-f", fmt, "-S", VIDEO_SORT])
    else:
        args.extend(
            [
                "-f",
                "ba/b",
                "-x",
                "--audio-format",
                "mp3",
                "--audio-quality",
                settings.audio_quality,
            ]
        )
    args.append(job["url"])
    return args


# ---------------------------------------------------------------------------
# Process / queue manager
# ---------------------------------------------------------------------------
class DownloadManager:
    """Runs queued jobs sequentially in the application event loop."""

    FORCE_KILL_DELAY = 5.0

    def __init__(
        self,
        settings: Settings,
        db: Database,
        storage: Storage,
        log: logging.Logger | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.storage = storage
        self.logger = log or logger
        configure_logging()
        self._wake = asyncio.Event()
        self._worker_task: asyncio.Task[None] | None = None
        self._maintenance_task: asyncio.Task[None] | None = None
        self._kill_timers: set[asyncio.Task[None]] = set()
        self._current_job_id: int | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._cancel_requested = False
        self._shutdown_requested = False
        self._stopping = False

    # -- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        self._stopping = False
        self._shutdown_requested = False
        self._cancel_requested = False
        self._current_job_id = None
        self._process = None
        self._wake = asyncio.Event()

        interrupted = self.db.mark_interrupted(INTERRUPTED_MESSAGE)
        for job_id in interrupted:
            self._cleanup_temp(job_id)
        if interrupted:
            self.logger.warning("Marked %s interrupted job(s) as error", len(interrupted))
        self.cleanup_orphans_now()
        self._worker_task = asyncio.create_task(self._worker_loop(), name="ytdlp-worker")
        self._maintenance_task = asyncio.create_task(
            self._maintenance_loop(), name="ytdlp-maintenance"
        )
        self.notify()

    async def stop(self) -> None:
        self._stopping = True
        self._shutdown_requested = True
        self._wake.set()

        maintenance = self._maintenance_task
        self._maintenance_task = None
        if maintenance is not None:
            maintenance.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await maintenance

        proc = self._process
        if proc is not None and proc.returncode is None:
            self._signal_group(proc, signal.SIGTERM)
            self._schedule_force_kill(proc)

        worker = self._worker_task
        self._worker_task = None
        if worker is not None:
            try:
                await asyncio.wait_for(asyncio.shield(worker), timeout=8.0)
            except asyncio.TimeoutError:
                worker.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await worker
            except asyncio.CancelledError:
                raise
            except Exception:
                self.logger.exception("Worker stopped with an unexpected error")

        for timer in list(self._kill_timers):
            timer.cancel()
        self._kill_timers.clear()
        self._shutdown_requested = False
        self._cancel_requested = False
        self._current_job_id = None
        self._process = None

    def notify(self) -> None:
        self._wake.set()

    # -- public actions ----------------------------------------------------
    def cancel_job(self, job_id: int) -> dict[str, Any]:
        job = self.db.get_job(job_id)
        if job is None:
            raise JobActionError("Задача не найдена.", 404)
        status = job["status"]
        if status == "queued":
            updated = self.db.update_job(
                job_id,
                status="cancelled",
                finished_at=utc_now(),
                speed=None,
                eta=None,
                progress=None,
            )
            self._cleanup_temp(job_id)
            self.logger.info("Job %s: cancelled while queued", job_id)
            return updated or job
        if status in ("downloading", "processing"):
            if self._current_job_id == job_id:
                self._cancel_requested = True
                proc = self._process
                if proc is not None and proc.returncode is None:
                    self._signal_group(proc, signal.SIGTERM)
                    self._schedule_force_kill(proc)
                self.logger.info("Job %s: cancellation requested", job_id)
                return self.db.get_job(job_id) or job
            # Stale active record that is not being processed by this worker.
            updated = self.db.update_job(
                job_id,
                status="cancelled",
                finished_at=utc_now(),
                speed=None,
                eta=None,
                progress=None,
            )
            self._cleanup_temp(job_id)
            self.logger.info("Job %s: cancelled stale active record", job_id)
            return updated or job
        raise JobActionError("Эту задачу уже нельзя отменить: она завершена.")

    def retry_job(self, job_id: int) -> dict[str, Any]:
        job = self.db.get_job(job_id)
        if job is None:
            raise JobActionError("Задача не найдена.", 404)
        if job["status"] not in ("error", "cancelled"):
            raise JobActionError("Повторить можно только ошибочную или отменённую задачу.")
        try:
            self.storage.validate_location_dir(job["rel_path"])
        except PathError as exc:
            raise JobActionError(f"Папка назначения недоступна: {exc.message}") from exc
        new_job = self.db.create_job(
            url=job["url"],
            mode=job["mode"],
            max_height=job["max_height"],
            location_id=job["location_id"],
            location_name=job["location_name"],
            rel_path=job["rel_path"],
            custom_filename=job.get("custom_filename"),
            conflict_policy=job.get("conflict_policy") or "fail",
        )
        if job["status"] == "error":
            self.db.update_job(job_id, queue_dismissed=True)
        self.logger.info("Job %s: retry created job %s", job_id, new_job["id"])
        self.notify()
        return new_job

    def dismiss_job(self, job_id: int) -> dict[str, Any]:
        """Mark an error notification as handled (history is not touched)."""

        job = self.db.get_job(job_id)
        if job is None:
            raise JobActionError("Задача не найдена.", 404)
        if job["status"] != "error":
            raise JobActionError("Закрыть можно только ошибочную задачу.")
        updated = self.db.update_job(job_id, queue_dismissed=True)
        self.logger.info("Job %s: error notification dismissed", job_id)
        return updated or job

    def cleanup_orphans_now(self) -> list[str]:
        active = {self._current_job_id} if self._current_job_id is not None else set()
        try:
            removed = self.storage.cleanup_orphan_temps(active)
        except Exception:
            self.logger.exception("Orphan temp cleanup failed")
            return []
        if removed:
            self.logger.info("Removed orphan temp entries: %s", ", ".join(removed))
        return removed

    # -- worker ------------------------------------------------------------
    async def _worker_loop(self) -> None:
        while not self._stopping:
            job = self.db.next_queued_job()
            if job is None:
                self._wake.clear()
                if self.db.next_queued_job() is None:
                    if self._stopping:
                        break
                    await self._wake.wait()
                continue
            if self._stopping:
                break
            try:
                await self._run_job(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.logger.exception("Unexpected worker error for job %s", job["id"])
                self._fail_job(job["id"], "Внутренняя ошибка обработки очереди.")

    async def _maintenance_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.settings.cleanup_interval_seconds)
                if self._stopping:
                    break
                self.cleanup_orphans_now()
        except asyncio.CancelledError:
            return

    async def _run_job(self, queued_job: dict[str, Any]) -> None:
        job_id = int(queued_job["id"])
        job = self.db.get_job(job_id)
        if job is None or job["status"] != "queued":
            return

        try:
            self.storage.validate_location_dir(job["rel_path"])
            _, dest_dir = self.storage.resolve_dir(job["rel_path"])
        except PathError as exc:
            self._fail_job(job_id, f"Папка назначения недоступна: {exc.message}")
            self.logger.warning("Job %s: destination unavailable: %s", job_id, exc.message)
            return

        try:
            temp_dir = self.storage.prepare_job_temp(job_id)
        except (PathError, OSError) as exc:
            self._fail_job(job_id, f"Не удалось подготовить временный каталог: {exc}")
            self.logger.warning("Job %s: cannot prepare temp dir: %s", job_id, exc)
            return

        existing_before: set[str] = set()
        try:
            with os.scandir(dest_dir) as entries:
                existing_before = {entry.name for entry in entries}
        except OSError as exc:
            self.logger.warning("Job %s: cannot list destination before start: %s", job_id, exc)

        self._current_job_id = job_id
        self._process = None
        self._cancel_requested = False
        start_wall = time.time()
        self.db.update_job(
            job_id,
            status="downloading",
            started_at=utc_now(),
            progress=None,
            speed=None,
            eta=None,
            error=None,
            output_file=None,
            already_existed=False,
        )

        args = build_ytdlp_args(self.settings, job, dest_dir, temp_dir)
        self.logger.info(
            "Job %s: starting %s download to %s", job_id, job["mode"], job["rel_path"] or "/"
        )

        proc: asyncio.subprocess.Process | None = None
        final_candidate: str | None = None
        title: str | None = job.get("title")
        lines: deque[str] = deque(maxlen=120)

        try:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *args,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    start_new_session=True,
                )
            except FileNotFoundError:
                self._fail_job(job_id, "Не удалось запустить yt-dlp: исполняемый файл не найден.")
                return
            except OSError as exc:
                self._fail_job(job_id, f"Не удалось запустить yt-dlp: {exc}")
                return

            self._process = proc
            if self._cancel_requested or self._shutdown_requested:
                self._signal_group(proc, signal.SIGTERM)
                self._schedule_force_kill(proc)

            last_flush = 0.0
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                if line.startswith(MARK_PROGRESS):
                    parsed = parse_progress_marker(line)
                    if parsed is not None:
                        new_title = parsed.get("title")
                        if new_title and new_title != title:
                            title = new_title
                            self.db.update_job(job_id, title=title)
                        now = time.monotonic()
                        if last_flush == 0.0 or now - last_flush >= self.settings.progress_update_interval:
                            self.db.update_job(
                                job_id,
                                progress=parsed["progress"],
                                speed=parsed["speed"],
                                eta=parsed["eta"],
                            )
                            last_flush = now
                    continue
                if line.startswith(MARK_TITLE):
                    parsed_title = parse_title_marker(line)
                    if parsed_title and parsed_title != title:
                        title = parsed_title
                        self.db.update_job(job_id, title=title)
                    continue
                if line.startswith(MARK_POSTPROCESS):
                    pp = parse_postprocess_marker(line)
                    if pp is not None and pp[1] == "started":
                        self.db.update_job(
                            job_id,
                            status="processing",
                            progress=None,
                            speed=None,
                            eta=None,
                        )
                    continue
                if line.startswith(MARK_FILE):
                    candidate = parse_file_marker(line)
                    if candidate:
                        final_candidate = candidate
                    continue
                lines.append(line)

            returncode = await proc.wait()
        except asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                self._signal_group(proc, signal.SIGKILL)
            self._fail_job(job_id, INTERRUPTED_MESSAGE)
            self._cleanup_temp(job_id)
            self._reset_current(job_id)
            raise
        except Exception as exc:  # pragma: no cover - defensive branch
            self.logger.exception("Job %s: unexpected error", job_id)
            if proc is not None and proc.returncode is None:
                self._signal_group(proc, signal.SIGKILL)
            self._fail_job(job_id, f"Внутренняя ошибка загрузки: {exc}")
            self._cleanup_temp(job_id)
            self._reset_current(job_id)
            return

        try:
            if self._cancel_requested:
                if proc is not None and proc.returncode is None:
                    self._signal_group(proc, signal.SIGKILL)
                self._remove_new_output_on_cancel(
                    final_candidate, dest_dir, existing_before, start_wall
                )
                self.db.update_job(
                    job_id,
                    status="cancelled",
                    finished_at=utc_now(),
                    speed=None,
                    eta=None,
                    progress=None,
                    error=None,
                )
                self.logger.info("Job %s: cancelled", job_id)
            elif self._shutdown_requested:
                self._fail_job(job_id, INTERRUPTED_MESSAGE)
                self.logger.info("Job %s: interrupted by shutdown", job_id)
            elif returncode == 0:
                output_file = self._relative_output(final_candidate)
                already_existed = bool(
                    output_file and Path(output_file).name in existing_before
                )
                custom_filename = job.get("custom_filename")
                rename_error: str | None = None
                if custom_filename and output_file and not already_existed:
                    try:
                        renamed = self._apply_custom_filename(
                            base=custom_filename,
                            policy=job.get("conflict_policy") or "fail",
                            source=Path(final_candidate),
                            dest_dir=dest_dir,
                        )
                    except OSError as exc:
                        self.logger.exception(
                            "Job %s: failed to rename output to %s", job_id, custom_filename
                        )
                        rename_error = (
                            f"Не удалось переименовать файл в «{custom_filename}». "
                            f"Файл сохранён как «{output_file}»: {exc}"
                        )
                    else:
                        if renamed is not None:
                            final_candidate = str(renamed)
                            output_file = self._relative_output(final_candidate)
                            already_existed = False
                if rename_error is not None:
                    self.db.update_job(job_id, output_file=output_file)
                    self._fail_job(job_id, rename_error)
                    self.logger.warning("Job %s: %s", job_id, rename_error)
                else:
                    self.db.update_job(
                        job_id,
                        status="done",
                        progress=100.0,
                        speed=None,
                        eta=None,
                        error=None,
                        output_file=output_file,
                        already_existed=already_existed,
                        finished_at=utc_now(),
                        title=title,
                    )
                    self.logger.info(
                        "Job %s: done -> %s (already_existed=%s)",
                        job_id,
                        output_file,
                        already_existed,
                    )
            else:
                detail = extract_error_detail(list(lines))
                if not detail:
                    detail = f"Загрузка завершилась с ошибкой (код {returncode})."
                self._fail_job(job_id, detail)
                self.logger.warning(
                    "Job %s: yt-dlp exited with code %s: %s", job_id, returncode, detail
                )
        finally:
            self._cleanup_temp(job_id)
            self._reset_current(job_id)

    # -- helpers -----------------------------------------------------------
    def _apply_custom_filename(
        self,
        *,
        base: str,
        policy: str,
        source: Path,
        dest_dir: Path,
    ) -> Path | None:
        """Move a freshly downloaded file to its optional user-provided name.

        ``overwrite`` replaces conflicting files atomically; ``rename`` picks the
        first free ``base-N`` suffix without overwriting anything. A ``fail``
        policy that reaches this point (the file appeared after submit) falls
        back to ``rename`` so the finished download is not lost.
        """

        try:
            dest_resolved = dest_dir.resolve()
            source_resolved = source.resolve(strict=True)
        except OSError:
            return None
        if source_resolved.parent != dest_resolved or not source_resolved.is_file():
            return None
        extension = source_resolved.suffix
        if policy == "overwrite":
            target = dest_resolved / f"{base}{extension}"
            if target != source_resolved:
                os.replace(source_resolved, target)
            return target

        for attempt in range(1, 1001):
            suffix = "" if attempt == 1 else f"-{attempt}"
            target = dest_resolved / f"{base}{suffix}{extension}"
            if target.exists() or target.is_symlink():
                continue
            try:
                os.link(source_resolved, target)
            except FileExistsError:
                continue
            except OSError as exc:
                if exc.errno not in (
                    errno.EPERM,
                    errno.EOPNOTSUPP,
                    errno.ENOSYS,
                    errno.EXDEV,
                    errno.EMLINK,
                ):
                    raise
                # Filesystems without hard links: best-effort no-overwrite rename.
                if target.exists() or target.is_symlink():
                    continue
                os.rename(source_resolved, target)
                return target
            try:
                os.unlink(source_resolved)
            except OSError:
                self.logger.warning(
                    "Could not remove old output name %s after rename", source_resolved
                )
            return target
        raise OSError(f"Не удалось подобрать свободное имя для «{base}».")

    def _fail_job(self, job_id: int, message: str) -> None:
        self.db.update_job(
            job_id,
            status="error",
            error=message,
            finished_at=utc_now(),
            speed=None,
            eta=None,
            progress=None,
        )

    def _reset_current(self, job_id: int) -> None:
        if self._current_job_id == job_id:
            self._current_job_id = None
            self._process = None
            self._cancel_requested = False

    def _cleanup_temp(self, job_id: int) -> None:
        try:
            self.storage.cleanup_job_temp(job_id)
        except Exception:
            self.logger.exception("Job %s: failed to clean temp directory", job_id)

    def _relative_output(self, raw_path: str | None) -> str | None:
        if not raw_path:
            return None
        try:
            root = self.storage.root_resolved()
            resolved = Path(raw_path).resolve(strict=False)
            if not resolved.is_relative_to(root):
                return None
            rel = resolved.relative_to(root).as_posix()
            if rel == TEMP_DIR_NAME or rel.startswith(TEMP_DIR_NAME + "/"):
                return None
            return rel
        except (OSError, PathError):
            return None

    def _remove_new_output_on_cancel(
        self,
        final_candidate: str | None,
        dest_dir: Path,
        existing_before: set[str],
        start_wall: float,
    ) -> None:
        """Remove a newly created final file so cancelled jobs leave no output."""

        try:
            dest_resolved = dest_dir.resolve()
        except OSError:
            return
        candidate_paths: list[Path] = []
        if final_candidate:
            candidate_paths.append(Path(final_candidate))
        try:
            with os.scandir(dest_resolved) as entries:
                for entry in entries:
                    if entry.name in existing_before:
                        continue
                    try:
                        if entry.is_file(follow_symlinks=False):
                            stat = entry.stat(follow_symlinks=False)
                            if stat.st_mtime >= start_wall - 1.0:
                                candidate_paths.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            return
        seen: set[Path] = set()
        for candidate in candidate_paths:
            try:
                resolved = candidate.resolve(strict=False)
            except OSError:
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            if resolved.parent != dest_resolved:
                continue
            if resolved.name in existing_before:
                continue
            if resolved.exists() and resolved.is_file():
                try:
                    resolved.unlink()
                except OSError:
                    self.logger.warning("Could not remove cancelled output %s", resolved)

    def _signal_group(
        self, proc: asyncio.subprocess.Process, sig: signal.Signals
    ) -> None:
        if proc.returncode is not None:
            return
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            try:
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()
            except ProcessLookupError:
                pass

    def _schedule_force_kill(self, proc: asyncio.subprocess.Process) -> None:
        async def waiter() -> None:
            try:
                await asyncio.sleep(self.FORCE_KILL_DELAY)
            except asyncio.CancelledError:
                return
            if proc.returncode is None:
                self._signal_group(proc, signal.SIGKILL)

        task = asyncio.create_task(waiter())
        self._kill_timers.add(task)
        task.add_done_callback(self._kill_timers.discard)
