from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient


def test_health_no_model_and_has_version(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "version" in body
    assert body["circuit"] in {"closed", "open", "half_open"}
    assert body["provider_kind"] == "mock"
    assert "X-Request-ID" in res.headers


def test_example_limits(client: TestClient) -> None:
    res = client.get("/api/example")
    assert res.status_code == 200
    assert res.json()["min_chars"] == 30


def test_error_shape_on_short_text(client: TestClient) -> None:
    res = client.post("/api/checklists", json={"text": "коротко"})
    assert res.status_code == 400
    body = res.json()
    assert set(body) >= {"kind", "message", "retryable", "request_id"}
    assert body["kind"] == "insufficient_input"
    assert body["retryable"] is False


def test_openapi_snapshot() -> None:
    from app.settings import reset_settings
    from app.main import create_app

    reset_settings()
    app = create_app()
    schema = app.openapi()
    snapshot = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    assert schema["paths"].keys() == expected["paths"].keys()
    for path, item in expected["paths"].items():
        assert set(item.keys()) <= set(schema["paths"][path].keys())
