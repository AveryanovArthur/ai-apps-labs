"""Сценарій для API/UI: ідемпотентність, кеш, версії. Сирий текст моделі не зберігаємо."""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from .cache import cache_key, expires_at, owner_hash
from .errors import AppError
from .gateway import Gateway
from .models import (
    PROMPT_VERSION,
    SCHEMA_VERSION,
    ChecklistCreate,
    ChecklistOut,
    ChecklistUpdate,
    ModelChecklist,
)
from .observability import log_event
from .orchestration import Orchestrator
from .settings import Settings, get_settings
from .storage import Storage

MIN_CHARS = 30
MAX_CHARS = 8000
SAMPLE_TEXT = (
    "Треба до п'ятниці лендінг акції: герой-блок, форма заявки (ім'я, телефон, згода), "
    "інтеграція лідів у CRM, хтось має вичитати тексти. Оплату на лендінгу не робимо. QA — перед релізом."
)


def _hash_body(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ChecklistService:
    def __init__(self, storage: Storage, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.storage = storage
        self.gateway = Gateway(storage, self.settings)
        self.orchestrator = Orchestrator(self.gateway, self.settings)

    def create(
        self,
        data: ChecklistCreate,
        *,
        request_id: str,
        idempotency_key: str | None,
    ) -> tuple[ChecklistOut, int]:
        text = data.text.strip()
        if len(text) < MIN_CHARS:
            raise AppError("insufficient_input", f"Потрібно щонайменше {MIN_CHARS} символів.")
        if len(text) > MAX_CHARS:
            raise AppError("validation", f"Максимум {MAX_CHARS} символів.")

        body_hash = _hash_body(data.model_dump())
        if idempotency_key:
            existing = self.storage.get_idempotency(idempotency_key)
            if existing:
                if existing["body_hash"] != body_hash:
                    raise AppError("conflict")
                saved = self.get(existing["checklist_id"], request_id=request_id)
                return saved, 200

        tz = data.timezone or self.settings.tz_default
        progress = ["validate_input"]
        key = cache_key(
            text=text,
            owner_id=data.owner_id,
            project_name=data.project_name,
            timezone_name=tz,
            settings=self.settings,
        )
        if not data.bypass_cache:
            cached = self.storage.cache_get(key)
            if cached:
                out = self._persist_new(
                    data, text, tz, ModelChecklist.model_validate(cached["model"]), cached["origin"], True, progress, request_id
                )
                log_event(
                    "checklist_cached",
                    request_id=request_id,
                    checklist_id=out.id,
                    cached=True,
                    origin="cache",
                    owner_hash=owner_hash(data.owner_id),
                )
                if idempotency_key:
                    self.storage.put_idempotency(idempotency_key, body_hash, out.id)
                return out, 201

        model, _raw, meta = self.orchestrator.generate(
            text=text,
            project_name=data.project_name,
            timezone_name=tz,
            owner_id=data.owner_id,
            request_id=request_id,
            progress=progress,
        )
        origin = meta["origin"]
        if self.settings.cache_ttl_seconds:
            self.storage.cache_put(
                key,
                {"model": model.model_dump(), "origin": origin},
                expires_at(self.settings.cache_ttl_seconds),
            )
        out = self._persist_new(data, text, tz, model, origin, False, progress, request_id)
        if idempotency_key:
            self.storage.put_idempotency(idempotency_key, body_hash, out.id)
        log_event(
            "checklist_created",
            request_id=request_id,
            checklist_id=out.id,
            origin=origin,
            cached=False,
            owner_hash=owner_hash(data.owner_id),
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
        )
        return out, 201

    def _persist_new(
        self,
        data: ChecklistCreate,
        text: str,
        tz: str,
        model: ModelChecklist,
        origin: str,
        cached: bool,
        progress: list[str],
        request_id: str,
    ) -> ChecklistOut:
        progress.append("persist")
        cid = "cl_" + uuid4().hex[:12]
        payload = self._to_out(cid, 1, model, origin, cached, False, progress, request_id)
        self.storage.insert_checklist(cid, data.owner_id, text, data.project_name, tz)
        dump = payload.model_dump(mode="json")
        self.storage.add_version(cid, 1, dump, "cache" if cached else origin, False)
        if cached:
            payload.origin = "cache"
            payload.cached = True
        return payload

    def get(self, checklist_id: str, *, request_id: str) -> ChecklistOut:
        row = self.storage.get_checklist(checklist_id)
        if not row or not row.get("current"):
            raise AppError("not_found")
        payload = json.loads(row["current"]["payload"])
        payload["request_id"] = request_id
        return ChecklistOut.model_validate(payload)

    def versions(self, checklist_id: str) -> dict:
        if not self.storage.get_checklist(checklist_id):
            raise AppError("not_found")
        items = self.storage.list_versions(checklist_id)
        return {
            "id": checklist_id,
            "versions": [
                {
                    "version": i["version"],
                    "origin": i["origin"],
                    "edited": bool(i["edited"]),
                    "created_at": i["created_at"],
                }
                for i in items
            ],
        }

    def get_version(self, checklist_id: str, version: int, *, request_id: str) -> ChecklistOut:
        row = self.storage.get_version(checklist_id, version)
        if not row:
            raise AppError("not_found")
        payload = json.loads(row["payload"])
        payload["request_id"] = request_id
        return ChecklistOut.model_validate(payload)

    def update(self, checklist_id: str, patch: ChecklistUpdate, *, request_id: str) -> ChecklistOut:
        current = self.get(checklist_id, request_id=request_id)
        model = ModelChecklist(
            title=patch.title,
            tasks=patch.tasks,
            assumptions=patch.assumptions,
            insufficient_data=patch.insufficient_data,
            clarifying_questions=patch.clarifying_questions,
        )
        from .validation import validate_domain

        validate_domain(model)
        ver = self.storage.next_version(checklist_id)
        out = self._to_out(
            checklist_id,
            ver,
            model,
            current.origin,
            False,
            True,
            ["persist"],
            request_id,
        )
        self.storage.add_version(checklist_id, ver, out.model_dump(mode="json"), current.origin, True)
        return out

    def retry(self, checklist_id: str, *, request_id: str, idempotency_key: str | None) -> tuple[ChecklistOut, int]:
        row = self.storage.get_checklist(checklist_id)
        if not row:
            raise AppError("not_found")
        data = ChecklistCreate(
            text=row["source_text"],
            owner_id=row["owner_id"],
            project_name=row["project_name"],
            timezone=row["timezone"],
            bypass_cache=True,
        )
        return self.create(data, request_id=request_id, idempotency_key=idempotency_key)

    def health(self) -> dict:
        day = __import__("datetime").date.today().isoformat()
        calls, tokens = self.storage.get_budget(day)
        circuit = self.gateway.circuit.state
        ai = self.settings.ai_enabled
        ready = circuit != "open" and (ai or self.settings.allow_mock_fallback)
        return {
            "status": "ok",
            "ready": ready,
            "version": self.settings.app_version,
            "ai_enabled": ai,
            "provider_kind": self.settings.provider_kind,
            "circuit": circuit,
            "budget": {
                "calls_used": calls,
                "calls_limit": self.settings.budget_daily_calls,
                "tokens_used": tokens,
                "tokens_limit": self.settings.budget_daily_tokens,
            },
        }

    def _to_out(
        self,
        cid: str,
        version: int,
        model: ModelChecklist,
        origin: str,
        cached: bool,
        edited: bool,
        progress: list[str],
        request_id: str,
    ) -> ChecklistOut:
        return ChecklistOut(
            id=cid,
            version=version,
            title=model.title,
            tasks=model.tasks,
            assumptions=model.assumptions,
            insufficient_data=model.insufficient_data,
            clarifying_questions=model.clarifying_questions,
            origin="cache" if cached else origin,  # type: ignore[arg-type]
            cached=cached,
            edited=edited,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            progress=progress,
            request_id=request_id,
        )
