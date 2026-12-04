"""HTTP-шар: маршрути, health без виклику моделі, сторінка UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .documents import ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, extract_document
from .errors import AppError
from .models import ChecklistCreate, ChecklistUpdate
from .observability import RequestIdMiddleware, log_event, setup_logging
from .service import MAX_CHARS, MIN_CHARS, SAMPLE_TEXT, ChecklistService
from .settings import get_settings
from .storage import Storage

TEMPLATES = Path(__file__).parent / "templates"
STATIC = Path(__file__).parent / "static"


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging()
    storage = Storage(settings.sqlite_path)
    service = ChecklistService(storage, settings)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Генератор чек-листа задач і дедлайнів із хаотичного ТЗ.",
    )
    app.state.service = service
    app.add_middleware(RequestIdMiddleware)

    if STATIC.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        rid = getattr(request.state, "request_id", exc.request_id or "")
        log_event("http_error", request_id=rid, kind=exc.kind, retryable=exc.retryable, path=str(request.url.path))
        headers = {}
        if exc.retry_after:
            headers["Retry-After"] = str(exc.retry_after)
        status = exc.status_code if exc.status_code != 499 else 400
        return JSONResponse(exc.to_dict(rid), status_code=status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _valid(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/"):
            rid = getattr(request.state, "request_id", "")
            return JSONResponse(
                {
                    "kind": "validation",
                    "message": "Перевірте поля запиту.",
                    "retryable": False,
                    "request_id": rid,
                    "fields": [
                        {"loc": list(e.get("loc", [])), "msg": e.get("msg")}
                        for e in exc.errors()
                    ],
                },
                status_code=400,
            )
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(Exception)
    async def _internal(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, (HTTPException, StarletteHTTPException, AppError, RequestValidationError)):
            raise exc
        rid = getattr(request.state, "request_id", "")
        log_event("http_error", request_id=rid, kind="internal", path=str(request.url.path))
        return JSONResponse(
            {"kind": "internal", "message": "Внутрішня помилка. Спробуйте пізніше.", "retryable": True, "request_id": rid},
            status_code=500,
        )

    def _svc() -> ChecklistService:
        return app.state.service

    def _rid(request: Request) -> str:
        return getattr(request.state, "request_id", "")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        html = (TEMPLATES / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(html)

    @app.get("/api/health")
    async def health() -> dict:
        return _svc().health()

    @app.get("/api/example")
    async def example() -> dict:
        return {
            "min_chars": MIN_CHARS,
            "max_chars": MAX_CHARS,
            "sample_text": SAMPLE_TEXT,
            "sample_project": "Акція до п'ятниці",
            "upload_extensions": sorted(ALLOWED_EXTENSIONS),
            "upload_max_bytes": MAX_UPLOAD_BYTES,
        }

    @app.post("/api/documents/extract")
    async def extract_upload(
        request: Request,
        file: UploadFile = File(...),
    ):
        """Витягти текст з .txt / .md / .docx і повернути для вставки в нотатку."""
        rid = _rid(request)
        raw = await file.read()
        doc = extract_document(file.filename or "upload.txt", raw)
        log_event(
            "document_extracted",
            request_id=rid,
            filename=doc.filename,
            chars=doc.chars,
            truncated=doc.truncated,
        )
        return {
            "filename": doc.filename,
            "text": doc.text,
            "chars": doc.chars,
            "truncated": doc.truncated,
            "request_id": rid,
        }

    @app.post("/api/checklists")
    async def create(
        request: Request,
        body: ChecklistCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        out, status = _svc().create(body, request_id=_rid(request), idempotency_key=idempotency_key)
        return JSONResponse(out.model_dump(mode="json"), status_code=status)

    @app.get("/api/checklists/{checklist_id}")
    async def get_one(checklist_id: str, request: Request):
        return _svc().get(checklist_id, request_id=_rid(request))

    @app.get("/api/checklists/{checklist_id}/versions")
    async def versions(checklist_id: str):
        return _svc().versions(checklist_id)

    @app.get("/api/checklists/{checklist_id}/versions/{n}")
    async def one_version(checklist_id: str, n: int, request: Request):
        return _svc().get_version(checklist_id, n, request_id=_rid(request))

    @app.put("/api/checklists/{checklist_id}")
    async def update(checklist_id: str, body: ChecklistUpdate, request: Request):
        return _svc().update(checklist_id, body, request_id=_rid(request))

    @app.post("/api/checklists/{checklist_id}/retry")
    async def retry(
        checklist_id: str,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        out, status = _svc().retry(checklist_id, request_id=_rid(request), idempotency_key=idempotency_key)
        return JSONResponse(out.model_dump(mode="json"), status_code=status)

    return app


app = create_app()