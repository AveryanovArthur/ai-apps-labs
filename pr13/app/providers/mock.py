"""Детермінований провайдер: стабільний JSON і керовані збої."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import date, timedelta

from ..errors import AppError
from ..models import SCHEMA_VERSION
from ..settings import Settings
from .base import ProviderResult


def _stable_int(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


class MockProvider:
    kind = "mock"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def complete(self, messages: list[dict], *, temperature: float, max_tokens: int) -> ProviderResult:
        if self.settings.mock_delay_ms:
            time.sleep(self.settings.mock_delay_ms / 1000)
        user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        kind = self.settings.mock_failure_kind
        rate = self.settings.mock_failure_rate
        fail = False
        if kind:
            if rate <= 0 or rate >= 1:
                fail = True
            else:
                fail = (_stable_int(user) % 1000) / 1000 < rate
        if fail and kind in {"timeout", "rate_limit", "unavailable", "auth"}:
            self._raise(kind)
        if fail and kind == "invalid_json":
            return ProviderResult(text="це не json {{{", origin="mock", model="mock-checklist")
        if fail and kind == "invalid_schema":
            return ProviderResult(text=json.dumps({"hello": "world"}), origin="mock", model="mock-checklist")

        payload = self._payload(user)
        text = json.dumps(payload, ensure_ascii=False)
        return ProviderResult(
            text=text,
            origin="mock",
            model="mock-checklist",
            prompt_tokens=max(1, len(user) // 4),
            completion_tokens=max(1, len(text) // 4),
            latency_ms=self.settings.mock_delay_ms,
        )

    def _raise(self, kind: str) -> None:
        if kind == "timeout":
            raise AppError("timeout")
        if kind == "rate_limit":
            raise AppError("rate_limit", retry_after=2)
        if kind == "auth":
            raise AppError("auth")
        raise AppError("provider_unavailable")

    def _payload(self, user: str) -> dict:
        today = date.today()
        lower = user.lower()
        tasks: list[dict] = []
        n = 1

        def add(title: str, details: str, pr: str, days: int | None, deps: list[str] | None = None) -> None:
            nonlocal n
            deadline = (today + timedelta(days=days)).isoformat() if days is not None else None
            tasks.append(
                {
                    "id": f"t{n}",
                    "title": title,
                    "details": details,
                    "priority": pr,
                    "deadline": deadline,
                    "depends_on": deps or [],
                }
            )
            n += 1

        wants_pay = ("оплат" in lower or "payment" in lower) and "не робимо" not in lower and "no payment" not in lower
        if "лендінг" in lower or "landing" in lower:
            add("Зверстати лендінг", "Сторінка з основним офером.", "must", 5)
            add("Підготувати форму заявки", "Поля ім'я, контакт, згода.", "must", 5, ["t1"])
        if "форм" in lower and not any("форму" in t["title"].lower() for t in tasks):
            add("Підготувати форму заявки", "Збір заявок.", "must", 5)
        if "crm" in lower:
            deps = [t["id"] for t in tasks[:1]]
            add("Інтегрувати заявки з CRM", "Передача лідів у CRM.", "must", 7, deps)
        if "текст" in lower or "копірайт" in lower or "copy" in lower:
            add("Перевірити тексти", "Вичитка офера і заголовків.", "should", 4)
        if "тест" in lower or "qa" in lower:
            add("Провести перевірку сценаріїв", "Регресія основних кроків.", "should", 8)
        if wants_pay:
            add("Підключити оплату", "Перевірений платіжний провайдер.", "must", 10)
        if "кабін" in lower or "логін" in lower or "csv" in lower:
            add("Зробити логін у кабінет", "Вхід до кабінету користувача.", "must", 6)
            add("Показати список замовлень", "Перелік у кабінеті.", "must", 8)
            add("Додати експорт CSV", "Файл замовлень.", "should", 9)
        if "тариф" in lower:
            add("Оновити тарифи на сайті", "Нові ціни згідно з нотаткою.", "must", 5)
        if "онборд" in lower:
            add("Підготувати онбординг", "Доступи та інструкція.", "must", 10)
        if "демо" in lower or "слайд" in lower:
            add("Підготувати слайди демо", "Короткий пітч.", "must", 8)
            add("Записати скрін демо", "Запис продукту.", "should", 10)
        if not tasks:
            add("Уточнити обсяг робіт", "Розбити нотатку на конкретні задачі після уточнення.", "must", None)
            add("Зафіксувати обмеження", "Термін, бюджет, хто затверджує.", "should", None)

        insufficient = not any(t["deadline"] for t in tasks)
        questions = ["Який крайній термін релізу?", "Що входить у мінімальний обсяг?"] if insufficient else []
        title = "Запуск лендінга" if ("лендінг" in lower or "landing" in lower) else "Чек-лист за нотаткою"
        return {
            "title": title,
            "tasks": tasks,
            "assumptions": [f"schema {SCHEMA_VERSION}: відносні строки рахуються від сьогодні"],
            "insufficient_data": insufficient,
            "clarifying_questions": questions,
        }
