# ADR 003. Єдиний інтерфейс провайдера й OpenAI-сумісний HTTP

- Статус: прийнято
- Дата: 2026-11-27
- Етап: ПР14

## Контекст

Потрібні mock (тести), recorded (відтворюваність eval), хмарний API і локальні сервери (Ollama, LM Studio). SDK OpenAI вміє повторювати запити — це конфліктує з нашими backoff/circuit.

## Рішення

1. Абстракція `ChatProvider.complete(messages, params) -> ProviderResult`.
2. Реалізації: `mock`, `openai_compat` (httpx, **0 автоматичних повторів**), `recorded` (обгортка).
3. Основна модель за замовчуванням — `gpt-4o-mini`; локальна — через той самий клієнт і `LLM_BASE_URL`.
4. Вибір — `PROVIDER_KIND` і `LLM_MODEL` у settings, не гілки в `service.py`.

## Наслідки

- Зміна моделі не чіпає валідацію й UI.
- Таймаути й Retry-After контролюємо в `gateway.py`.
- Recorded пише касети без заголовка Authorization.
- Обмеження: провайдери без chat-completions потребують нового адаптера (окремий ADR).
