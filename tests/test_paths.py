from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.config import TEMP_DIR_NAME
from app.paths import PathError, Storage


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    root = tmp_path / "downloads"
    root.mkdir()
    (root / "Видео" / "Фильмы").mkdir(parents=True)
    (root / "Музыка").mkdir()
    (root / "файл.txt").write_text("not a dir", encoding="utf-8")
    storage = Storage(root)
    storage.ensure_temp_root()
    return storage


def make_outside(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    return outside


def test_normalize_rel_accepts_safe_paths() -> None:
    assert Storage.normalize_rel("") == ""
    assert Storage.normalize_rel(".") == ""
    assert Storage.normalize_rel(None) == ""
    assert Storage.normalize_rel("Видео/Фильмы") == "Видео/Фильмы"
    assert Storage.normalize_rel("sub/.ytdlp-tmp") == "sub/.ytdlp-tmp"


@pytest.mark.parametrize(
    "bad",
    [
        "/etc/passwd",
        "../secret",
        "Видео/../Музыка",
        "Видео//Фильмы",
        "Видео/./Фильмы",
        "Видео/",
        ".ytdlp-tmp",
        ".ytdlp-tmp/1",
        "a\x00b",
    ],
)
def test_normalize_rel_rejects_unsafe_paths(bad: str) -> None:
    with pytest.raises(PathError) as exc_info:
        Storage.normalize_rel(bad)
    assert exc_info.value.status_code == 400


def test_browse_root_hides_service_dir_and_sorts(storage: Storage) -> None:
    storage.ensure_temp_root()
    (storage.root / ".ytdlp-tmp" / "1").mkdir()
    data = storage.browse("")
    names = [d["name"] for d in data["dirs"]]
    assert names == sorted(names, key=str.casefold)
    assert TEMP_DIR_NAME not in names
    assert names == ["Видео", "Музыка"]
    assert data["parent"] is None
    assert data["breadcrumbs"] == [{"name": "Хранилище", "path": ""}]
    assert data["writable"] is True


def test_browse_nested_path_and_breadcrumbs(storage: Storage) -> None:
    data = storage.browse("Видео/Фильмы")
    assert data["path"] == "Видео/Фильмы"
    assert data["parent"] == "Видео"
    assert [b["path"] for b in data["breadcrumbs"]] == ["", "Видео", "Видео/Фильмы"]
    assert data["dirs"] == []


def test_browse_skips_symlinks_escaping_root(storage: Storage, tmp_path: Path) -> None:
    outside = make_outside(tmp_path)
    (storage.root / "escape").symlink_to(outside, target_is_directory=True)
    data = storage.browse("")
    assert "escape" not in [d["name"] for d in data["dirs"]]
    with pytest.raises(PathError) as exc_info:
        storage.browse("escape")
    assert exc_info.value.status_code == 400
    with pytest.raises(PathError):
        storage.validate_location_dir("escape")


def test_browse_rejects_service_dir_directly(storage: Storage) -> None:
    (storage.root / ".ytdlp-tmp" / "1").mkdir()
    with pytest.raises(PathError) as exc_info:
        storage.browse(".ytdlp-tmp")
    assert exc_info.value.status_code == 400
    with pytest.raises(PathError):
        storage.browse(".ytdlp-tmp/1")


def test_symlink_into_service_dir_is_hidden_and_blocked(storage: Storage, tmp_path: Path) -> None:
    (storage.root / ".ytdlp-tmp" / "1").mkdir()
    (storage.root / "sneaky").symlink_to(storage.root / ".ytdlp-tmp", target_is_directory=True)
    data = storage.browse("")
    assert "sneaky" not in [d["name"] for d in data["dirs"]]
    with pytest.raises(PathError):
        storage.browse("sneaky")


def test_browse_missing_and_non_directory(storage: Storage) -> None:
    with pytest.raises(PathError) as missing:
        storage.browse("Нет такой папки")
    assert missing.value.status_code == 404
    with pytest.raises(PathError) as not_dir:
        storage.browse("файл.txt")
    assert not_dir.value.status_code == 400


def test_mkdir_success_and_nested(storage: Storage) -> None:
    created = storage.mkdir("", "Новая папка")
    assert created["path"] == "Новая папка"
    assert created["breadcrumbs"][-1]["name"] == "Новая папка"
    nested = storage.mkdir("Видео", "Сериалы")
    assert nested["path"] == "Видео/Сериалы"
    assert (storage.root / "Видео" / "Сериалы").is_dir()


@pytest.mark.parametrize("bad_name", ["", "   ", ".", "..", "a/b", ".ytdlp-tmp"])
def test_mkdir_rejects_bad_names_in_root(storage: Storage, bad_name: str) -> None:
    before = sorted(p.name for p in storage.root.iterdir())
    with pytest.raises(PathError) as exc_info:
        storage.mkdir("", bad_name)
    assert exc_info.value.status_code == 400
    assert sorted(p.name for p in storage.root.iterdir()) == before


def test_mkdir_existing_name_and_file_conflict(storage: Storage) -> None:
    with pytest.raises(PathError) as existing:
        storage.mkdir("", "Музыка")
    assert existing.value.status_code == 409
    with pytest.raises(PathError) as file_conflict:
        storage.mkdir("", "файл.txt")
    assert file_conflict.value.status_code == 409


def test_mkdir_nested_ytdlp_tmp_is_allowed_but_root_reserved(storage: Storage) -> None:
    created = storage.mkdir("Видео", ".ytdlp-tmp")
    assert created["path"] == "Видео/.ytdlp-tmp"
    assert not (storage.root / TEMP_DIR_NAME / "x").exists()


def test_validate_location_dir_missing_and_readonly(storage: Storage) -> None:
    assert storage.validate_location_dir("Видео/Фильмы") == "Видео/Фильмы"
    with pytest.raises(PathError) as missing:
        storage.validate_location_dir("Нет/Такой")
    assert missing.value.status_code == 404

    if os.geteuid() != 0:
        readonly = storage.root / "readonly"
        readonly.mkdir()
        readonly.chmod(0o555)
        try:
            with pytest.raises(PathError) as ro:
                storage.validate_location_dir("readonly")
            assert ro.value.status_code == 409
            data = storage.browse("readonly")
            assert data["writable"] is False
        finally:
            readonly.chmod(0o755)


def test_writable_probe_leaves_no_files(storage: Storage) -> None:
    storage.browse("Видео/Фильмы")
    leftovers = list((storage.root / "Видео" / "Фильмы").glob(".ytdlp-write-test-*"))
    assert leftovers == []


def test_cleanup_job_temp_and_orphans_preserve_active_and_outside(
    storage: Storage, tmp_path: Path
) -> None:
    active_dir = storage.prepare_job_temp(1)
    (active_dir / "active.part").write_text("active", encoding="utf-8")
    orphan_dir = storage.prepare_job_temp(2)
    (orphan_dir / "orphan.part").write_text("orphan", encoding="utf-8")
    orphan_file = storage.temp_root / "loose.part"
    orphan_file.write_text("loose", encoding="utf-8")
    outside = storage.root / "user.part"
    outside.write_text("user partial", encoding="utf-8")

    outside_target = tmp_path / "outside-target"
    outside_target.mkdir()
    (outside_target / "keep.txt").write_text("keep", encoding="utf-8")
    sneaky = storage.temp_root / "escape-link"
    sneaky.symlink_to(outside_target, target_is_directory=True)

    removed = storage.cleanup_orphan_temps(active_job_ids={1})
    assert "2" in removed
    assert "loose.part" in removed
    assert "escape-link" in removed
    assert active_dir.is_dir()
    assert (active_dir / "active.part").exists()
    assert not orphan_dir.exists()
    assert not orphan_file.exists()
    assert outside.exists() and outside.read_text(encoding="utf-8") == "user partial"
    assert (outside_target / "keep.txt").exists(), "cleanup must not follow symlinks"

    storage.cleanup_job_temp(1)
    assert not active_dir.exists()


def test_cleanup_does_not_follow_service_dir_symlink(storage: Storage, tmp_path: Path) -> None:
    outside_target = make_outside(tmp_path)
    import shutil

    shutil.rmtree(storage.root / TEMP_DIR_NAME)
    (storage.root / TEMP_DIR_NAME).symlink_to(outside_target, target_is_directory=True)
    assert storage.cleanup_orphan_temps(active_job_ids=set()) == []
    assert (outside_target / "secret.txt").exists()
    with pytest.raises(PathError):
        storage.ensure_temp_root()


def test_prepare_job_temp_replaces_leftovers(storage: Storage) -> None:
    (storage.root / TEMP_DIR_NAME / "5").mkdir()
    (storage.root / TEMP_DIR_NAME / "5" / "old.part").write_text("old", encoding="utf-8")
    job_dir = storage.prepare_job_temp(5)
    assert job_dir == storage.temp_root / "5"
    assert list(job_dir.iterdir()) == []
