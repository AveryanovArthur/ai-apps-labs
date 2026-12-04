"""Шлюз: семафор, бюджет, circuit breaker, обмежені повтори з jitter, без повторів SDK."""

from __future__ import annotations

import random
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from typing import Callable

from .errors import AppError
from .observability import log_event
from .providers.base import ChatProvider, ProviderResult
from .providers.factory import make_provider
from .providers.mock import MockProvider
from .settings import Settings, get_settings
from .storage import Storage


class CircuitBreaker:
    def __init__(self, storage: Storage, settings: Settings) -> None:
        self.storage = storage
        self.settings = settings
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        return str(self.storage.get_circuit()["state"])

    def before_call(self) -> None:
        with self._lock:
            row = self.storage.get_circuit()
            state = row["state"]
            if state == "open":
                opened = row["opened_at"]
                if opened:
                    opened_dt = datetime.fromisoformat(opened)
                    elapsed = (datetime.now(timezone.utc) - opened_dt).total_seconds()
                    if elapsed >= self.settings.circuit_reset_timeout_s:
                        self.storage.set_circuit("half_open", int(row["failures"]), opened, probe=1)
                        return
                raise AppError("circuit_open", retry_after=int(self.settings.circuit_reset_timeout_s))
            if state == "half_open" and int(row["probe_in_flight"]) == 1:
                raise AppError("circuit_open", retry_after=1)

    def on_success(self) -> None:
        with self._lock:
            self.storage.set_circuit("closed", 0, None, probe=0)

    def on_failure(self) -> None:
        with self._lock:
            row = self.storage.get_circuit()
            failures = int(row["failures"]) + 1
            if row["state"] == "half_open" or failures >= self.settings.circuit_failure_threshold:
                self.storage.set_circuit(
                    "open",
                    failures,
                    datetime.now(timezone.utc).isoformat(),
                    probe=0,
                )
            else:
                self.storage.set_circuit("closed", failures, None, probe=0)


class Gateway:
    def __init__(self, storage: Storage, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.storage = storage
        self.provider: ChatProvider = make_provider(self.settings)
        self.circuit = CircuitBreaker(storage, self.settings)
        self._sem = threading.Semaphore(self.settings.max_concurrency)
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_rate_limit(self, owner_id: str) -> None:
        now = time.time()
        window = 60.0
        with self._lock:
            q = self._hits[owner_id]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= self.settings.rate_limit_per_user_per_min:
                raise AppError("rate_limit", retry_after=int(window - (now - q[0])) or 1)
            q.append(now)

    def _budget_guard(self, est_tokens: int) -> None:
        day = date.today().isoformat()
        calls, tokens = self.storage.get_budget(day)
        if calls >= self.settings.budget_daily_calls or tokens + est_tokens > self.settings.budget_daily_tokens:
            raise AppError("budget_exceeded")

    def complete(
        self,
        messages: list[dict],
        *,
        owner_id: str,
        request_id: str,
        estimated_tokens: int,
    ) -> ProviderResult:
        settings = self.settings
        if not settings.ai_enabled:
            if settings.allow_mock_fallback:
                mock = MockProvider(settings)
                result = mock.complete(
                    messages, temperature=settings.llm_temperature, max_tokens=settings.llm_max_tokens
                )
                result.origin = "fallback"
                return result
            raise AppError("ai_disabled")

        self.check_rate_limit(owner_id)
        self._budget_guard(estimated_tokens)
        self.circuit.before_call()

        if not self._sem.acquire(timeout=settings.llm_total_timeout_s):
            raise AppError("timeout", "Занадто багато одночасних запитів.")
        started = time.perf_counter()
        try:
            result = self._with_retries(
                lambda: self.provider.complete(
                    messages,
                    temperature=settings.llm_temperature,
                    max_tokens=settings.llm_max_tokens,
                ),
                request_id=request_id,
            )
            elapsed = (time.perf_counter() - started) * 1000
            if elapsed > settings.llm_total_timeout_s * 1000:
                raise AppError("timeout")
            self.circuit.on_success()
            tokens = result.prompt_tokens + result.completion_tokens
            self.storage.add_budget(date.today().isoformat(), 1, tokens)
            log_event(
                "provider_ok",
                request_id=request_id,
                origin=result.origin,
                provider_kind=self.provider.kind,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                latency_ms=int(elapsed),
                circuit=self.circuit.state,
            )
            return result
        except AppError as exc:
            if exc.kind in {"timeout", "provider_unavailable", "rate_limit", "auth"}:
                self.circuit.on_failure()
            if (
                settings.allow_mock_fallback
                and exc.kind in {"timeout", "provider_unavailable", "circuit_open", "auth"}
            ):
                mock = MockProvider(settings)
                result = mock.complete(
                    messages, temperature=settings.llm_temperature, max_tokens=settings.llm_max_tokens
                )
                result.origin = "fallback"
                log_event("provider_fallback", request_id=request_id, kind=exc.kind, origin="fallback")
                return result
            log_event(
                "provider_error",
                request_id=request_id,
                kind=exc.kind,
                retryable=exc.retryable,
                circuit=self.circuit.state,
                provider_kind=self.provider.kind,
            )
            raise
        finally:
            self._sem.release()

    def _with_retries(self, fn: Callable[[], ProviderResult], *, request_id: str) -> ProviderResult:
        attempts = self.settings.retry_max_attempts
        last: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                return fn()
            except AppError as exc:
                last = exc
                if exc.kind not in {"timeout", "provider_unavailable", "rate_limit"} or attempt == attempts:
                    raise
                delay = (self.settings.retry_base_delay_ms / 1000) * (2 ** (attempt - 1))
                jitter = random.uniform(0, delay * 0.25)
                wait = delay + jitter
                if exc.retry_after:
                    wait = max(wait, float(exc.retry_after))
                log_event("provider_retry", request_id=request_id, attempt=attempt, kind=exc.kind)
                time.sleep(wait)
        assert last is not None
        raise last
