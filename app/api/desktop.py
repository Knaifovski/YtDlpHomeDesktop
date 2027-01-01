"""Desktop-only endpoints. Return 404 when the app runs as a server."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..desktop import DesktopContext, DesktopError
from ..schemas import DesktopRootUpdate

router = APIRouter(prefix="/api/desktop", tags=["desktop"])


def _context(request: Request) -> DesktopContext:
    context = getattr(request.app.state, "desktop", None)
    if context is None:
        raise HTTPException(status_code=404, detail="Десктопный режим недоступен.")
    return context


@router.get("")
def desktop_state(request: Request) -> dict:
    return _context(request).state()


@router.put("/root")
def desktop_set_root(payload: DesktopRootUpdate, request: Request) -> dict:
    context = _context(request)
    try:
        return context.set_root(
            payload.path,
            storage=request.app.state.storage,
            db=request.app.state.db,
            settings=request.app.state.settings,
        )
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/complete")
def desktop_complete_setup(request: Request) -> dict:
    context = _context(request)
    try:
        return context.complete_setup()
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
