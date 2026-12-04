"""Перевірка середовища перед стартом (без виводу секретів)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.settings import Settings


def main() -> int:
    print("Python", sys.version.split()[0])
    try:
        s = Settings()
    except Exception as exc:
        print("Налаштування невалідні:", exc)
        return 1
    print("APP_VERSION", s.app_version)
    print("PROVIDER_KIND", s.provider_kind)
    print("AI_ENABLED", s.ai_enabled)
    print("LLM_MODEL", s.llm_model)
    print("LLM_API_KEY", "задано" if s.llm_api_key.get_secret_value() else "порожньо")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
