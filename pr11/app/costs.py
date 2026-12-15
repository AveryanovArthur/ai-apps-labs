"""Вартість виклику: токени → гроші (проста реалізація)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

PRICE_INPUT = float(os.getenv("LLM_PRICE_INPUT_PER_1M", "0.30"))
PRICE_OUTPUT = float(os.getenv("LLM_PRICE_OUTPUT_PER_1M", "2.50"))
_cached = os.getenv("LLM_PRICE_CACHED_INPUT_PER_1M", "")
PRICE_CACHED_INPUT = float(_cached) if _cached else PRICE_INPUT * 0.25
MOCK_BILLABLE = os.getenv("MOCK_BILLABLE", "1") == "1"


def settings() -> dict:
    return {
        "input_per_1m": PRICE_INPUT,
        "output_per_1m": PRICE_OUTPUT,
        "cached_input_per_1m": PRICE_CACHED_INPUT,
        "mock_billable": MOCK_BILLABLE,
        "currency": "USD",
    }


def estimate(
    usage: dict | None,
    *,
    provider: str | None = None,
    model: str | None = None,
    text: str | None = None,
) -> tuple[float | None, bool]:
    """Повертає (cost_usd | None, is_estimated)."""
    if provider == "mock" and not MOCK_BILLABLE:
        return 0.0, False

    if usage and isinstance(usage, dict):
        prompt = float(usage.get("prompt_tokens") or 0)
        completion = float(usage.get("completion_tokens") or 0)
        details = usage.get("prompt_tokens_details") or {}
        cached = float(details.get("cached_tokens") or 0)
        billable_prompt = max(0.0, prompt - cached)
        cost = (
            billable_prompt / 1e6 * PRICE_INPUT
            + cached / 1e6 * PRICE_CACHED_INPUT
            + completion / 1e6 * PRICE_OUTPUT
        )
        return round(cost, 8), False

    # Немає usage — оцінка за текстом (~4 символи на токен)
    if text:
        approx_tokens = max(1, len(text) // 4)
        cost = approx_tokens / 1e6 * PRICE_OUTPUT
        return round(cost, 8), True

    return None, True
