"""Три шари: схема Pydantic, правила предметної області, зміст, який рахує код."""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from .errors import AppError
from .models import ModelChecklist
from .time_markers import has_time_markers


def parse_json_object(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AppError("invalid_output", "Відповідь не є JSON.") from exc
    if not isinstance(data, dict):
        raise AppError("invalid_output", "Відповідь має бути JSON-об'єктом.")
    return data


def validate_schema(data: dict) -> ModelChecklist:
    try:
        return ModelChecklist.model_validate(data)
    except ValidationError as exc:
        raise AppError("invalid_output", f"Схема відповіді порушена ({exc.error_count()} помилок).") from exc


def validate_domain(model: ModelChecklist) -> None:
    ids = [t.id for t in model.tasks]
    if len(ids) != len(set(ids)):
        raise AppError("invalid_output", "Ідентифікатори задач мають бути унікальними.")
    idset = set(ids)
    for task in model.tasks:
        for dep in task.depends_on:
            if dep not in idset:
                raise AppError("invalid_output", "Залежність вказує на неіснуючу задачу.")
            if dep == task.id:
                raise AppError("invalid_output", "Задача не може залежати від себе.")
    if model.insufficient_data and not model.clarifying_questions:
        raise AppError("invalid_output", "Якщо даних не вистачає, потрібні уточнювальні питання.")


def apply_content_rules(model: ModelChecklist, source_text: str) -> ModelChecklist:
    """Код вирішує ознаку нестачі даних і порожні дедлайни без дат у тексті."""
    markers = has_time_markers(source_text)
    data = model.model_dump()
    if not markers:
        for t in data["tasks"]:
            t["deadline"] = None
        data["insufficient_data"] = True
        if not data["clarifying_questions"]:
            data["clarifying_questions"] = [
                "Який крайній термін релізу?",
                "Що обов'язково має увійти в першу поставку?",
            ]
    else:
        # Модель могла поставити false — лишаємо її true, якщо всі дедлайни порожні
        if not any(t.get("deadline") for t in data["tasks"]):
            data["insufficient_data"] = True
            if not data["clarifying_questions"]:
                data["clarifying_questions"] = ["На які дати орієнтуватися для must-задач?"]
    return ModelChecklist.model_validate(data)


def validate_model_output(raw: str, source_text: str) -> ModelChecklist:
    data = parse_json_object(raw)
    model = validate_schema(data)
    validate_domain(model)
    return apply_content_rules(model, source_text)


def error_feedback(exc: AppError) -> str:
    return (
        "Попередня відповідь відхилена перевіркою. "
        f"Причина для виправлення (не показуй користувачу сирий чернетка): {exc.message}. "
        "Поверни лише валідний JSON за схемою."
    )
