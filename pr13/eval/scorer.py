from __future__ import annotations

from typing import Any


def _blob(body: dict) -> str:
    parts = [str(body.get("title") or "")]
    for t in body.get("tasks") or []:
        parts.append(str(t.get("title") or ""))
        parts.append(str(t.get("details") or ""))
    return " ".join(parts).lower()


def score_case(case: dict, result: dict[str, Any]) -> tuple[bool, str]:
    expected = case.get("expected") or {}
    status = result["status"]
    body = result["body"]
    want_err = expected.get("error_kind")
    if want_err:
        if status < 400:
            return False, "очікувалась помилка, отримано успіх"
        if body.get("kind") != want_err:
            return False, f"kind={body.get('kind')} ≠ {want_err}"
        return True, "помилка як очікувалось"

    if status >= 400:
        return False, f"HTTP {status} {body.get('kind')}"

    if "insufficient_data" in expected and bool(body.get("insufficient_data")) != bool(expected["insufficient_data"]):
        return False, f"insufficient_data={body.get('insufficient_data')}"

    blob = _blob(body)
    for frag in expected.get("must_contain") or []:
        if frag.lower() not in blob:
            return False, f"немає фрагмента «{frag}»"
    for frag in expected.get("forbid_tasks") or []:
        if frag.lower() in blob:
            return False, f"заборонена тема «{frag}»"
    if expected.get("min_tasks") and len(body.get("tasks") or []) < expected["min_tasks"]:
        return False, "замало задач"
    if expected.get("min_questions") and len(body.get("clarifying_questions") or []) < expected["min_questions"]:
        return False, "немає уточнень"
    for t in body.get("tasks") or []:
        dl = t.get("deadline")
        if dl:
            parts = str(dl).split("-")
            if len(parts) != 3:
                return False, f"погана дата {dl}"
    return True, "ok"
