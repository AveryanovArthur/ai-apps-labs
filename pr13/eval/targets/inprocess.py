"""Адаптер для оцінювання без мережі: той самий сервіс, що й у тестах."""

from __future__ import annotations

from typing import Any

from app.errors import AppError
from app.models import ChecklistCreate
from app.service import ChecklistService
from app.settings import get_settings
from app.storage import Storage


class InProcessTarget:
    name = "inprocess"

    def __init__(self) -> None:
        settings = get_settings()
        self.service = ChecklistService(Storage(settings.sqlite_path), settings)

    def generate(self, text: str) -> dict[str, Any]:
        try:
            out, status = self.service.create(
                ChecklistCreate(text=text, owner_id="eval-user", bypass_cache=True),
                request_id="eval",
                idempotency_key=None,
            )
            return {"status": status, "body": out.model_dump(mode="json")}
        except AppError as exc:
            return {"status": exc.status_code, "body": exc.to_dict("eval")}
