"""Шлюз: таймаути, спроби, кеш, бюджет, вартість, журнал."""

from __future__ import annotations

import logging
import os
import queue
import random
import threading
import time
from typing import Callable

from dotenv import load_dotenv

from . import budget, cache, costs, drafting
from .providers.base import Provider, ProviderError, Request, Result
from .providers.mock import MockProvider
from .providers.openai_compat import OpenAICompatProvider

load_dotenv()
log = logging.getLogger("app.gateway")

PROVIDER = os.getenv("LLM_PROVIDER", "openai")
FALLBACK = os.getenv("LLM_FALLBACK", "none")
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
IDLE_TIMEOUT = float(os.getenv("LLM_IDLE_TIMEOUT", "8"))
TOTAL_TIMEOUT = float(os.getenv("LLM_TOTAL_TIMEOUT", "45"))
MAX_ATTEMPTS = int(os.getenv("LLM_MAX_ATTEMPTS", "3"))
BACKOFF_BASE = float(os.getenv("LLM_BACKOFF_BASE", "0.5"))
BACKOFF_MAX = float(os.getenv("LLM_BACKOFF_MAX", "8"))
MAX_CONCURRENT = int(os.getenv("LLM_MAX_CONCURRENT", "2"))
MODEL = os.getenv("LLM_MODEL")
TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.3"))
MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "600"))
BASE_URL = os.getenv("LLM_BASE_URL", "")
API_KEY = os.getenv("LLM_API_KEY", "")

_slot = threading.Semaphore(MAX_CONCURRENT)


def settings() -> dict:
    return {
        "provider": PROVIDER,
        "fallback": FALLBACK,
        "model": MODEL,
        "timeout": TIMEOUT,
        "idle_timeout": IDLE_TIMEOUT,
        "total_timeout": TOTAL_TIMEOUT,
        "max_attempts": MAX_ATTEMPTS,
        "max_concurrent": MAX_CONCURRENT,
    }


def make_provider(name: str) -> Provider:
    if name == "mock":
        return MockProvider()
    model = MODEL if name == "openai" else name
    return OpenAICompatProvider(BASE_URL, API_KEY, model or "", TIMEOUT)


def _backoff(attempt_index: int, retry_after: float | None) -> float:
    delay = min(BACKOFF_MAX, BACKOFF_BASE * (2 ** attempt_index)) * random.uniform(0.5, 1.5)
    if retry_after is not None:
        delay = max(delay, retry_after)
    return delay


def _meta(request: Request) -> dict:
    m = request.metadata or {}
    return {
        "request_id": m.get("request_id"),
        "draft_id": m.get("draft_id"),
        "client": m.get("client"),
        "prompt_version": m.get("prompt_version") or getattr(drafting, "PROMPT_VERSION", None),
        "http_request_id": m.get("http_request_id"),
    }


