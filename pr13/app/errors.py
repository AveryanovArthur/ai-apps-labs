"""Закритий каталог помилок. Сирий текст моделі сюди не потрапляє."""

from __future__ import annotations

from typing import Literal

ErrorKind = Literal[
    "validation",
    "insufficient_input",
    "invalid_output",
    "timeout",
    "rate_limit",
    "budget_exceeded",
    "circuit_open",
    "provider_unavailable",
    "auth",
    "cancelled",
    "not_found",
    "conflict",
    "ai_disabled",
    "internal",
]

KIND_STATUS: dict[str, int] = {
    "validation": 400,
    "insufficient_input": 400,
    "invalid_output": 502,
    "timeout": 504,
    "rate_limit": 429,
    "budget_exceeded": 429,
    "circuit_open": 503,
    "provider_unavailable": 503,
    "auth": 502,
    "cancelled": 499,
    "not_found": 404,
    "conflict": 409,
    "ai_disabled": 503,
    "internal": 500,
}

KIND_RETRYABLE: dict[str, bool] = {
    "validation": False,
    "insufficient_input": False,
    "invalid_output": True,
    "timeout": True,
    "rate_limit": True,
    "budget_exceeded": False,
    "circuit_open": True,
    "provider_unavailable": True,
    "auth": False,
    "cancelled": False,
    "not_found": False,
    "conflict": False,
    "ai_disabled": False,
    "internal": True,
}

KIND_MESSAGES: dict[str, str] = {
    "validation": "Перевірте поля запиту.",
    "insufficient_input": "Тексту замало, щоб зібрати чек-лист.",
    "invalid_output": "Модель повернула непридатну структуру. Спробуйте ще раз.",
    "timeout": "Модель не відповіла вчасно.",
    "rate_limit": "Перевищено ліміт запитів. Зачекайте і повторіть.",
    "budget_exceeded": "Вичерпано денний ліміт викликів моделі.",
    "circuit_open": "Сервіс моделі тимчасово вимкнено після збоїв.",
    "provider_unavailable": "Сервіс моделі недоступний.",
    "auth": "Відхилено ключ доступу до моделі.",
    "cancelled": "Запит скасовано.",
    "not_found": "Чек-лист не знайдено.",
    "conflict": "Той самий ключ ідемпотентності вже використано з іншим тілом.",
    "ai_disabled": "Виклики моделі вимкнено налаштуванням AI_ENABLED.",
    "internal": "Внутрішня помилка. Спробуйте пізніше.",
}


class AppError(Exception):
    def __init__(
        self,
        kind: ErrorKind,
        message: str | None = None,
        *,
        retryable: bool | None = None,
        retry_after: int | None = None,
        request_id: str | None = None,
    ) -> None:
        self.kind: ErrorKind = kind
        self.message = message or KIND_MESSAGES[kind]
        self.retryable = KIND_RETRYABLE[kind] if retryable is None else retryable
        self.status_code = KIND_STATUS[kind]
        self.retry_after = retry_after
        self.request_id = request_id
        super().__init__(self.message)

    def to_dict(self, request_id: str) -> dict:
        return {
            "kind": self.kind,
            "message": self.message,
            "retryable": self.retryable,
            "request_id": request_id,
        }
