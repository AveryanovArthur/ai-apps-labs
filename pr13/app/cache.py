"""Ключ кешу: модель, версії шаблону/схеми, параметри, власник, нормалізований текст."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from .models import PROMPT_VERSION, SCHEMA_VERSION
from .settings import Settings


def cache_key(
    *,
    text: str,
    owner_id: str,
    project_name: str | None,
    timezone_name: str,
    settings: Settings,
) -> str:
    blob = json.dumps(
        {
            "model": settings.llm_model,
            "provider": settings.provider_kind,
            "prompt": PROMPT_VERSION,
            "schema": SCHEMA_VERSION,
            "temperature": settings.llm_temperature,
            "max_tokens": settings.llm_max_tokens,
            "owner": owner_id,
            "project": project_name or "",
            "tz": timezone_name,
            "text": " ".join(text.split()).lower(),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def expires_at(ttl_seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).isoformat()


def owner_hash(owner_id: str) -> str:
    return hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
