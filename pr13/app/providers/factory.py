from __future__ import annotations

from ..settings import Settings
from .base import ChatProvider
from .mock import MockProvider
from .openai_compat import OpenAICompatProvider
from .recorded import RecordedProvider


def make_provider(settings: Settings) -> ChatProvider:
    if settings.provider_kind == "mock":
        return MockProvider(settings)
    if settings.provider_kind == "openai_compat":
        return OpenAICompatProvider(settings)
    if settings.provider_kind == "recorded":
        inner: ChatProvider
        if settings.recorded_mode == "replay":
            inner = MockProvider(settings)
        else:
            inner = OpenAICompatProvider(settings)
        return RecordedProvider(inner, settings)
    raise ValueError(f"Невідомий PROVIDER_KIND: {settings.provider_kind}")
