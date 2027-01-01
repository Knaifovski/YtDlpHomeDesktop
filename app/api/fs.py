"""Folder browser endpoints confined to the downloads root."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..schemas import FsResponse, MkdirRequest

router = APIRouter(prefix="/api/fs", tags=["filesystem"])


@router.get("", response_model=FsResponse)
def browse_folder(request: Request, path: str = "") -> dict:
    return request.app.state.storage.browse(path)


@router.post("/mkdir", response_model=FsResponse, status_code=201)
def create_folder(payload: MkdirRequest, request: Request) -> dict:
    return request.app.state.storage.mkdir(payload.path, payload.name)
