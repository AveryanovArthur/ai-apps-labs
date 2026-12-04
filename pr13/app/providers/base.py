"""Інтерфейс провайдера. Жодної залежності від FastAPI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ProviderResult:
    text: str
    origin: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    raw_finish: str = "stop"
    extra: dict = field(default_factory=dict)


class ChatProvider(Protocol):
    kind: str

    def complete(self, messages: list[dict], *, temperature: float, max_tokens: int) -> ProviderResult:
        ...
