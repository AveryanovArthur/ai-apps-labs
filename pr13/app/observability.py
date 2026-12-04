"""Наскрізний request_id і JSONL-журнал без секретів, тексту користувача та ПДн."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from typing import Any
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from .settings import get_settings

ALLOWED = {
    "event",
    "request_id",
    "path",
    "method",
    "status",
    "kind",
    "origin",
    "cached",
    "provider_kind",
    "circuit",
    "stage",
    "latency_ms",
    "prompt_tokens",
    "completion_tokens",
    "prompt_version",
    "schema_version",
    "owner_hash",
    "retryable",
    "attempt",
    "checklist_id",
}

_SECRET_KEYS = {"authorization", "api_key", "llm_api_key", "password", "token", "secret"}


class JsonlFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {"level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        extra = getattr(record, "payload", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if k in ALLOWED:
                    payload[k] = v
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> logging.Logger:
    settings = get_settings()
    logger = logging.getLogger("checklist")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    settings.log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        settings.log_path,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(JsonlFormatter())
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def log_event(event: str, **fields: Any) -> None:
    logger = setup_logging()
    clean = {k: v for k, v in fields.items() if k in ALLOWED and k.lower() not in _SECRET_KEYS}
    clean["event"] = event
    logger.info(event, extra={"payload": clean})


def new_request_id() -> str:
    return str(uuid4())


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or new_request_id()
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response
