# Контракт HTTP API

База: `/api`. Усі відповіді помилок — один об'єкт. Успішні відповіді — JSON UTF-8.

## Єдина помилка

```json
{
  "kind": "validation",
  "message": "Текст має містити щонайменше 30 символів.",
  "retryable": false,
  "request_id": "7c2e1b0a-…"
}
```

Поля обов'язкові. `kind` — лише з каталогу в паспорті. `message` — українською, без сирого виходу моделі, без ключів.

Заголовок відповіді: `X-Request-ID` (ехо або згенерований).

## Стани тривалої операції

Генерація в цій версії **синхронна** (див. ADR 001): клієнт чекає HTTP-відповідь. Щоб UI міг показати етапи й скасувати запит:

- етапи віддаються в полі `progress` успішної відповіді (факт виконаних кроків);
- скасування — `AbortController` на клієнті (розрив HTTP); сервер позначає задачу `cancelled`, якщо ще не записав результат;
- **[далі]** окремий ресурс `GET /api/jobs/{id}` з подіями SSE, якщо з'явиться фоновий воркер.

Подія (для журналу й майбутнього SSE):

```json
{
  "event": "stage",
  "stage": "model_call",
  "request_id": "…",
  "at": "2026-11-27T19:00:00+00:00"
}
```

Стадії: `validate_input` → `context` → `model_call` → `validate_output` → `persist`.

## `GET /api/health`

Без виклику моделі. Завжди відповідає, навіть якщо circuit `open` (тоді `ready=false`).

Успіх `200`:

```json
{
  "status": "ok",
  "ready": true,
  "version": "0.1.0",
  "ai_enabled": true,
  "provider_kind": "mock",
  "circuit": "closed",
  "budget": { "calls_used": 0, "calls_limit": 80, "tokens_used": 0, "tokens_limit": 200000 }
}
```

`ready=false`, якщо circuit `open` або `AI_ENABLED=false` без fallback — все одно `200`, щоб проби здоров'я не плутати з падінням процесу. Оркестратор може дивитися на `ready`.

## `POST /api/checklists`

Створити (згенерувати) чек-лист.

Заголовки:

- `Idempotency-Key` (обов'язковий для UI; без нього сервер прийме запит, але повторне натискання створить дублікат);
- `X-Request-ID` (необов'язковий).

Запит:

```json
{
  "text": "Треба до 5 грудня лендінг…",
  "owner_id": "local-user",
  "project_name": "Лендінг акції",
  "timezone": "Europe/Kyiv",
  "bypass_cache": false
}
```

| Поле | Тип | Обмеження |
|---|---|---|
| `text` | string | 30–8000 символів |
| `owner_id` | string | 1–64, `[a-zA-Z0-9_-]+`, типово `local-user` |
| `project_name` | string \| null | до 120 |
| `timezone` | string | IANA, типово з налаштувань |
| `bypass_cache` | bool | true на «Повторити» |

Успіх `201`:

```json
{
  "id": "cl_…",
  "version": 1,
  "title": "Запуск лендінга",
  "tasks": [
    {
      "id": "t1",
      "title": "Зверстати лендінг",
      "details": "…",
      "priority": "must",
      "deadline": "2026-12-05",
      "depends_on": []
    }
  ],
  "assumptions": [],
  "insufficient_data": false,
  "clarifying_questions": [],
  "origin": "mock",
  "cached": false,
  "prompt_version": "v1",
  "schema_version": "1",
  "progress": ["validate_input", "context", "model_call", "validate_output", "persist"],
  "request_id": "…"
}
```

Помилки: `400 validation` / `insufficient_input`, `409 conflict`, `429 rate_limit` (+ `Retry-After`), `402` не використовуємо — бюджет як `429 budget_exceeded`, `503 provider_unavailable` / `circuit_open` / `ai_disabled`, `504 timeout`, `502 invalid_output`, `500 internal`.

## `GET /api/checklists/{id}`

`200` — поточна версія. `404 not_found`.

## `GET /api/checklists/{id}/versions`

`200`: `{ "id", "versions": [ { "version", "created_at", "origin" } ] }`.

## `GET /api/checklists/{id}/versions/{n}`

`200` — знімок версії.

## `PUT /api/checklists/{id}`

Редагування людиною. Тіло — той самий структурований результат без службових полів генерації (або повний `ChecklistUpdate`). Створює **нову версію**. `origin` стає незмінним з попередньої генерації; додається `"edited": true`.

## `POST /api/checklists/{id}/retry`

Нова генерація з тим самим текстом, `bypass_cache=true`, нова версія / новий id варіанта. Тіло опційне: `{ "bypass_cache": true }`.

## `GET /api/example`

Повертає приклад нотатки й ліміти для порожнього стану UI (`max_chars`, `min_chars`).

## Ідемпотентність

Повтор `POST /api/checklists` з тим самим ключем і **тим самим тілом** протягом 24 год повертає збережену відповідь `200` (не `201`). Інше тіло — `409 conflict`.
