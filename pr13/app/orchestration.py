"""Збір контексту, виклик моделі, валідація, рівно один повтор при невалідному виході."""

from __future__ import annotations

from datetime import date

from .errors import AppError
from .gateway import Gateway
from .models import PROMPT_VERSION, SCHEMA_VERSION, ModelChecklist
from .observability import log_event
from .prompts import estimate_tokens, render
from .settings import Settings
from .validation import error_feedback, validate_model_output


class Orchestrator:
    def __init__(self, gateway: Gateway, settings: Settings) -> None:
        self.gateway = gateway
        self.settings = settings

    def generate(
        self,
        *,
        text: str,
        project_name: str | None,
        timezone_name: str,
        owner_id: str,
        request_id: str,
        progress: list[str],
    ) -> tuple[ModelChecklist, str, dict]:
        progress.append("context")
        today = date.today().isoformat()
        system, note = render(
            user_text=text,
            today=today,
            timezone_name=timezone_name,
            project_name=project_name,
            token_budget=self.settings.context_token_budget,
        )
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": f"Нотатка вже вставлена в інструкцію між роздільниками. Сформуй JSON чек-листа.\n{note[:200]}",
            },
        ]
        progress.append("model_call")
        result = self.gateway.complete(
            messages,
            owner_id=owner_id,
            request_id=request_id,
            estimated_tokens=estimate_tokens(system) + 400,
        )
        progress.append("validate_output")
        try:
            model = validate_model_output(result.text, text)
        except AppError as exc:
            if exc.kind != "invalid_output":
                raise
            log_event("invalid_output_retry", request_id=request_id, kind="invalid_output")
            messages.append({"role": "assistant", "content": result.text[:1500]})
            messages.append({"role": "user", "content": error_feedback(exc)})
            result = self.gateway.complete(
                messages,
                owner_id=owner_id,
                request_id=request_id,
                estimated_tokens=estimate_tokens(system) + 400,
            )
            try:
                model = validate_model_output(result.text, text)
            except AppError as exc2:
                if exc2.kind == "invalid_output":
                    raise AppError("invalid_output") from exc2
                raise

        meta = {
            "origin": result.origin if result.origin in {"main", "fallback", "mock", "recorded"} else "main",
            "prompt_version": PROMPT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
        }
        if self.gateway.provider.kind == "mock" and meta["origin"] == "main":
            meta["origin"] = "mock"
        if self.gateway.provider.kind == "recorded":
            meta["origin"] = "recorded"
        return model, result.text, meta
