"""Шлюз: таймаути, спроби, одночасність, запасний варіант."""

from __future__ import annotations

import logging
import os
import queue
import random
import threading
import time
from typing import Callable

from dotenv import load_dotenv

from .providers.base import Provider, ProviderError, Request, Result
from .providers.mock import MockProvider
from .providers.openai_compat import OpenAICompatProvider

load_dotenv()
log = logging.getLogger("pr10.gateway")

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


def _stream_once(provider: Provider, request: Request, on_delta: Callable[[str], None],
                 is_cancelled: Callable[[], bool], deadline: float) -> Result:
    """Одна спроба streaming з таймаутом спроби й бездіяльності."""
    chunks: queue.Queue = queue.Queue()

    def reader() -> None:
        try:
            for chunk in provider.stream(request):
                chunks.put(("ok", chunk))
            chunks.put(("end", None))
        except Exception as exc:  # noqa: BLE001 — передаємо споживачеві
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
            raise ProviderError("unknown", "Невідомий збій провайдера.", retryable=False,
                                detail=type(payload).__name__) from payload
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
    return Result(text="".join(parts), provider=provider.name, model=model,
                  usage=usage, finish_reason=finish, elapsed=time.monotonic() - started)


def _run_provider(provider: Provider, request: Request, on_delta: Callable[[str], None],
                  on_status: Callable[[dict], None], is_cancelled: Callable[[], bool],
                  deadline: float, *, fallback: bool) -> Result:
    last_error: ProviderError | None = None
    emitted = False
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if is_cancelled():
            raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
        if time.monotonic() >= deadline:
            break
        if emitted:
            on_status({"status": "running", "attempt": attempt, "provider": provider.name,
                       "fallback": fallback, "reset": True, "detail": "нова спроба — текст з початку"})
            emitted = False
        else:
            on_status({"status": "running", "attempt": attempt, "provider": provider.name,
                       "fallback": fallback, "detail": f"спроба {attempt} з {MAX_ATTEMPTS}"})
        log.info("спроба %s/%s provider=%s fallback=%s", attempt, MAX_ATTEMPTS, provider.name, fallback)
        collected: list[str] = []

        def capture(delta: str) -> None:
            collected.append(delta)
            on_delta(delta)

        try:
            return _stream_once(provider, request, capture, is_cancelled, deadline)
        except ProviderError as exc:
            last_error = exc
            emitted = bool(collected)
            log.info("збій спроби %s kind=%s retryable=%s", attempt, exc.kind, exc.retryable)
            if exc.kind == "cancelled" or not exc.retryable:
                raise
            # Після показаного тексту повтор почався б спочатку — шлюз так і робить,
            # сторінка очищує поле за reset. Якщо бюджет не вміщує паузу — зупиняємось.
            if attempt >= MAX_ATTEMPTS:
                break
            delay = _backoff(attempt - 1, exc.retry_after)
            if time.monotonic() + delay >= deadline:
                log.info("Retry-After/пауза %.1f с не вміщується в бюджет — без повтору", delay)
                break
            on_status({"status": "running", "attempt": attempt, "provider": provider.name,
                       "fallback": fallback, "detail": f"пауза {delay:.1f} с перед наступною спробою"})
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


def generate(request: Request, on_delta: Callable[[str], None],
             on_status: Callable[[dict], None], is_cancelled: Callable[[], bool]) -> Result:
    deadline = time.monotonic() + TOTAL_TIMEOUT
    primary = make_provider(PROVIDER)
    on_status({"status": "queued", "provider": primary.name, "fallback": False,
               "detail": "чекаємо місце серед одночасних звертань"})
    wait_left = max(0.05, deadline - time.monotonic())
    acquired = _slot.acquire(timeout=wait_left)
    if not acquired:
        raise ProviderError("unavailable", "Забагато одночасних звертань до моделі. Спробуйте ще раз.",
                            retryable=True)
    try:
        if is_cancelled():
            raise ProviderError("cancelled", "Генерацію скасовано.", retryable=False)
        try:
            return _run_provider(primary, request, on_delta, on_status, is_cancelled, deadline, fallback=False)
        except ProviderError as exc:
            if exc.kind == "cancelled":
                raise
            name = (FALLBACK or "none").strip()
            if name in ("", "none") or name == PROVIDER:
                raise
            log.info("основний провайдер не впорався (%s) — запасний %s", exc.kind, name)
            on_status({"status": "running", "provider": name, "fallback": True,
                       "reset": True, "detail": "запасний варіант"})
            fallback = make_provider(name)
            result = _run_provider(fallback, request, on_delta, on_status, is_cancelled, deadline, fallback=True)
            result.provider = fallback.name
            result.fallback = True
            return result
    finally:
        _slot.release()
