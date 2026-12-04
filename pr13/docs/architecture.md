# Архітектура

Позначки стану: **[зараз]** — реалізовано в цьому репозиторії; **[далі]** — свідомо відкладено.

## Контекст

```mermaid
flowchart LR
  U["Менеджер продукту / тімлід"]
  B["Браузер"]
  A["Застосунок pr13\nFastAPI"]
  P["Провайдер LLM\nOpenAI-сумісний API\nабо mock/recorded"]
  FS["Файли хоста\nSQLite, JSONL, кеш"]

  U -->|"HTTPS/HTTP, форма"| B
  B -->|"HTTP JSON\nIdempotency-Key, X-Request-ID"| A
  A -->|"HTTPS chat/completions\nBearer (SecretStr)"| P
  A -->|"файли процесу"| FS
```

Зовнішній актор — одна людина в браузері. Єдина зовнішня залежність часу виконання — LLM API (у тестах її замінює mock/recorded).

## Контейнери

```mermaid
flowchart TB
  subgraph browser [Браузер]
    UI["Статична сторінка + fetch"]
  end
  subgraph app [Процес Python]
    GW_HTTP["Шар HTTP app/main.py"]
    SVC["Сервіс app/service.py"]
    ORCH["Оркестрація app/orchestration.py"]
    GATE["Шлюз app/gateway.py"]
    PROV["Провайдери"]
    ST["Сховище SQLite"]
    CACHE["Кеш"]
    LOG["Журнал JSONL"]
  end
  LLM["LLM API"]

  UI -->|"HTTP JSON"| GW_HTTP
  GW_HTTP --> SVC
  SVC --> ST
  SVC --> ORCH
  ORCH --> CACHE
  ORCH --> GATE
  GATE --> PROV
  PROV -->|"HTTP"| LLM
  SVC --> LOG
  GATE --> LOG
```

Протоколи:

- Браузер ↔ застосунок: HTTP/1.1, JSON, UTF-8. UI **не** викликає модель напряму.
- Застосунок ↔ LLM: HTTP POST `/chat/completions` (OpenAI-сумісний).
- Сховище: SQLite, локальний файл `data/app.db`.
- Журнал: JSON Lines, `logs/app.jsonl`.

## Межа модель / код / людина

Див. таблицю в `docs/passport.md`. Коротко: модель лише пропонує JSON задач; код валідує, рахує, пише, кешує; людина затверджує й редагує.

## Сховища

| Сховище | Що лежить | Секрети / ПДн | Після перезапуску |
|---|---|---|---|
| SQLite `data/app.db` **[зараз]** | Чек-листи, версії, ідемпотентність, бюджет дня, стан circuit | Текст нотатки зберігається як робочий артефакт користувача локально; ключ API — ні | Дані лишаються |
| Файловий кеш **[зараз]** | Ключ → результат генерації | Ключ — хеш, не сирий текст у імені файлу | Живе до TTL / видалення файлу |
| `logs/app.jsonl` **[зараз]** | Події з allowlist полів | Текст нотатки й ключі заборонені | Ротація за розміром |
| `tests/recordings/` **[зараз]** | Зафіксовані відповіді моделі для replay | Без ключів; кейси без ПДн | У git лише навчальні фікстури |
| Redis / зовнішня черга **[далі]** | — | — | Не використовуємо |

## Що є зараз / що в наступних етапах

| Елемент | ПР13–14 | ПР15 / 18 | ПР17 / 19 / 20 |
|---|---|---|---|
| Паспорт, ADR, каркас шарів, `/api/health` | зараз | | |
| Промпт v1, оркестрація, 3-шарова валідація | | зараз | |
| Recorded, бюджет, кеш, журнал, circuit | | зараз | |
| UI повний шлях, eval 20+, тести безпеки, Docker | | | зараз |

## Шари сервера

Залежності спрямовані всередину: HTTP знає сервіс, сервіс — оркестрацію й сховище, оркестрація — шлюз, шлюз — абстракцію провайдера. Провайдер не імпортує FastAPI.

| Модуль | Відповідальність |
|---|---|
| `app/settings.py` | Налаштування, `SecretStr`, валідація при старті |
| `app/models.py` | Вхідні/вихідні Pydantic-моделі, схема відповіді моделі |
| `app/errors.py` | Каталог помилок, `AppError` |
| `app/storage.py` | SQLite, схема при старті, абстракція репозиторію |
| `app/providers/base.py` | Інтерфейс `ChatProvider` |
| `app/providers/mock.py` | Детермінований вихід і збої |
| `app/providers/openai_compat.py` | HTTP-клієнт без повторів SDK |
| `app/providers/recorded.py` | replay / record / passthrough |
| `app/gateway.py` | Таймаути, семафор, retries+jitter, circuit, бюджет |
| `app/orchestration.py` | Промпт, контекст, виклик, валідація, 1 повтор |
| `app/service.py` | Ідемпотентність, версії, кеш, сценарій для UI |
| `app/main.py` | Маршрути HTTP, health без виклику моделі, UI |
| `app/observability.py` | `request_id`, JSONL, ротація |
| `app/cache.py` | Ключ кешу, TTL, інвалідація |

Контейнер Docker **[ПР20]** пакує цей самий процес; окремого «фронтенд-сервісу» немає.
