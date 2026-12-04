"""Ідемпотентна ініціалізація: каталоги + схема SQLite. Дані користувачів не затирає."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.settings import get_settings  # noqa: E402
from app.storage import Storage  # noqa: E402


def main() -> None:
    settings = get_settings()
    settings.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    settings.log_path.parent.mkdir(parents=True, exist_ok=True)
    Storage(settings.sqlite_path).init_schema()
    print(f"Схема готова: {settings.sqlite_path}")


if __name__ == "__main__":
    main()
