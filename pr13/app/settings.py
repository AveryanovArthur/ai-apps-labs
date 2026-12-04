"""Налаштування: валідація при старті, секрети лише як SecretStr."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

ProviderKind = Literal["mock", "openai_compat", "recorded"]
RecordedMode = Literal["replay", "record", "passthrough"]
MockFailureKind = Literal[
    "",
    "timeout",
    "rate_limit",
    "unavailable",
    "invalid_json",
    "invalid_schema",
    "auth",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Генератор чек-листа"
    app_version: str = "0.1.0"
    app_env: str = "development"
    ai_enabled: bool = True

    provider_kind: ProviderKind = "mock"
    recorded_mode: RecordedMode = "replay"
    recorded_dir: Path = ROOT / "tests" / "recordings"

    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 1200
    llm_connect_timeout_s: float = 5.0
    llm_read_timeout_s: float = 30.0
    llm_total_timeout_s: float = 40.0

    mock_failure_kind: str = ""
    mock_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    mock_delay_ms: int = Field(default=0, ge=0, le=60_000)

    max_concurrency: int = Field(default=4, ge=1, le=32)
    rate_limit_per_user_per_min: int = Field(default=10, ge=1)
    circuit_failure_threshold: int = Field(default=5, ge=1)
    circuit_reset_timeout_s: float = Field(default=30.0, ge=1.0)
    retry_max_attempts: int = Field(default=2, ge=1, le=4)
    retry_base_delay_ms: int = Field(default=200, ge=0)
    allow_mock_fallback: bool = False

    budget_daily_calls: int = Field(default=80, ge=1)
    budget_daily_tokens: int = Field(default=200_000, ge=1000)
    budget_usd_per_1k_input: float = 0.00015
    budget_usd_per_1k_output: float = 0.0006

    cache_ttl_seconds: int = Field(default=86_400, ge=0)
    sqlite_path: Path = ROOT / "data" / "app.db"
    log_path: Path = ROOT / "logs" / "app.jsonl"
    log_max_bytes: int = 1_048_576
    log_backup_count: int = 3

    context_token_budget: int = Field(default=3500, ge=500)
    tz_default: str = "Europe/Kyiv"
    live_tests: int = 0

    @field_validator("mock_failure_kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        allowed = {
            "",
            "timeout",
            "rate_limit",
            "unavailable",
            "invalid_json",
            "invalid_schema",
            "auth",
        }
        if v not in allowed:
            raise ValueError(f"MOCK_FAILURE_KIND має бути одним з {sorted(allowed)}")
        return v

    @model_validator(mode="after")
    def _cross(self) -> "Settings":
        if self.llm_total_timeout_s < self.llm_read_timeout_s:
            raise ValueError("LLM_TOTAL_TIMEOUT_S не може бути меншим за LLM_READ_TIMEOUT_S")
        if self.provider_kind == "openai_compat" and self.ai_enabled:
            if not self.llm_api_key.get_secret_value() and "localhost" not in self.llm_base_url and "127.0.0.1" not in self.llm_base_url:
                # Локальні сервери часто приймають порожній ключ; хмара — ні.
                raise ValueError("Для openai_compat потрібен LLM_API_KEY (крім localhost)")
        return self


_settings: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        _settings.log_path.parent.mkdir(parents=True, exist_ok=True)
        _settings.recorded_dir.mkdir(parents=True, exist_ok=True)
    return _settings


def reset_settings() -> None:
    global _settings
    _settings = None
