"""Записаний провайдер: replay / record / passthrough. Без секретів у касетах."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..errors import AppError
from ..settings import Settings
from .base import ChatProvider, ProviderResult


def cassette_name(messages: list[dict], model: str) -> str:
    blob = json.dumps({"model": model, "messages": messages}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24] + ".json"


class RecordedProvider:
    kind = "recorded"

    def __init__(self, inner: ChatProvider, settings: Settings) -> None:
        self.inner = inner
        self.settings = settings
        self.dir = Path(settings.recorded_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def complete(self, messages: list[dict], *, temperature: float, max_tokens: int) -> ProviderResult:
        name = cassette_name(messages, self.settings.llm_model)
        path = self.dir / name
        mode = self.settings.recorded_mode
        if mode == "replay":
            if not path.exists():
                raise AppError("not_found", "Немає касети для replay. Спочатку запишіть відповідь.")
            data = json.loads(path.read_text(encoding="utf-8"))
            return ProviderResult(
                text=data["text"],
                origin="recorded",
                model=data.get("model") or "recorded",
                prompt_tokens=int(data.get("prompt_tokens") or 0),
                completion_tokens=int(data.get("completion_tokens") or 0),
            )
        result = self.inner.complete(messages, temperature=temperature, max_tokens=max_tokens)
        if mode == "record":
            payload = {
                "text": result.text,
                "model": result.model,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
            }
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            result.origin = "recorded"
        return result