def _stream_once(
    provider: Provider,
    request: Request,
    on_delta: Callable[[str], None],
    is_cancelled: Callable[[], bool],
    deadline: float,
) -> Result:
    chunks: queue.Queue = queue.Queue()

    def reader() -> None:
        try:
            for chunk in provider.stream(request):
                chunks.put(("ok", chunk))
            chunks.put(("end", None))
        except Exception as exc:  # noqa: BLE001
            chunks.put(("err", exc))

    worker = threading.Thread(target=reader, daemon=True)
    worker.start()
    started = time.monotonic()
    last = started
    got_text = False
    parts: list[str] = []
    usage = None
    finish = None
    model = request.model or getattr(provider, "model", MODEL) or provider.name

    while True:
        if is_cancelled():
            raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
        now = time.monotonic()
        if now >= deadline:
            raise ProviderError("timeout", "Не встигли за бюджет часу всього запиту.", retryable=False)
        attempt_left = TIMEOUT - (now - started)
        idle_left = IDLE_TIMEOUT - (now - last)
        total_left = deadline - now
        wait = min(attempt_left, idle_left, total_left)
        if wait <= 0:
            if attempt_left <= 0 and not got_text:
                raise ProviderError("timeout", "Не дочекалися відповіді моделі (таймаут спроби).", retryable=True)
            if idle_left <= 0:
                raise ProviderError("timeout", "Потік замовк (таймаут бездіяльності).", retryable=True)
            raise ProviderError("timeout", "Не встигли за бюджет часу всього запиту.", retryable=False)
        try:
            kind, payload = chunks.get(timeout=wait)
        except queue.Empty:
            now = time.monotonic()
            if now >= deadline:
                raise ProviderError("timeout", "Не встигли за бюджет часу всього запиту.", retryable=False)
            if (now - started) >= TIMEOUT and not got_text:
                raise ProviderError("timeout", "Не дочекалися відповіді моделі (таймаут спроби).", retryable=True)
            raise ProviderError("timeout", "Потік замовк (таймаут бездіяльності).", retryable=True)

        if kind == "err":
            if isinstance(payload, ProviderError):
                raise payload
            raise ProviderError(
                "unknown",
                "Невідомий збій провайдера.",
                retryable=False,
                detail=type(payload).__name__,
            ) from payload
        if kind == "end":
            break
        chunk = payload
        last = time.monotonic()
        if chunk.usage:
            usage = chunk.usage
        if chunk.finish_reason:
            finish = chunk.finish_reason
        if chunk.text:
            got_text = True
            parts.append(chunk.text)
            on_delta(chunk.text)

    text = "".join(parts)
    cost, estimated = costs.estimate(usage, provider=provider.name, model=model, text=text)
    return Result(
        text=text,
        provider=provider.name,
        model=model,
        usage=usage,
        finish_reason=finish,
        elapsed=time.monotonic() - started,
        cost=cost,
        cost_estimated=estimated,
    )


def _run_provider(
    provider: Provider,
    request: Request,
    on_delta: Callable[[str], None],
    on_status: Callable[[dict], None],
    is_cancelled: Callable[[], bool],
    deadline: float,
    *,
    fallback: bool,
) -> Result:
    last_error: ProviderError | None = None
    emitted = False
    meta = _meta(request)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        if is_cancelled():
            raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
        if time.monotonic() >= deadline:
            break

        # бюджет перед платним викликом
        try:
            budget.check()
        except budget.BudgetExceeded as exc:
            raise ProviderError(
                "budget",
                f"Денний ліміт витрат вичерпано. Відновиться {exc.resets_at}.",
                retryable=False,
                detail=f"spent={exc.spent:.4f} limit={exc.limit}",
            ) from exc

        if emitted:
            on_status({
                "status": "running",
                "attempt": attempt,
                "provider": provider.name,
                "fallback": fallback,
                "reset": True,
                "detail": "нова спроба — текст з початку",
            })
            emitted = False
        else:
            on_status({
                "status": "running",
                "attempt": attempt,
                "provider": provider.name,
                "fallback": fallback,
                "detail": f"спроба {attempt} з {MAX_ATTEMPTS}",
            })

        log.info(
            "llm.attempt",
            extra={
                **meta,
                "attempt": attempt,
                "provider": provider.name,
                "fallback": fallback,
                "model": request.model or getattr(provider, "model", None),
            },
        )

        collected: list[str] = []
        t0 = time.perf_counter()

        def capture(delta: str) -> None:
            collected.append(delta)
            on_delta(delta)

        try:
            result = _stream_once(provider, request, capture, is_cancelled, deadline)
            result.fallback = fallback
            # облік вартості
            if result.cost is not None:
                budget.record(result.cost)
            duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            log.info(
                "llm.success",
                extra={
                    **meta,
                    "attempt": attempt,
                    "provider": result.provider,
                    "model": result.model,
                    "fallback": fallback,
                    "duration_ms": duration_ms,
                    "prompt_tokens": (result.usage or {}).get("prompt_tokens"),
                    "completion_tokens": (result.usage or {}).get("completion_tokens"),
                    "cost": result.cost,
                    "cost_estimated": result.cost_estimated,
                    "cached": False,
                },
            )
            return result
        except ProviderError as exc:
            last_error = exc
            emitted = bool(collected)
            duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            level = logging.WARNING if exc.retryable else logging.ERROR
            log.log(
                level,
                "llm.fail",
                extra={
                    **meta,
                    "attempt": attempt,
                    "provider": provider.name,
                    "fallback": fallback,
                    "kind": exc.kind,
                    "retryable": exc.retryable,
                    "duration_ms": duration_ms,
                    "detail": exc.detail,
                },
            )
            if exc.kind in ("cancelled", "budget") or not exc.retryable:
                raise
            if attempt >= MAX_ATTEMPTS:
                break
            delay = _backoff(attempt - 1, exc.retry_after)
            if time.monotonic() + delay >= deadline:
                break
            on_status({
                "status": "running",
                "attempt": attempt,
                "provider": provider.name,
                "fallback": fallback,
                "detail": f"пауза {delay:.1f} с перед наступною спробою",
            })
            slept = 0.0
            while slept < delay:
                if is_cancelled():
                    raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
                step = min(0.05, delay - slept)
                time.sleep(step)
                slept += step

    if last_error is None:
        last_error = ProviderError("timeout", "Не встигли за бюджет часу всього запиту.", retryable=False)
    raise last_error


