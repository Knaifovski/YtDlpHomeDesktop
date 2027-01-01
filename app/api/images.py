"""Saving images pasted from the clipboard."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..images import (
    ImageValidationError,
    decode_image_payload,
    normalize_image_basename,
)
from ..paths import PathError
from ..schemas import ImageCreate, ImageOut

router = APIRouter(prefix="/api/images", tags=["images"])


@router.post("", response_model=ImageOut, status_code=201)
def save_image(payload: ImageCreate, request: Request) -> dict:
    db = request.app.state.db
    storage = request.app.state.storage
    settings = request.app.state.settings

    location = db.get_location(payload.location_id)
    if location is None:
        raise HTTPException(status_code=404, detail="Локация не найдена.")
    try:
        raw, mime, extension = decode_image_payload(
            payload.data_base64, settings.max_image_bytes
        )
        base_name = normalize_image_basename(payload.filename)
    except ImageValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    try:
        output_file, filename = storage.save_image(
            location["rel_path"], raw, base_name, extension
        )
    except PathError as exc:
        raise HTTPException(
            status_code=409, detail=f"Папка назначения недоступна: {exc.message}"
        ) from exc

    return {
        "output_file": output_file,
        "filename": filename,
        "size": len(raw),
        "mime": mime,
        "location_id": location["id"],
        "location_name": location["name"],
        "rel_path": location["rel_path"],
    }
