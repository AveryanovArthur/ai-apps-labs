# Вимірювання затримки, токенів і вартості

Заповнюйте після прогонів. Джерела: відповідь провайдера (`usage`), журнал `logs/app.jsonl`, `eval/analyze.py`.

Формула вартості:  
`(prompt_tokens / 1000) * BUDGET_USD_PER_1K_INPUT + (completion_tokens / 1000) * BUDGET_USD_PER_1K_OUTPUT`

| Дата | Середовище | Провайдер / модель | Кейс | Затримка, мс | prompt tok | completion tok | Вартість USD | Примітка |
|---|---|---|---|---|---|---|---|---|
| 2026-11-27 | local | mock | n01 лендінг | _заповнити_ | _._ | _._ | 0 | без мережі |
| | local | openai_compat / gpt-4o-mini | n01 | | | | | живий виклик |
| | local | recorded replay | n01 | | | | 0 | касета |
| | | | p50 (n=20) | | | | | |
| | | | p95 (n=20) | | | | | |

Кеш: повтор того самого тексту має `cached=true` і **нульові** токени моделі.

Команда: `python eval/analyze.py --log logs/app.jsonl`