def generate(
    request: Request,
    on_delta: Callable[[str], None],
    on_status: Callable[[dict], None],
    is_cancelled: Callable[[], bool],
) -> Result:
    meta = _meta(request)
    prompt_version = meta.get("prompt_version") or getattr(drafting, "PROMPT_VERSION", "v0")
    fresh = bool((request.metadata or {}).get("fresh"))

    # --- кеш ---
    cache_key = cache.make_key(request, prompt_version)
    if fresh:
        cache.note_bypass()
        log.info("cache.bypass", extra={**meta, "reason": "fresh"})
    else:
        cached = cache.get(cache_key)
        if cached is not None:
            log.info(
                "cache.hit",
                extra={
                    **meta,
                    "provider": cached.provider,
                    "model": cached.model,
                    "cost": cached.cost,
                },
            )
            on_status({
                "status": "running",
                "provider": cached.provider,
                "fallback": cached.fallback,
                "cached": True,
                "detail": "з кешу",
            })
            # віддаємо текст одним шматком
            if cached.text:
                on_delta(cached.text)
            cached.cached = True
            return cached

    deadline = time.monotonic() + TOTAL_TIMEOUT
    primary = make_provider(PROVIDER)
    on_status({
        "status": "queued",
        "provider": primary.name,
        "fallback": False,
        "detail": "чекаємо місце серед одночасних звертань",
    })
    wait_left = max(0.05, deadline - time.monotonic())
    acquired = _slot.acquire(timeout=wait_left)
    if not acquired:
        raise ProviderError(
            "unavailable",
            "Забагато одночасних звертань до моделі. Спробуйте ще раз.",
            retryable=True,
        )
    try:
        if is_cancelled():
            raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
        try:
            result = _run_provider(
                primary, request, on_delta, on_status, is_cancelled, deadline, fallback=False
            )
        except ProviderError as exc:
            if exc.kind in ("cancelled", "budget"):
                raise
            name = (FALLBACK or "none").strip()
            if name in ("", "none") or name == PROVIDER:
                raise
            log.warning(
                "llm.fallback",
                extra={**meta, "from_kind": exc.kind, "fallback_provider": name},
            )
            on_status({
                "status": "running",
                "provider": name,
                "fallback": True,
                "reset": True,
                "detail": "запасний варіант",
            })
            fallback = make_provider(name)
            result = _run_provider(
                fallback, request, on_delta, on_status, is_cancelled, deadline, fallback=True
            )
            result.provider = fallback.name
            result.fallback = True

        # запис у кеш (і після fallback теж)
        if result.text and not result.cached:
            cache.put(cache_key, result)
            log.info("cache.put", extra={**meta, "provider": result.provider})
        return result
    finally:
        _slot.release()
