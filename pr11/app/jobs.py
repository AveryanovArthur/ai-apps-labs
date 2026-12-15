"""Фонові задачі: реєстр, події, fresh, request_id, cost/cached."""

from __future__ import annotations

import contextvars
import datetime
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Iterator

from . import drafting, gateway, telemetry
from .providers.base import ProviderError, Result

log = logging.getLogger("app.jobs")
TERMINAL = {"done", "failed", "cancelled"}
KEEP = 80


class DraftNotFound(Exception):
    pass


class CannotCancel(Exception):
    def __init__(self, draft: "Draft") -> None:
        super().__init__(f"чернетку {draft.draft_id} вже завершено ({draft.status})")
        self.draft = draft


@dataclass
class Draft:
    draft_id: str
    request_id: str
    client: str
    status: str = "queued"
    text: str = ""
    attempts: int = 0
    provider: str | None = None
    model: str | None = None
    fallback: bool = False
    error: dict | None = None
    usage: dict | None = None
    elapsed: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    events: list[dict] = field(default_factory=list)
    # ПР11
    cached: bool = False
    cost: float | None = None
    cost_estimated: bool = False
    http_request_id: str | None = None


_drafts: dict[str, Draft] = {}
_order: list[str] = []
_lock = threading.RLock()
_changed = threading.Condition(_lock)
_flags: dict[str, threading.Event] = {}


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def new_draft(request_id: str, client: str, http_request_id: str | None = None) -> Draft:
    draft = Draft(
        draft_id=uuid.uuid4().hex[:8],
        request_id=request_id,
        client=client,
        created_at=_now(),
        updated_at=_now(),
        http_request_id=http_request_id,
    )
    with _lock:
        _drafts[draft.draft_id] = draft
        _order.insert(0, draft.draft_id)
        extra = _order[KEEP:]
        _order[:] = _order[:KEEP]
        for old in extra:
            _drafts.pop(old, None)
            _flags.pop(old, None)
    return draft


def get(draft_id: str) -> Draft | None:
    with _lock:
        return _drafts.get(draft_id)


def list_drafts(limit: int = 50) -> list[Draft]:
    with _lock:
        return [_drafts[i] for i in _order[:limit] if i in _drafts]


def emit(draft: Draft, event: str, data: dict | None = None) -> None:
    with _changed:
        draft.events.append({"id": len(draft.events) + 1, "event": event, "data": data or {}})
        draft.updated_at = _now()
        _changed.notify_all()


def subscribe(draft_id: str, since: int = 0, heartbeat: float = 15.0) -> Iterator[dict | None]:
    while True:
        with _changed:
            draft = _drafts.get(draft_id)
            if draft is None:
                return
            pending = draft.events[since:]
            if not pending:
                if draft.status in TERMINAL:
                    return
                _changed.wait(timeout=heartbeat)
                pending = draft.events[since:]
        if not pending:
            yield None
            continue
        for event in pending:
            yield event
        since += len(pending)


