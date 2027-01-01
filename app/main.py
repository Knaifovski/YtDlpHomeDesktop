"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import desktop, downloads, fs, images, locations
from .config import Settings
from .db import Database, DuplicateLocationName
from .downloader import DownloadManager, JobActionError, configure_logging
from .paths import PathError, Storage

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

logger = logging.getLogger("ytdlp_home.main")


def format_validation_error(exc: RequestValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Некорректный запрос."
    first = errors[0]
    location = [
        str(part)
        for part in first.get("loc", ())
        if part not in ("body", "query", "path", "header")
    ]
    field = location[-1] if location else ""
    error_type = first.get("type", "")
    message = str(first.get("msg", ""))
    if message.startswith("Value error, "):
        message = message[len("Value error, ") :]
    if error_type == "missing":
        return f"Поле «{field}» обязательно."
    if error_type == "json_invalid":
        return "Некорректный JSON в запросе."
    if error_type == "int_parsing":
        return f"Поле «{field}» должно быть целым числом."
    if error_type == "greater_than_equal":
        return f"Поле «{field}»: значение слишком мало."
    if error_type == "less_than_equal":
        return f"Поле «{field}»: значение слишком велико."
    return message or "Некорректный запрос."


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the FastAPI app. Safe to import without touching the filesystem."""

    configure_logging()
    resolved_settings = settings or Settings.from_env()
    db = Database(resolved_settings.db_path)
    storage = Storage(resolved_settings.downloads_dir)
    manager = DownloadManager(resolved_settings, db, storage)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init()
        storage.ensure_root()
        try:
            storage.ensure_temp_root()
        except (PathError, OSError) as exc:
            logger.warning("Service temp directory is not available yet: %s", exc)
        await manager.start()
        try:
            yield
        finally:
            await manager.stop()

    application = FastAPI(
        title="YtDlpForHomeServer",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.db = db
    application.state.storage = storage
    application.state.manager = manager
    application.state.desktop = None

    @application.exception_handler(PathError)
    async def path_error_handler(_request: Request, exc: PathError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @application.exception_handler(DuplicateLocationName)
    async def duplicate_name_handler(
        _request: Request, _exc: DuplicateLocationName
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409, content={"detail": "Локация с таким названием уже существует."}
        )

    @application.exception_handler(JobActionError)
    async def job_action_error_handler(
        _request: Request, exc: JobActionError
    ) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": format_validation_error(exc)})

    application.include_router(locations.router)
    application.include_router(fs.router)
    application.include_router(downloads.router)
    application.include_router(images.router)
    application.include_router(desktop.router)

    @application.get("/healthz", include_in_schema=False)
    def healthz(request: Request) -> dict[str, str]:
        try:
            request.app.state.db.ping()
            request.app.state.storage.root_resolved()
        except Exception as exc:  # pragma: no cover - defensive health branch
            raise HTTPException(status_code=503, detail="Сервис недоступен.") from exc
        return {"status": "ok"}

    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return application


app = create_app()
