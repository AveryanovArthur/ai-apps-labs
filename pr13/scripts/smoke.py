"""Димова перевірка вже запущеного сервера (без секрету в виводі)."""

from __future__ import annotations

import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def main() -> int:
    with httpx.Client(timeout=30.0) as client:
        h = client.get(f"{BASE}/api/health")
        h.raise_for_status()
        body = h.json()
        assert body.get("version"), "health без version"
        page = client.get(f"{BASE}/")
        assert page.status_code == 200
        assert "Чек-лист" in page.text
        note = (
            "Треба до п'ятниці лендінг акції з формою заявки, інтеграцією CRM "
            "і вичиткою текстів. QA перед релізом."
        )
        created = client.post(f"{BASE}/api/checklists", json={"text": note, "owner_id": "smoke"})
        if created.status_code not in {200, 201}:
            print("генерація", created.status_code, created.text[:300])
            return 1
        data = created.json()
        assert data.get("tasks")
        got = client.get(f"{BASE}/api/checklists/{data['id']}")
        assert got.status_code == 200
    print("smoke ok", body.get("provider_kind"), "tasks", len(data["tasks"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
