"""Ковзне вікно: скільки чернеток за хвилину від одного клієнта."""

from __future__ import annotations

import os
import threading
import time

from dotenv import load_dotenv

load_dotenv()

PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))
WINDOW = 60.0

_hits: dict[str, list[float]] = {}
_lock = threading.Lock()


class RateLimited(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"ліміт вичерпано, повторіть через {retry_after:.0f} с")
        self.retry_after = retry_after


def settings() -> dict:
    return {"per_minute": PER_MINUTE}


def acquire(client: str) -> None:
    now = time.monotonic()
    key = client or "anonymous"
    with _lock:
        times = _hits.setdefault(key, [])
        times[:] = [t for t in times if now - t < WINDOW]
        if len(times) >= PER_MINUTE:
            retry_after = max(1.0, WINDOW - (now - times[0]))
            raise RateLimited(retry_after)
        times.append(now)
