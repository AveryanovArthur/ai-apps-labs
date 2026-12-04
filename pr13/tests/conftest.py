from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("PROVIDER_KIND", "mock")
os.environ.setdefault("AI_ENABLED", "true")
os.environ.setdefault("LIVE_TESTS", "0")

from app.settings import reset_settings  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PROVIDER_KIND", "mock")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("LOG_PATH", str(tmp_path / "app.jsonl"))
    monkeypatch.setenv("CACHE_TTL_SECONDS", "86400")
    monkeypatch.setenv("MOCK_FAILURE_KIND", "")
    monkeypatch.setenv("MOCK_FAILURE_RATE", "0")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    monkeypatch.setenv("BUDGET_DAILY_CALLS", "80")
    reset_settings()
    from app.main import create_app

    app = create_app()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def sample_text() -> str:
    return (
        "Треба до п'ятниці лендінг акції: герой-блок, форма заявки, "
        "інтеграція лідів у CRM, хтось має вичитати тексти. QA — перед релізом."
    )


def pytest_collection_modifyitems(config, items):
    if os.environ.get("LIVE_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="live-тести вимкнено (LIVE_TESTS≠1)")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
