"""Контракти даних. Схема відповіді моделі — extra=forbid."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1"
PROMPT_VERSION = "v1"
Origin = Literal["main", "fallback", "cache", "mock", "recorded"]
Priority = Literal["must", "should", "could"]
Stage = Literal["validate_input", "context", "model_call", "validate_output", "persist"]


class TaskItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(min_length=3, max_length=160)
    details: str = Field(default="", max_length=800)
    priority: Priority
    deadline: Optional[str] = None
    depends_on: list[str] = Field(default_factory=list)

    @field_validator("deadline")
    @classmethod
    def _iso_date(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        date.fromisoformat(v)
        return v


class ModelChecklist(BaseModel):
    """Те, що дозволено повернути моделі. extra=forbid відсікає зайві поля."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=160)
    tasks: list[TaskItem] = Field(min_length=1, max_length=30)
    assumptions: list[str] = Field(default_factory=list, max_length=12)
    insufficient_data: bool = False
    clarifying_questions: list[str] = Field(default_factory=list, max_length=8)


class ChecklistCreate(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    owner_id: str = Field(default="local-user", min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    project_name: Optional[str] = Field(default=None, max_length=120)
    timezone: Optional[str] = Field(default=None, max_length=64)
    bypass_cache: bool = False


class ChecklistUpdate(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    tasks: list[TaskItem] = Field(min_length=1, max_length=30)
    assumptions: list[str] = Field(default_factory=list)
    insufficient_data: bool = False
    clarifying_questions: list[str] = Field(default_factory=list)


class ChecklistOut(BaseModel):
    id: str
    version: int
    title: str
    tasks: list[TaskItem]
    assumptions: list[str]
    insufficient_data: bool
    clarifying_questions: list[str]
    origin: Origin
    cached: bool
    edited: bool = False
    prompt_version: str
    schema_version: str
    progress: list[str] = Field(default_factory=list)
    request_id: str
    created_at: Optional[datetime] = None


class HealthOut(BaseModel):
    status: str
    ready: bool
    version: str
    ai_enabled: bool
    provider_kind: str
    circuit: Literal["closed", "open", "half_open"]
    budget: dict


class ExampleOut(BaseModel):
    min_chars: int = 30
    max_chars: int = 8000
    sample_text: str
    sample_project: str
