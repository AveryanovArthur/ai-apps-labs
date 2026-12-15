"""Справжній провайдер: OpenAI-сумісний API + usage у streaming."""

from __future__ import annotations

from typing import Iterator

from .base import Chunk, ProviderError, Request, Result

try:
    from openai import OpenAI
    from openai import (
        APIConnectionError,
        APIStatusError,
        APITimeoutError,
        AuthenticationError,
        BadRequestError,
        InternalServerError,
        RateLimitError,
    )
except ImportError:  # mock-режим без пакета openai
    OpenAI = None  # type: ignore[misc, assignment]
    APIConnectionError = APIStatusError = APITimeoutError = Exception  # type: ignore[misc, assignment]
    AuthenticationError = BadRequestError = InternalServerError = RateLimitError = Exception  # type: ignore[misc, assignment]

_MESSAGES = {
    "timeout": "Модель не відповіла вчасно. Спробуйте ще раз.",
    "rate_limit": "Провайдер тимчасово обмежив запити. Зачекайте й повторіть.",
    "unavailable": "Провайдер недоступний. Спробуйте пізніше.",
    "auth": "Немає доступу до моделі. Перевірте ключ — повтор не допоможе.",
    "bad_request": "Провайдер не прийняв запит. Повтор не допоможе.",
    "unknown": "Невідомий збій провайдера.",
}


def _retry_after(exc) -> float | None:
    response = getattr(exc, "response", None)
    if response is None:
        return None
    raw = response.headers.get("retry-after") or response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _usage_dict(usage) -> dict | None:
    if usage is None:
        return None
    data = {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
    }
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cached = getattr(details, "cached_tokens", None)
        if cached is not None:
            data["prompt_tokens_details"] = {"cached_tokens": cached}
    return {k: v for k, v in data.items() if v is not None}


def _raise(exc: Exception) -> None:
    if isinstance(exc, APITimeoutError):
        raise ProviderError("timeout", _MESSAGES["timeout"], retryable=True, detail=type(exc).__name__) from exc
    if isinstance(exc, RateLimitError):
        raise ProviderError(
            "rate_limit",
            _MESSAGES["rate_limit"],
            retryable=True,
            retry_after=_retry_after(exc),
            detail="429",
        ) from exc
    if isinstance(exc, AuthenticationError):
        raise ProviderError("auth", _MESSAGES["auth"], retryable=False, detail="401") from exc
    if isinstance(exc, BadRequestError):
        raise ProviderError("bad_request", _MESSAGES["bad_request"], retryable=False, detail="400") from exc
    if isinstance(exc, InternalServerError):
        code = getattr(exc, "status_code", 500)
        raise ProviderError("unavailable", _MESSAGES["unavailable"], retryable=True, detail=str(code)) from exc
    if isinstance(exc, APIConnectionError):
        raise ProviderError("unavailable", _MESSAGES["unavailable"], retryable=True, detail=type(exc).__name__) from exc
    if isinstance(exc, APIStatusError):
        code = getattr(exc, "status_code", 0) or 0
        if code in (401, 403):
            raise ProviderError("auth", _MESSAGES["auth"], retryable=False, detail=str(code)) from exc
        if code == 429:
            raise ProviderError("rate_limit", _MESSAGES["rate_limit"], retryable=True, detail="429") from exc
        if code >= 500:
            raise ProviderError("unavailable", _MESSAGES["unavailable"], retryable=True, detail=str(code)) from exc
        raise ProviderError("bad_request", _MESSAGES["bad_request"], retryable=False, detail=str(code)) from exc
    raise ProviderError("unknown", _MESSAGES["unknown"], retryable=False, detail=type(exc).__name__) from exc


class OpenAICompatProvider:
    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float) -> None:
        if OpenAI is None:
            raise RuntimeError("пакет openai не встановлено: pip install openai")
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self._client = OpenAI(
            base_url=base_url,
            api_key=api_key or "missing",
            timeout=timeout,
            max_retries=0,
        )

    def complete(self, request: Request) -> Result:
        model = request.model or self.model
        try:
            resp = self._client.chat.completions.create(
                model=model,
                messages=request.messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
            )
        except Exception as exc:  # noqa: BLE001
            _raise(exc)
        choice = resp.choices[0]
        return Result(
            text=choice.message.content or "",
            provider=self.name,
            model=resp.model or model,
            usage=_usage_dict(resp.usage),
            finish_reason=choice.finish_reason,
        )

    def stream(self, request: Request) -> Iterator[Chunk]:
        model = request.model or self.model
        kwargs = dict(
            model=model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=True,
        )
        try:
            stream = self._client.chat.completions.create(**kwargs, stream_options={"include_usage": True})
        except (TypeError, BadRequestError):
            try:
                stream = self._client.chat.completions.create(**kwargs)
            except Exception as exc:  # noqa: BLE001
                _raise(exc)
        except Exception as exc:  # noqa: BLE001
            _raise(exc)
        try:
            for chunk in stream:
                usage = _usage_dict(getattr(chunk, "usage", None))
                choice = chunk.choices[0] if chunk.choices else None
                text = ""
                finish = None
                if choice is not None:
                    text = choice.delta.content or ""
                    finish = choice.finish_reason
                yield Chunk(text=text, usage=usage, finish_reason=finish)
        except GeneratorExit:
            stream.close()
            raise
        except Exception as exc:  # noqa: BLE001
            stream.close()
            _raise(exc)
        else:
            stream.close()
