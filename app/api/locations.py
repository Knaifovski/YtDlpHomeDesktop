"""Locations CRUD endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from ..db import DuplicateLocationName
from ..schemas import LocationCreate, LocationOut, LocationUpdate

router = APIRouter(prefix="/api/locations", tags=["locations"])


@router.get("", response_model=list[LocationOut])
def list_locations(request: Request) -> list[dict]:
    return request.app.state.db.list_locations()


@router.post("", response_model=LocationOut, status_code=201)
def create_location(payload: LocationCreate, request: Request) -> dict:
    db = request.app.state.db
    storage = request.app.state.storage
    normalized_path = storage.validate_location_dir(payload.rel_path)
    try:
        return db.create_location(payload.name, normalized_path)
    except DuplicateLocationName as exc:
        raise HTTPException(
            status_code=409, detail="Локация с таким названием уже существует."
        ) from exc


@router.put("/{location_id}", response_model=LocationOut)
def update_location(location_id: int, payload: LocationUpdate, request: Request) -> dict:
    db = request.app.state.db
    storage = request.app.state.storage
    if db.get_location(location_id) is None:
        raise HTTPException(status_code=404, detail="Локация не найдена.")
    normalized_path = storage.validate_location_dir(payload.rel_path)
    try:
        updated = db.update_location(location_id, payload.name, normalized_path)
    except DuplicateLocationName as exc:
        raise HTTPException(
            status_code=409, detail="Локация с таким названием уже существует."
        ) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Локация не найдена.")
    return updated


@router.delete("/{location_id}", status_code=204)
def delete_location(location_id: int, request: Request) -> Response:
    db = request.app.state.db
    if not db.delete_location(location_id):
        raise HTTPException(status_code=404, detail="Локация не найдена.")
    return Response(status_code=204)
