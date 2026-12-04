from __future__ import annotations

from fastapi.testclient import TestClient


def test_generate_landing(client: TestClient, sample_text: str) -> None:
    res = client.post(
        "/api/checklists",
        json={"text": sample_text, "project_name": "Акція"},
        headers={"Idempotency-Key": "idem-1"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["origin"] in {"mock", "cache"}
    assert body["tasks"]
    titles = " ".join(t["title"] for t in body["tasks"]).lower()
    assert "лендінг" in titles
    assert body["prompt_version"] == "v1"


def test_idempotency(client: TestClient, sample_text: str) -> None:
    headers = {"Idempotency-Key": "same-key"}
    a = client.post("/api/checklists", json={"text": sample_text}, headers=headers)
    b = client.post("/api/checklists", json={"text": sample_text}, headers=headers)
    assert a.status_code == 201
    assert b.status_code == 200
    assert a.json()["id"] == b.json()["id"]
    c = client.post("/api/checklists", json={"text": sample_text + " ще CRM деталі потрібні обов'язково!"}, headers=headers)
    assert c.status_code == 409
    assert c.json()["kind"] == "conflict"


def test_cache_then_retry(client: TestClient, sample_text: str) -> None:
    first = client.post("/api/checklists", json={"text": sample_text}).json()
    second = client.post("/api/checklists", json={"text": sample_text}).json()
    assert second["cached"] is True
    assert second["origin"] == "cache"
    retried = client.post(f"/api/checklists/{first['id']}/retry")
    assert retried.status_code == 201
    assert retried.json()["cached"] is False


def test_edit_creates_version(client: TestClient, sample_text: str) -> None:
    created = client.post("/api/checklists", json={"text": sample_text}).json()
    payload = {
        "title": created["title"] + " (ред.)",
        "tasks": created["tasks"],
        "assumptions": created["assumptions"],
        "insufficient_data": created["insufficient_data"],
        "clarifying_questions": created["clarifying_questions"],
    }
    upd = client.put(f"/api/checklists/{created['id']}", json=payload)
    assert upd.status_code == 200
    assert upd.json()["version"] == 2
    assert upd.json()["edited"] is True
    vers = client.get(f"/api/checklists/{created['id']}/versions").json()
    assert len(vers["versions"]) == 2


def test_timeout_kind(tmp_path, monkeypatch, sample_text) -> None:
    from app.settings import reset_settings
    from app.main import create_app

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LOG_PATH", str(tmp_path / "t.jsonl"))
    monkeypatch.setenv("MOCK_FAILURE_KIND", "timeout")
    reset_settings()
    with TestClient(create_app()) as client:
        res = client.post("/api/checklists", json={"text": sample_text})
        assert res.status_code == 504
        assert res.json()["kind"] == "timeout"
        assert client.get("/api/health").json()["circuit"] in {"closed", "open", "half_open"}
