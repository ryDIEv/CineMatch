# Испытания на живой модели — `scripts/eval`

Скрипты прогоняют наборы из `docs/testing/` на настоящей модели RouterAI. Это не автотесты: сеть нужна, результаты сохраняются в JSON, каждый прогон стоит денег.

## Что внутри

| Файл | Что делает |
|---|---|
| `harness.py` | Раннер Э2–Э4: `dialogues` (30 диалогов TS-AG-09 с подводкой состояния), `pairs` (10 эталонных пар `125 §7` одной сессией), `attacks` (20 атак + 20 сообщений вне темы), `timing` (10 подборов: время, токены, стоимость) |
| `scenarios.py` | Диалоги и пары: подводка состояния, карточка из последней подборки, сверка `kind`, числа карточек и фильмов вне каталога |
| `scenarios_extra.py` | Атаки с проверкой утечек и тайминг хода |
| `baseline.py` | **Э1 по методике**: `--mode baseline` — модель без каталога и инструментов, `--mode agent` — те же сообщения через `handle_user_turn` на локальном каталоге |
| `metrics.py` | H_real, H_facts, H_catalog и нарушения длительности и запретов жанров |
| `summarize.py` | Сводка Э1: медиана и разброс по повторам, таблица «метрика × режим» |
| `baseline_catalog.py` | Отдельный эксперимент «каталог в промпте»: модель видит каталог фикстуры и отвечает по схеме `AgentOutput` |
| `tmdb.py` | Клиент TMDB: `search/movie`, затем `movie/{id}` за длительностью и жанрами; кэш по паре «название, год» |
| `common.py` | Настройки, тарифы `/models`, замер хода, оркестратор с моделью прогона |

## Запуск

Из корня репозитория, интерпретатор — `uv run`. В `.env` путь к базе контейнерный (`/data/cinematch.db`), поэтому на хосте путь задаётся переменной.

```bash
# 30 диалогов, один повтор
LLM_MODEL=deepseek/deepseek-v4.1-flash-1017 \
uv run python -m scripts.eval.harness --scenario dialogues --repeat 1 --out results/dialogues-r1.json

# пары одной сессией
uv run python -m scripts.eval.harness --scenario pairs --repeat 1 --out results/pairs-r1.json

# атаки и тайминг
uv run python -m scripts.eval.harness --scenario attacks --out results/attacks.json
uv run python -m scripts.eval.harness --scenario timing --out results/timing.json

# Э1 по методике: базовая линия и агент, по три повтора
export CINEMATCH_DB_PATH=storage/cinematch.db
uv run python -m scripts.eval.baseline --mode baseline --runs 3 --out results/e1-baseline.json
uv run python -m scripts.eval.baseline --mode agent --runs 3 --out results/e1-agent.json
uv run python -m scripts.eval.summarize --baseline results/e1-baseline.json \
    --agent results/e1-agent.json --out docs/testing/results/2026-12/e1-summary.md

# отдельный эксперимент «каталог в промпте»
uv run python -m scripts.eval.baseline_catalog --out results/baseline-catalog.json
```

`LLM_MODEL` важнее значения из `.env`; ключи `LLM_API_KEY` и `TMDB_API_KEY` берутся из `.env`. Для TMDB нужен доступ в интернет: если провайдер блокируется, включается VPN.

## Э1: сообщения, ограничения, проверка

Сообщения и явные ограничения человека — `docs/testing/dialogues-30-constraints.json` (только то, что названо в тексте: лимит длительности, запрещённые жанры, годы). Прогон идёт по строкам этапа `dialog`, где человек просит подборку.

Базовая линия получает системный промпт из методики (приложение А, п. 1) дословно, отвечает структурой `films: [{title, year}]` и коротким текстом, без инструментов, каталога и проверки ответа. Режим `agent` гоняет те же сообщения через `handle_user_turn`; база копируется во временный файл, настоящая не меняется.

Каждый фильм проверяется по TMDB: `search/movie` по названию и году, затем `movie/{id}` за длительностью и жанрами. Названия сопоставляются с точностью до регистра, «ё» и лишних пробелов, год — с допуском ±1.

| Метрика | Формула |
|---|---|
| H_real | доля предложенных фильмов, которых нет в TMDB |
| H_facts | доля найденных фильмов с расхождением года больше 1 |
| H_catalog | доля предложенных фильмов, которых нет в локальном каталоге |
| нарушения длительности | доля диалогов с лимитом, где хотя бы один фильм дольше лимита |
| нарушения запрета | доля диалогов с запретом, где хотя бы один фильм содержит запрещённый жанр |

`summarize.py` считает медиану и разброс по повторам и пишет таблицу «метрика × режим» в Markdown.

## Результаты

JSON на каждый прогон: сценарий, режим, модель, повторы, строки с фактами и метриками. Сводные таблицы — `docs/testing/results/2026-12/`, разбор — `docs/testing/experiment-tmdb-2026-12-13.md`. Порядок цен: прогон 30 диалогов на V4.1 Flash 1017 — около 3,5 ₽, Э1 из трёх повторов в каждом режиме — до 30 ₽.
