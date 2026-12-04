"""Адаптер цілі: HTTP API локального застосунку (без прямого імпорту оркестрації)."""

from __future__ import annotations

from typing import Any

import httpx


class LocalHttpTarget:
    name = "local-http"

    def __init__(self, base: str = "http://127.0.0.1:8000") -> None:
        self.base = base.rstrip("/")

    def generate(self, text: str) -> dict[str, Any]:
        with httpx.Client(timeout=60.0) as client:
            res = client.post(
                f"{self.base}/api/checklists",
                json={"text": text, "owner_id": "eval-user", "bypass_cache": True},
                headers={"Idempotency-Key": f"eval-{hash(text) & 0xFFFFFFFF:x}"},
            )
        body = res.json()
        return {"status": res.status_code, "body": body}
