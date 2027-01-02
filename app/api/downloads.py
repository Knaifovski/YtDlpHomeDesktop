"""Download queue endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from ..filenames import (
    MEDIA_EXTENSIONS,
    FilenameValidationError,
    extensions_for_mode,
    find_conflicting_file,
    normalize_file_basename,
    suggest_available_base,
)
from ..paths import PathError
from ..schemas import DownloadCreate, DownloadListOut, DownloadOut

router = APIRouter(prefix="/api/downloads", tags=["downloads"])


def _ensure_destination(storage, rel_path: str) -> str:
    try:
        return storage.validate_location_dir(rel_path)
    except PathError as exc:
        raise HTTPException(
            status_code=409, detail=f"Папка назначения недоступна: {exc.message}"
        ) from exc


@router.post("", response_model=DownloadOut, status_code=201)
async def create_download(payload: DownloadCreate, request: Request) -> dict:
    db = request.app.state.db
    storage = request.app.state.storage
    manager = request.app.state.manager
    location = db.get_location(payload.location_id)
    if location is None:
        raise HTTPException(status_code=404, detail="Локация не найдена.")
    normalized_path = _ensure_destination(storage, location["rel_path"])
    try:
        custom_filename = normalize_file_basename(
            payload.filename, strip_extensions=MEDIA_EXTENSIONS
        )
    except FilenameValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    conflict_policy = "fail"
    if custom_filename:
        try:
            _, dest_dir = storage.resolve_dir(normalized_path)
        except PathError as exc:
            raise HTTPException(
                status_code=409, detail=f"Папка назначения недоступна: {exc.message}"
            ) from exc
        extensions = extensions_for_mode(payload.mode)
        existing = find_conflicting_file(dest_dir, custom_filename, extensions)
        if existing:
            if payload.on_conflict == "fail":
                suggested = suggest_available_base(dest_dir, custom_filename, extensions)
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "file_exists",
                        "message": f"Файл «{existing}» уже существует.",
                        "existing": existing,
                        "suggested": suggested,
                        "location_name": location["name"],
                    },
                )
            conflict_policy = payload.on_conflict

    job = db.create_job(
        url=payload.url,
        mode=payload.mode,
        max_height=payload.max_height if payload.mode == "video" else None,
        location_id=location["id"],
        location_name=location["name"],
        rel_path=normalized_path,
        custom_filename=custom_filename,
        conflict_policy=conflict_policy,
    )
    manager.notify()
    return job


@router.get("", response_model=DownloadListOut)
def list_downloads(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    db = request.app.state.db
    return {
        "active": db.list_active_jobs(),
        "unresolved_errors": db.list_unresolved_errors(),
        "finished": db.list_finished_jobs(limit, offset),
        "finished_total": db.count_finished_jobs(),
        "limit": limit,
        "offset": offset,
    }


@router.post("/{job_id}/cancel", response_model=DownloadOut)
async def cancel_download(job_id: int, request: Request) -> dict:
    return request.app.state.manager.cancel_job(job_id)


@router.post("/{job_id}/retry", response_model=DownloadOut, status_code=201)
async def retry_download(job_id: int, request: Request) -> dict:
    return request.app.state.manager.retry_job(job_id)


@router.post("/{job_id}/dismiss", response_model=DownloadOut)
async def dismiss_download(job_id: int, request: Request) -> dict:
    return request.app.state.manager.dismiss_job(job_id)
