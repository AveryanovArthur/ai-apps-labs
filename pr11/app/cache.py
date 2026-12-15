"""Кеш відповідей: однакове питання — одна оплата (проста реалізація)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

from .providers.base import Request, Result

load_dotenv()

ENABLED = os.getenv("CACHE_ENABLED", "1") == "1"
TTL_SECONDS = float(os.getenv("CACHE_TTL_SECONDS", "3600"))
MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "500"))
CACHE_FILE = os.getenv("CACHE_FILE", "state/cache.json")

_lock = threading.Lock()
_store: dict[str, dict] = {}  # key -> {ts, result_dict}
_hits = 0
_misses = 0
_bypassed = 0


def settings() -> dict:
    return {
        "enabled": ENABLED,
        "ttl_seconds": TTL_SECONDS,
        "max_entries": MAX_ENTRIES,
        "file": CACHE_FILE or None,
    }


def _load() -> None:
    global _store
    if not CACHE_FILE:
        return
    path = Path(CACHE_FILE)
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _store = data
    except (OSError, ValueError):
        _store = {}


def _save() -> None:
    if not CACHE_FILE:
        return
    path = Path(CACHE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(_store, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


_load()


def make_key(request: Request, prompt_version: str) -> str:
    payload = {
        "provider": request.metadata.get("provider") if request.metadata else None,
        "model": request.model,
        "prompt_version": prompt_version,
        "messages": request.messages,
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get(key: str) -> Result | None:
    global _hits, _misses, _bypassed
    if not ENABLED:
        return None
    with _lock:
        entry = _store.get(key)
        if not entry:
            _misses += 1
            return None
        if time.time() - entry.get("ts", 0) > TTL_SECONDS:
            _store.pop(key, None)
            _misses += 1
            return None
        data = entry.get("result") or {}
        _hits += 1
        return Result(
            text=data.get("text", ""),
            provider=data.get("provider", ""),
            model=data.get("model", ""),
            usage=data.get("usage"),
            finish_reason=data.get("finish_reason"),
            elapsed=data.get("elapsed"),
            cost=data.get("cost"),
            cost_estimated=bool(data.get("cost_estimated")),
            cached=True,
            fallback=bool(data.get("fallback")),
        )


def put(key: str, result: Result) -> None:
    if not ENABLED:
        return
    with _lock:
        # не кешуємо збої / порожні
        if not result.text:
            return
        _store[key] = {
            "ts": time.time(),
            "result": {
                "text": result.text,
                "provider": result.provider,
                "model": result.model,
                "usage": result.usage,
                "finish_reason": result.finish_reason,
                "elapsed": result.elapsed,
                "cost": result.cost,
                "cost_estimated": result.cost_estimated,
                "fallback": result.fallback,
            },
        }
        # обмеження розміру: викидаємо найстаріші
        if len(_store) > MAX_ENTRIES:
            ordered = sorted(_store.items(), key=lambda x: x[1].get("ts", 0))
            for k, _ in ordered[: len(_store) - MAX_ENTRIES]:
                _store.pop(k, None)
        _save()


def note_bypass() -> None:
    global _bypassed
    with _lock:
        _bypassed += 1


def stats() -> dict:
    with _lock:
        return {
            "hits": _hits,
            "misses": _misses,
            "bypassed": _bypassed,
            "entries": len(_store),
        }
