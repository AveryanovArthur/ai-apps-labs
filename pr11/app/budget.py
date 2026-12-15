"""Денний ліміт витрат (проста реалізація з файлом стану)."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("app.budget")

DAILY_USD = float(os.getenv("BUDGET_DAILY_USD", "1.00"))
WARN_AT = float(os.getenv("BUDGET_WARN_AT", "0.8"))
BUDGET_FILE = os.getenv("BUDGET_FILE", "state/budget.json")
# Локальний час Києва
TZ = ZoneInfo("Europe/Kyiv")

_lock = threading.Lock()
_spent = 0.0
_day = ""
_warned = False


class BudgetExceeded(Exception):
    def __init__(self, spent: float, limit: float, resets_at: str) -> None:
        super().__init__(
            f"денний ліміт витрат {limit:.2f} $ вичерпано (витрачено {spent:.4f} $); "
            f"відновиться {resets_at}"
        )
        self.spent = spent
        self.limit = limit
        self.resets_at = resets_at


def settings() -> dict:
    return {"daily_usd": DAILY_USD, "warn_at": WARN_AT, "file": BUDGET_FILE}


def _today() -> str:
    return datetime.now(TZ).date().isoformat()


def _resets_at() -> str:
    tomorrow = datetime.now(TZ).date() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=TZ).isoformat()


def _load() -> None:
    global _spent, _day, _warned
    path = Path(BUDGET_FILE)
    if not path.exists():
        _day = _today()
        _spent = 0.0
        _warned = False
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        _day = data.get("day") or _today()
        _spent = float(data.get("spent") or 0)
        _warned = bool(data.get("warned"))
        if _day != _today():
            _day = _today()
            _spent = 0.0
            _warned = False
    except (OSError, ValueError):
        _day = _today()
        _spent = 0.0
        _warned = False


def _save() -> None:
    path = Path(BUDGET_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"day": _day, "spent": _spent, "warned": _warned}, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp.replace(path)


_load()


def check(expected_cost: float | None = None) -> None:
    global _day, _spent, _warned
    with _lock:
        today = _today()
        if _day != today:
            _day = today
            _spent = 0.0
            _warned = False
            _save()
        projected = _spent + (expected_cost or 0.0)
        if projected >= DAILY_USD and _spent >= DAILY_USD:
            raise BudgetExceeded(_spent, DAILY_USD, _resets_at())
        # м'яке попередження
        if not _warned and DAILY_USD > 0 and _spent / DAILY_USD >= WARN_AT:
            _warned = True
            _save()
            log.warning(
                "budget.warning",
                extra={"spent": round(_spent, 6), "limit": DAILY_USD, "share": round(_spent / DAILY_USD, 3)},
            )


def record(cost: float | None) -> None:
    global _day, _spent, _warned
    if cost is None or cost <= 0:
        return
    with _lock:
        today = _today()
        if _day != today:
            _day = today
            _spent = 0.0
            _warned = False
        _spent += float(cost)
        if not _warned and DAILY_USD > 0 and _spent / DAILY_USD >= WARN_AT:
            _warned = True
            log.warning(
                "budget.warning",
                extra={"spent": round(_spent, 6), "limit": DAILY_USD, "share": round(_spent / DAILY_USD, 3)},
            )
        _save()


def status() -> dict:
    with _lock:
        today = _today()
        if _day != today:
            day = today
            spent = 0.0
            warned = False
        else:
            day = _day
            spent = _spent
            warned = _warned
        remaining = max(0.0, DAILY_USD - spent)
        exceeded = spent >= DAILY_USD
        warning = (not exceeded) and (DAILY_USD > 0 and spent / DAILY_USD >= WARN_AT)
        return {
            "day": day,
            "spent": round(spent, 6),
            "limit": DAILY_USD,
            "remaining": round(remaining, 6),
            "warning": warning or warned,
            "exceeded": exceeded,
            "resets_at": _resets_at(),
        }
