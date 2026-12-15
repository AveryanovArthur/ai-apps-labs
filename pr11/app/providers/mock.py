"""Підставний провайдер: фрагменти з затримкою, збої з `.env`, правдоподібний usage."""

from __future__ import annotations

import os
import random
import time
from typing import Iterator

from dotenv import load_dotenv

from .. import samples
from .base import Chunk, ProviderError, Request, Result

load_dotenv()

FIRST_DELAY_MS = int(os.getenv("MOCK_FIRST_DELAY_MS", "600"))
DELAY_MS = int(os.getenv("MOCK_DELAY_MS", "40"))
FAILURE_RATE = float(os.getenv("MOCK_FAILURE_RATE", "0"))
FAILURE_KIND = os.getenv("MOCK_FAILURE_KIND", "unavailable")
RETRY_AFTER = float(os.getenv("MOCK_RETRY_AFTER", "2"))
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))

_MESSAGES = {
    "timeout": "Модель не відповіла вчасно. Спробуйте ще раз.",
    "rate_limit": "Провайдер тимчасово обмежив запити. Зачекайте й повторіть.",
    "unavailable": "Провайдер недоступний. Спробуйте пізніше.",
    "auth": "Немає доступу до моделі. Перевірте ключ — повтор не допоможе.",
    "bad_request": "Провайдер не прийняв запит. Повтор не допоможе.",
}


def _sleep(seconds: float) -> None:
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.05, left))


def _text_for(request: Request) -> str:
    request_id = (request.metadata or {}).get("request_id")
    sample = samples.get(request_id) if request_id else None
    if sample and sample.get("reply_example"):
        return sample["reply_example"]
    return "Добрий день! Чернетку складено за наявними фактами. З повагою, служба підтримки «Сузірʼя»."


def _should_fail() -> bool:
    if FAILURE_RATE <= 0:
        return False
    if FAILURE_RATE >= 1:
        return True
    return random.random() < FAILURE_RATE


def _fail(kind: str) -> None:
    if kind == "timeout":
        _sleep(max(FIRST_DELAY_MS / 1000, TIMEOUT + 2))
        raise ProviderError("timeout", _MESSAGES["timeout"], retryable=True, detail="mock timeout")
    if kind == "rate_limit":
        raise ProviderError(
            "rate_limit", _MESSAGES["rate_limit"], retryable=True,
            retry_after=RETRY_AFTER, detail="mock 429",
        )
    if kind == "auth":
        raise ProviderError("auth", _MESSAGES["auth"], retryable=False, detail="mock 401")
    if kind == "bad_request":
        raise ProviderError("bad_request", _MESSAGES["bad_request"], retryable=False, detail="mock 400")
    raise ProviderError("unavailable", _MESSAGES["unavailable"], retryable=True, detail="mock 503")


def _usage_for(request: Request, text: str) -> dict:
    # правдоподібний usage за кількістю слів
    prompt_words = sum(len((m.get("content") or "").split()) for m in (request.messages or []))
    out_words = max(1, len(text.split()))
    return {
        "prompt_tokens": max(20, prompt_words * 2),
        "completion_tokens": out_words * 2,
        "total_tokens": max(20, prompt_words * 2) + out_words * 2,
    }


class MockProvider:
    name = "mock"
    model = "mock-1"

    def complete(self, request: Request) -> Result:
        parts = []
        usage = None
        finish = None
        for chunk in self.stream(request):
            parts.append(chunk.text)
            if chunk.usage:
                usage = chunk.usage
            if chunk.finish_reason:
                finish = chunk.finish_reason
        return Result(
            text="".join(parts),
            provider=self.name,
            model=self.model,
            usage=usage,
            finish_reason=finish,
        )

    def stream(self, request: Request) -> Iterator[Chunk]:
        if _should_fail() and FAILURE_KIND != "mid_stream":
            _fail(FAILURE_KIND)
        text = _text_for(request)
        words = text.split(" ")
        pieces = [((w + " ") if i < len(words) - 1 else w) for i, w in enumerate(words)]
        _sleep(FIRST_DELAY_MS / 1000)
        sent = 0
        usage = _usage_for(request, text)
        for i, piece in enumerate(pieces):
            if i:
                _sleep(DELAY_MS / 1000)
            sent += 1
            if FAILURE_KIND == "mid_stream" and _should_fail() and sent >= 4:
                yield Chunk(text=piece)
                raise ProviderError(
                    "unavailable",
                    _MESSAGES["unavailable"],
                    retryable=True,
                    detail="mock mid_stream",
                )
            last = i == len(pieces) - 1
            yield Chunk(
                text=piece,
                usage=usage if last else None,
                finish_reason="stop" if last else None,
            )
