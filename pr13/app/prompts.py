"""Рендер шаблону інструкції. Без виклику моделі — покрито тестом."""

from __future__ import annotations

from pathlib import Path

from .models import PROMPT_VERSION, SCHEMA_VERSION

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "prompts" / "checklist" / "v1.md"
BEGIN = "<<<UNTRUSTED_NOTE>>>"
END = "<<<END_UNTRUSTED_NOTE>>>"


def load_template() -> str:
    return TEMPLATE_PATH.read_text(encoding="utf-8")


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def layer_context(*, project_name: str | None, today: str, timezone_name: str, extra_rules: str = "") -> str:
    parts = [
        f"Сьогодні: {today}.",
        f"Часовий пояс: {timezone_name}.",
    ]
    if project_name:
        parts.append(f"Назва проєкту від користувача: {project_name}.")
    if extra_rules:
        parts.append(extra_rules)
    return "\n".join(parts)


def sanitize_untrusted(text: str) -> str:
    """Не дати нотатці закрити роздільник і «вирватися» в інструкцію."""
    return text.replace(END, "‹END_UNTRUSTED_NOTE›")


def truncate_to_budget(text: str, budget_tokens: int) -> str:
    """Шар 1 — службовий контекст уже віднято від budget. Тут лише нотатка."""
    tokens = estimate_tokens(text)
    if tokens <= budget_tokens:
        return text
    # Скорочення з хвоста: початок нотатки зазвичай містить суть ТЗ.
    max_chars = max(80, budget_tokens * 4)
    return text[: max_chars - 1].rstrip() + "…"


def render(
    *,
    user_text: str,
    today: str,
    timezone_name: str,
    project_name: str | None,
    token_budget: int,
) -> tuple[str, str]:
    """Повертає (system_prompt, note_for_user_message)."""
    template = load_template()
    ctx = layer_context(project_name=project_name, today=today, timezone_name=timezone_name)
    reserved = estimate_tokens(template) + estimate_tokens(ctx) + 80
    note_budget = max(200, token_budget - reserved)
    note = truncate_to_budget(sanitize_untrusted(user_text), note_budget)
    prompt = (
        template.replace("{{prompt_version}}", PROMPT_VERSION)
        .replace("{{schema_version}}", SCHEMA_VERSION)
        .replace("{{today}}", today)
        .replace("{{timezone}}", timezone_name)
        .replace("{{project_name}}", project_name or "—")
        .replace("{{context_layers}}", ctx)
        .replace("{{user_text}}", note)
    )
    return prompt, note
