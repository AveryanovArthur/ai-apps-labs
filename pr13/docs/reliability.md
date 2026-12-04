# Надійність

## Карта залежностей і збоїв

```mermaid
flowchart TD
  UI --> API
  API --> SQLite
  API --> LLM
  SQLite -->|файл зайнятий / диск| E1[internal]
  LLM -->|connect timeout| E2[timeout]
  LLM -->|read timeout| E2
  LLM -->|429 Retry-After| E3[rate_limit]
  LLM -->|401| E4[auth]
  LLM -->|5xx / мережа| E5[provider_unavailable]
  LLM -->|битий JSON| E6[invalid_output]
  Budget -->|ліміт дня| E7[budget_exceeded]
  Circuit -->|open| E8[circuit_open]
```

| Залежність | Типові збої | Що бачить клієнт |
|---|---|---|
| Процес FastAPI | падіння воркера | з'єднання розірвано |
| SQLite | диск, блокування | `internal` |
| LLM HTTP | таймаут, 429, 5xx | каталог вище |
| Файловий журнал | немає прав на запис | робота триває, подія втрачена (логер не валить запит) |

## Таймаути

| Рівень | Налаштування | Призначення |
|---|---|---|
| Підключення | `LLM_CONNECT_TIMEOUT_S` (5) | TCP/TLS до провайдера |
| Читання | `LLM_READ_TIMEOUT_S` (30) | очікування тіла |
| Загальний дедлайн виклику | `LLM_TOTAL_TIMEOUT_S` (40) | стіна між кроками оркестрації |
| Семафор | той самий total | не чекати в черзі довше за дедлайн |

Спільний дедлайн: оркестрація робить щонайбільше **два** виклики (основний + 1 повтор валідації). Кожен обмежений total timeout. Повторів шлюзу — `RETRY_MAX_ATTEMPTS` (типово 2) лише для `timeout` / `provider_unavailable` / `rate_limit`.

## Повтори

- Exponential backoff + jitter у `app/gateway.py`.
- Якщо є `Retry-After` — чекаємо не менше цього значення.
- Клієнт httpx **без** внутрішніх повторів (не дублюємо SDK).
- Невалідний JSON: **один** повтор з текстом помилки валідації, далі `invalid_output` без сирого тексту.

## Семафор і rate limit

- `MAX_CONCURRENCY` — одночасні виклики моделі на процес.
- `RATE_LIMIT_PER_USER_PER_MIN` — на `owner_id`, відповідь 429 + `Retry-After`.

## Circuit breaker

Стани `closed` → `open` (після `CIRCUIT_FAILURE_THRESHOLD` збоїв) → `half_open` (після `CIRCUIT_RESET_TIMEOUT_S`) → `closed` при успішному зонді.

Стан видно в `GET /api/health` (`circuit`) і в журналі (`circuit` у allowlist).

## Сходинки погіршення

1. Основний `PROVIDER_KIND` (`openai_compat` / `recorded`).
2. `ALLOW_MOCK_FALLBACK=true` — при збої або `AI_ENABLED=false` віддаємо mock, `origin=fallback`.
3. `AI_ENABLED=false` без fallback — `ai_disabled`, UI показує повідомлення, health `ready=false`.
4. Кеш — відповідь без нового виклику, `origin=cache`.

## Каталог помилок

Див. `app/errors.py` і паспорт. Обробник `Exception` → `internal` (без traceback клієнту).

## Навмисні збої

```bash
# з папки pr13, mock
MOCK_FAILURE_KIND=timeout uvicorn app.main:app
MOCK_FAILURE_KIND=unavailable uvicorn app.main:app
MOCK_FAILURE_KIND=invalid_json uvicorn app.main:app
```

Очікування: відповідний `kind`, чек-лист не з'являється, текст нотатки на формі лишається.