def _run(draft: Draft, sample: dict, flag: threading.Event, fresh: bool) -> None:
    started = time.perf_counter()
    first_token: float | None = None
    http_rid = draft.http_request_id

    def is_cancelled() -> bool:
        return flag.is_set()

    def on_delta(text: str) -> None:
        nonlocal first_token
        with _lock:
            if draft.status == "cancelled":
                return
            if first_token is None:
                first_token = time.perf_counter() - started
                draft.elapsed["first_token"] = round(first_token, 3)
            draft.text += text
            draft.status = "running"
        emit(draft, "delta", {"text": text})

    def on_status(info: dict) -> None:
        with _lock:
            if draft.status == "cancelled":
                return
            if info.get("reset"):
                draft.text = ""
            if info.get("status"):
                draft.status = info["status"]
            if "attempt" in info:
                draft.attempts = int(info["attempt"])
            if info.get("provider"):
                draft.provider = info["provider"]
            if info.get("model"):
                draft.model = info["model"]
            if "fallback" in info:
                draft.fallback = bool(info["fallback"])
            if info.get("cached"):
                draft.cached = True
        emit(draft, "status", info)

    def finish_cancelled() -> None:
        with _lock:
            draft.status = "cancelled"
            draft.elapsed["total"] = round(time.perf_counter() - started, 3)
        log.info(
            "draft.cancelled",
            extra={
                "draft_id": draft.draft_id,
                "request_id": draft.request_id,
                "client": draft.client,
                "http_request_id": http_rid,
            },
        )
        emit(draft, "cancelled", {})

    try:
        request = drafting.build_request(
            sample,
            fresh=fresh,
            draft_id=draft.draft_id,
            http_request_id=http_rid,
            client=draft.client,
        )
        result: Result = gateway.generate(request, on_delta, on_status, is_cancelled)
        if flag.is_set():
            finish_cancelled()
            return
        warnings = drafting.check(result.text, sample)
        with _lock:
            if draft.status == "cancelled" or flag.is_set():
                draft.status = "cancelled"
                emit(draft, "cancelled", {})
                return
            draft.status = "done"
            draft.text = result.text
            draft.provider = result.provider
            draft.model = result.model
            draft.usage = result.usage
            draft.fallback = draft.fallback or result.fallback
            draft.warnings = warnings
            draft.cached = bool(result.cached)
            draft.cost = result.cost
            draft.cost_estimated = bool(result.cost_estimated)
            draft.elapsed["total"] = round(time.perf_counter() - started, 3)
            payload = {
                "text": draft.text,
                "provider": draft.provider,
                "model": draft.model,
                "usage": draft.usage,
                "elapsed": dict(draft.elapsed),
                "attempts": draft.attempts,
                "fallback": draft.fallback,
                "warnings": warnings,
                "cached": draft.cached,
                "cost": draft.cost,
                "cost_estimated": draft.cost_estimated,
            }
        log.info(
            "draft.done",
            extra={
                "draft_id": draft.draft_id,
                "request_id": draft.request_id,
                "client": draft.client,
                "http_request_id": http_rid,
                "provider": draft.provider,
                "model": draft.model,
                "attempts": draft.attempts,
                "fallback": draft.fallback,
                "cached": draft.cached,
                "cost": draft.cost,
                "cost_estimated": draft.cost_estimated,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "prompt_version": getattr(drafting, "PROMPT_VERSION", None),
            },
        )
        emit(draft, "done", payload)
    except ProviderError as exc:
        if exc.kind == "cancelled" or flag.is_set():
            finish_cancelled()
            return
        with _lock:
            if draft.status == "cancelled":
                return
            draft.status = "failed"
            draft.error = {
                "kind": exc.kind,
                "message": exc.message,
                "retryable": exc.retryable,
                "request_id": http_rid,
            }
            draft.elapsed["total"] = round(time.perf_counter() - started, 3)
        log.error(
            "draft.failed",
            extra={
                "draft_id": draft.draft_id,
                "request_id": draft.request_id,
                "client": draft.client,
                "http_request_id": http_rid,
                "kind": exc.kind,
                "retryable": exc.retryable,
            },
        )
        emit(draft, "error", dict(draft.error))
    except Exception:
        log.exception("непередбачений збій чернетки %s", draft.draft_id)
        if flag.is_set():
            finish_cancelled()
            return
        with _lock:
            if draft.status == "cancelled":
                return
            draft.status = "failed"
            draft.error = {
                "kind": "unknown",
                "message": "Внутрішня помилка генерації. Спробуйте ще раз.",
                "retryable": True,
                "request_id": http_rid,
            }
            draft.elapsed["total"] = round(time.perf_counter() - started, 3)
        emit(draft, "error", dict(draft.error))


def start(sample: dict, client: str, fresh: bool = False) -> Draft:
    http_rid = telemetry.request_id_var.get()
    draft = new_draft(sample["id"], client, http_request_id=http_rid)
    flag = threading.Event()
    with _lock:
        _flags[draft.draft_id] = flag
    log.info(
        "draft.created",
        extra={
            "draft_id": draft.draft_id,
            "request_id": draft.request_id,
            "client": client,
            "fresh": fresh,
            "http_request_id": http_rid,
        },
    )
    emit(draft, "status", {"status": "queued", "detail": "замовлено, генерація у фоні"})
    # копіюємо контекст, щоб request_id був у фоновому потоці
    ctx = contextvars.copy_context()
    threading.Thread(
        target=ctx.run,
        args=(_run, draft, sample, flag, fresh),
        daemon=True,
        name=f"draft-{draft.draft_id}",
    ).start()
    return draft


def cancel(draft_id: str) -> Draft:
    with _lock:
        draft = _drafts.get(draft_id)
        if draft is None:
            raise DraftNotFound(draft_id)
        if draft.status in TERMINAL:
            raise CannotCancel(draft)
        flag = _flags.get(draft_id)
        if flag:
            flag.set()
        draft.status = "cancelled"
    emit(draft, "cancelled", {})
    return draft
