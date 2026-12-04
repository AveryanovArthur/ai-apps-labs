# Генератор чек-листа задач і дедлайнів із хаотичного ТЗ

Індивідуальний навчальний проєкт курсу «Розробка застосунків зі штучним інтелектом» (етапи ПР13–ПР20).

**Користувач:** менеджер продукту / тімлід. **Дія:** вставити чорнову нотатку → отримати структурований чек-лист → виправити й зберегти версію.

Мова інтерфейсу, документів і коментарів — українська. Python **3.11**.

## Швидкий старт

```bash
cd pr13
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
python scripts/init_data.py
python -m uvicorn app.main:app --reload --port 8000
```

Відкрийте http://127.0.0.1:8000  
Перевірка живих: `python scripts/smoke.py` (сервер має бути запущений).  
Тести без мережі: `pytest`.  
Оцінювання: `python eval/run.py`.

Типовий провайдер — `PROVIDER_KIND=mock` (ключ не потрібен).

## Документи етапів

| Файл | Етап |
|---|---|
| [docs/passport.md](docs/passport.md) | ПР13 |
| [docs/architecture.md](docs/architecture.md), [docs/api.md](docs/api.md), [docs/adr/](docs/adr/) | ПР14 |
| [docs/backlog.md](docs/backlog.md), [eval/cases.json](eval/cases.json) | ПР14–19 |
| [prompts/checklist/v1.md](prompts/checklist/v1.md) | ПР15 |
| [docs/reliability.md](docs/reliability.md), [docs/measurements.md](docs/measurements.md) | ПР18 |
| [docs/ui-states.md](docs/ui-states.md) | ПР17 |
| [docs/evaluation.md](docs/evaluation.md) | ПР19 |
| [docs/deployment.md](docs/deployment.md) | ПР20 |
| [AI_USAGE.md](AI_USAGE.md) | прозорість ШІ |

## Структура коду

```
app/settings.py        налаштування, SecretStr
app/models.py          схеми входу/виходу
app/storage.py         SQLite
app/providers/         mock, openai_compat, recorded
app/gateway.py         таймаути, retries, circuit, бюджет
app/orchestration.py   промпт, виклик, 1 повтор валідації
app/service.py         ідемпотентність, кеш, версії
app/main.py            HTTP + UI, /api/health без моделі
```

## Чекліст самоперевірки перед захистом

- [ ] Health віддає `version` і `circuit`, не викликаючи модель
- [ ] Невалідний JSON → `invalid_output`, сирий текст не на екрані
- [ ] Подвійний submit не створює два різні чек-листи з одним ключем
- [ ] Журнал без тексту нотатки й без ключа
- [ ] `pytest` зелений без `LIVE_TESTS`
- [ ] Можна пояснити таблицю модель/код/людина з паспорта
