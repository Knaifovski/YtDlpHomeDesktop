"""Filesystem helpers confined to the downloads root."""

from __future__ import annotations

import errno
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Iterable

from .config import ROOT_LABEL, TEMP_DIR_NAME
from .images import auto_image_basename

logger = logging.getLogger("ytdlp_home.paths")


class PathError(Exception):
    """An expected filesystem error with an HTTP status and user-facing text."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class Storage:
    """File operations restricted to one storage root."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # -- root and service directory ---------------------------------------
    def root_resolved(self) -> Path:
        try:
            root = self.root.resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise PathError("Корень хранилища недоступен.", 400) from exc
        if not root.is_dir():
            raise PathError("Корень хранилища не является папкой.", 400)
        return root

    @property
    def temp_root(self) -> Path:
        return self.root_resolved() / TEMP_DIR_NAME

    def ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.root.is_dir():
            raise OSError(f"Downloads path is not a directory: {self.root}")
        return self.root.resolve(strict=True)

    def set_root(self, root: str | Path) -> Path:
        """Create, verify and switch the storage root; return the resolved path."""

        new_root = Path(root)
        try:
            new_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PathError("Не удалось создать папку загрузок.", 409) from exc
        if not new_root.is_dir():
            raise PathError("Папка загрузок не является папкой.", 400)
        try:
            resolved = new_root.resolve(strict=True)
        except OSError as exc:
            raise PathError("Папка загрузок недоступна.", 400) from exc
        if not self.is_writable_dir(resolved):
            raise PathError("Папка загрузок недоступна для записи.", 409)
        self.root = new_root
        return resolved

    def ensure_temp_root(self) -> Path:
        root = self.root_resolved()
        temp_root = root / TEMP_DIR_NAME
        if temp_root.is_symlink():
            raise PathError("Служебный каталог временных файлов недоступен.", 409)
        if temp_root.exists() and not temp_root.is_dir():
            raise PathError("Служебный каталог временных файлов недоступен.", 409)
        temp_root.mkdir(exist_ok=True)
        resolved = temp_root.resolve(strict=True)
        if not resolved.is_relative_to(root) or resolved == root:
            raise PathError("Служебный каталог временных файлов недоступен.", 409)
        return resolved

    # -- relative paths ----------------------------------------------------
    @staticmethod
    def normalize_rel(rel: object) -> str:
        if rel is None:
            return ""
        if not isinstance(rel, str):
            raise PathError("Некорректный путь.", 400)
        if rel == "" or rel == ".":
            return ""
        if "\x00" in rel:
            raise PathError("Некорректный путь.", 400)
        if rel.startswith("/"):
            raise PathError("Путь должен быть относительным.", 400)
        parts = rel.split("/")
        for part in parts:
            if part in ("", ".", ".."):
                raise PathError("Некорректный путь.", 400)
        if parts[0] == TEMP_DIR_NAME:
            raise PathError("Служебный каталог временных файлов недоступен.", 400)
        return "/".join(parts)

    def _ensure_allowed(self, resolved: Path, root: Path) -> None:
        if not resolved.is_relative_to(root):
            raise PathError("Путь выходит за пределы хранилища.", 400)
        service = root / TEMP_DIR_NAME
        if resolved == service or resolved.is_relative_to(service):
            raise PathError("Служебный каталог временных файлов недоступен.", 400)

    @staticmethod
    def join_rel(base: str, name: str) -> str:
        return f"{base}/{name}" if base else name

    def resolve_dir(self, rel: object) -> tuple[str, Path]:
        """Validate and resolve an existing directory inside the root."""

        normalized = self.normalize_rel(rel)
        root = self.root_resolved()
        candidate = root / normalized if normalized else root
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError as exc:
            raise PathError("Папка не найдена.", 404) from exc
        except OSError as exc:
            raise PathError("Не удалось открыть папку.", 409) from exc
        self._ensure_allowed(resolved, root)
        if not resolved.is_dir():
            raise PathError("Это не папка.", 400)
        return normalized, resolved

    # -- write checks ------------------------------------------------------
    @staticmethod
    def is_writable_dir(path: Path) -> bool:
        """Probe write access with a real temporary file (ACL/NFS friendly)."""

        if not path.is_dir():
            return False
        probe_path: str | None = None
        try:
            fd, probe_path = tempfile.mkstemp(prefix=".ytdlp-write-test-", dir=path)
            os.close(fd)
            return True
        except OSError:
            return False
        finally:
            if probe_path:
                try:
                    os.unlink(probe_path)
                except OSError:
                    pass

    def validate_location_dir(self, rel: object) -> str:
        """Return normalized path if it is an existing writable directory."""

        normalized, resolved = self.resolve_dir(rel)
        if not self.is_writable_dir(resolved):
            raise PathError("Папка недоступна для записи.", 409)
        return normalized

    # -- browsing ----------------------------------------------------------
    def browse(self, rel: object = "") -> dict[str, Any]:
        normalized, resolved = self.resolve_dir(rel)
        root = self.root_resolved()
        try:
            entries = list(os.scandir(resolved))
        except PermissionError as exc:
            raise PathError("Нет доступа к папке.", 409) from exc
        except OSError as exc:
            raise PathError("Не удалось прочитать папку.", 409) from exc

        dirs: list[dict[str, str]] = []
        for entry in entries:
            if normalized == "" and entry.name == TEMP_DIR_NAME:
                continue
            try:
                if not entry.is_dir():
                    continue
                child_resolved = Path(entry.path).resolve(strict=True)
                self._ensure_allowed(child_resolved, root)
            except (OSError, PathError):
                continue
            dirs.append(
                {"name": entry.name, "path": self.join_rel(normalized, entry.name)}
            )
        dirs.sort(key=lambda item: (item["name"].casefold(), item["name"]))

        breadcrumbs = [{"name": ROOT_LABEL, "path": ""}]
        if normalized:
            parts = normalized.split("/")
            for index, part in enumerate(parts):
                breadcrumbs.append(
                    {"name": part, "path": "/".join(parts[: index + 1])}
                )

        parent: str | None
        if normalized == "":
            parent = None
        elif "/" in normalized:
            parent = normalized.rsplit("/", 1)[0]
        else:
            parent = ""

        return {
            "path": normalized,
            "parent": parent,
            "breadcrumbs": breadcrumbs,
            "dirs": dirs,
            "writable": self.is_writable_dir(resolved),
        }

    # -- mkdir -------------------------------------------------------------
    def mkdir(self, rel: object, name: object) -> dict[str, Any]:
        if not isinstance(name, str):
            raise PathError("Некорректное имя папки.", 400)
        folder_name = name.strip()
        if not folder_name:
            raise PathError("Введите имя папки.", 400)
        if folder_name in (".", "..") or "/" in folder_name:
            raise PathError("Имя папки не должно содержать «/» и не может быть «.» или «..».", 400)
        if "\x00" in folder_name or any(ord(ch) < 32 for ch in folder_name):
            raise PathError("Имя папки содержит недопустимые символы.", 400)
        if len(folder_name.encode("utf-8")) > 255:
            raise PathError("Имя папки слишком длинное.", 400)

        normalized, parent_resolved = self.resolve_dir(rel)
        if normalized == "" and folder_name == TEMP_DIR_NAME:
            raise PathError("Это имя зарезервировано для служебного каталога.", 400)

        candidate = parent_resolved / folder_name
        if candidate.exists() or candidate.is_symlink():
            raise PathError("Папка или файл с таким именем уже существует.", 409)
        try:
            candidate.mkdir()
        except FileExistsError as exc:
            raise PathError("Папка или файл с таким именем уже существует.", 409) from exc
        except PermissionError as exc:
            raise PathError("Нет прав на создание папки.", 409) from exc
        except OSError as exc:
            raise PathError("Не удалось создать папку.", 409) from exc

        new_rel = self.join_rel(normalized, folder_name)
        return self.browse(new_rel)

    # -- images ------------------------------------------------------------
    def save_image(
        self,
        rel: object,
        data: bytes,
        base_name: str | None,
        extension: str,
        overwrite: bool = False,
    ) -> tuple[str, str]:
        """Atomically save an image without overwriting existing files.

        When ``overwrite`` is true, an existing file with the target name is
        replaced only after the new data has been fully written. Returns
        (relative_output_path, filename).
        """

        normalized, dest = self.resolve_dir(rel)
        if not self.is_writable_dir(dest):
            raise PathError("Папка недоступна для записи.", 409)
        base = base_name or auto_image_basename()
        temp_path: Path | None = None
        try:
            fd, temp_name = tempfile.mkstemp(prefix=".ytdlp-img-", dir=dest)
            temp_path = Path(temp_name)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.chmod(temp_path, 0o644)

            if overwrite:
                filename = f"{base}.{extension}"
                final = dest / filename
                os.replace(temp_path, final)
                temp_path = None
                return self.join_rel(normalized, filename), filename

            for attempt in range(1, 1000):
                suffix = "" if attempt == 1 else f"-{attempt}"
                filename = f"{base}{suffix}.{extension}"
                final = dest / filename
                if final.exists() or final.is_symlink():
                    continue
                try:
                    os.link(temp_path, final)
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
                    # Filesystems without hard links: reserve the final name
                    # atomically with O_EXCL and write the bytes directly.
                    try:
                        out_fd = os.open(
                            final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644
                        )
                    except FileExistsError:
                        continue
                    try:
                        with os.fdopen(out_fd, "wb") as out:
                            out.write(data)
                    except Exception:
                        final.unlink(missing_ok=True)
                        raise
                return self.join_rel(normalized, filename), filename
            raise PathError("Не удалось подобрать уникальное имя файла.", 409)
        except PathError:
            raise
        except PermissionError as exc:
            raise PathError("Нет прав на запись в папку назначения.", 409) from exc
        except OSError as exc:
            raise PathError("Не удалось сохранить картинку.", 409) from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    # -- temporary files ---------------------------------------------------
    def prepare_job_temp(self, job_id: int) -> Path:
        temp_root = self.ensure_temp_root()
        job_dir = temp_root / str(job_id)
        if job_dir.is_symlink() or job_dir.is_file():
            job_dir.unlink()
        elif job_dir.exists():
            shutil.rmtree(job_dir)
        job_dir.mkdir()
        return job_dir

    def job_temp_path(self, job_id: int) -> Path:
        try:
            return self.root_resolved() / TEMP_DIR_NAME / str(job_id)
        except PathError:
            return self.root / TEMP_DIR_NAME / str(job_id)

    @staticmethod
    def _remove_path(path: Path) -> None:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()

    def cleanup_job_temp(self, job_id: int) -> None:
        try:
            root = self.root_resolved()
        except PathError:
            return
        temp_root = root / TEMP_DIR_NAME
        if temp_root.is_symlink() or not temp_root.is_dir():
            return
        job_dir = temp_root / str(int(job_id))
        if job_dir.is_symlink() or job_dir.exists():
            self._remove_path(job_dir)

    def cleanup_orphan_temps(self, active_job_ids: Iterable[int] = ()) -> list[str]:
        """Remove leftovers inside the service temp dir, preserving active jobs."""

        try:
            root = self.root_resolved()
        except PathError:
            return []
        temp_root = root / TEMP_DIR_NAME
        if temp_root.is_symlink() or not temp_root.exists():
            return []
        if not temp_root.is_dir():
            return []

        active_names = {str(int(job_id)) for job_id in active_job_ids}
        removed: list[str] = []
        try:
            entries = list(os.scandir(temp_root))
        except OSError as exc:
            logger.warning("Не удалось прочитать служебный каталог временных файлов: %s", exc)
            return []
        for entry in entries:
            if entry.name in active_names:
                continue
            path = Path(entry.path)
            try:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    path.unlink(missing_ok=True)
                else:
                    shutil.rmtree(path)
                removed.append(entry.name)
            except OSError as exc:
                logger.warning("Не удалось удалить временный файл %s: %s", path, exc)
        return removed
