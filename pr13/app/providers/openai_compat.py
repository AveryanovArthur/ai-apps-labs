"""OpenAI-сумісний HTTP-клієнт без автоматичних повторів SDK."""

from __future__ import annotations

import httpx

from ..errors import AppError
from ..settings import Settings
from .base import ProviderResult


class OpenAICompatProvider:
    kind = "openai_compat"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _is_gemini(self) -> bool:
        base = (self.settings.llm_base_url or "").lower()
        model = (self.settings.llm_model or "").lower()
        return "generativelanguage.googleapis.com" in base or model.startswith("gemini")

    def complete(self, messages: list[dict], *, temperature: float, max_tokens: int) -> ProviderResult:
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        key = self.settings.llm_api_key.get_secret_value()
        if key:
            headers["Authorization"] = f"Bearer {key}"

        body: dict = {
            "model": self.settings.llm_model,
            "temperature": temperature,
            "messages": messages,
        }
        # Gemini OpenAI-compat: max_tokens ок; json_object інколи відхиляє запит
        if self._is_gemini():
            body["max_tokens"] = max_tokens
            # без response_format — JSON просимо в промпті (у нас уже є)
        else:
            body["max_tokens"] = max_tokens
            body["response_format"] = {"type": "json_object"}

        timeout = httpx.Timeout(
            connect=self.settings.llm_connect_timeout_s,
            read=self.settings.llm_read_timeout_s,
            write=self.settings.llm_read_timeout_s,
            pool=self.settings.llm_connect_timeout_s,
        )
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                resp = client.post(url, headers=headers, json=body)
        except httpx.ConnectTimeout as exc:
            raise AppError("timeout", "Не вдалося підключитися до моделі.") from exc
        except httpx.ReadTimeout as exc:
            raise AppError("timeout") from exc
        except httpx.HTTPError as exc:
            raise AppError("provider_unavailable", f"Мережева помилка провайдера: {type(exc).__name__}") from exc

        if resp.status_code in (401, 403):
            detail = (resp.text or "")[:200]
            raise AppError("auth", f"Відхилено ключ (HTTP {resp.status_code}). {detail}")
        if resp.status_code == 429:
            retry_after = None
            if resp.headers.get("Retry-After"):
                try:
                    retry_after = int(resp.headers["Retry-After"])
                except ValueError:
                    retry_after = 2
            raise AppError("rate_limit", retry_after=retry_after)
        if resp.status_code >= 500:
            raise AppError("provider_unavailable", f"Провайдер 5xx (HTTP {resp.status_code}).")
        if resp.status_code >= 400:
            detail = (resp.text or "")[:300]
            raise AppError(
                "provider_unavailable",
                f"Провайдер відхилив запит (HTTP {resp.status_code}): {detail}",
            )

        data = resp.json()
        choice = data["choices"][0]
        text = choice["message"]["content"] or ""
        usage = data.get("usage") or {}
        return ProviderResult(
            text=text,
            origin="main",
            model=data.get("model") or self.settings.llm_model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )