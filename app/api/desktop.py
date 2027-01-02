"""Desktop-only endpoints. Return 404 when the app runs as a server."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from desktop import autostart

from ..cookies import CookiesError, read_cookie_file
from ..desktop import DesktopContext, DesktopError
from ..schemas import (
    DesktopAutostartUpdate,
    DesktopCookiesFileImport,
    DesktopCookiesUpdate,
    DesktopRootUpdate,
    DesktopTrayUpdate,
)

router = APIRouter(prefix="/api/desktop", tags=["desktop"])


def _context(request: Request) -> DesktopContext:
    context = getattr(request.app.state, "desktop", None)
    if context is None:
        raise HTTPException(status_code=404, detail="Десктопный режим недоступен.")
    return context


def _payload(context: DesktopContext) -> dict:
    data = context.state()
    data["autostart"] = autostart.state()
    return data


@router.get("")
def desktop_state(request: Request) -> dict:
    return _payload(_context(request))


@router.put("/root")
def desktop_set_root(payload: DesktopRootUpdate, request: Request) -> dict:
    context = _context(request)
    try:
        context.set_root(
            payload.path,
            storage=request.app.state.storage,
            db=request.app.state.db,
            settings=request.app.state.settings,
        )
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)


@router.post("/complete")
def desktop_complete_setup(request: Request) -> dict:
    context = _context(request)
    try:
        context.complete_setup()
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)


@router.put("/tray")
def desktop_set_tray(payload: DesktopTrayUpdate, request: Request) -> dict:
    context = _context(request)
    try:
        context.set_tray_enabled(payload.enabled)
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    tray = getattr(request.app.state, "tray", None)
    if tray is not None:
        try:
            tray.set_enabled(payload.enabled)
        except Exception:
            pass
    return _payload(context)


@router.put("/autostart")
def desktop_set_autostart(payload: DesktopAutostartUpdate, request: Request) -> dict:
    context = _context(request)
    try:
        if payload.enabled:
            autostart.enable()
        else:
            autostart.disable()
    except autostart.AutostartError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)


@router.put("/cookies")
def desktop_set_cookies(payload: DesktopCookiesUpdate, request: Request) -> dict:
    context = _context(request)
    try:
        context.set_cookies(
            payload.source,
            payload.browser,
            payload.profile,
            settings=request.app.state.settings,
        )
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)


@router.post("/cookies/file")
def desktop_import_cookies_file(
    payload: DesktopCookiesFileImport, request: Request
) -> dict:
    context = _context(request)
    try:
        data = read_cookie_file(payload.path)
        context.import_cookies_file(data, settings=request.app.state.settings)
    except CookiesError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)


@router.delete("/cookies/file")
def desktop_delete_cookies_file(request: Request) -> dict:
    context = _context(request)
    try:
        context.delete_cookies_file(settings=request.app.state.settings)
    except DesktopError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _payload(context)
