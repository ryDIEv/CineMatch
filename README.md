# CineMatch

Агент, который за пару фраз подбирает фильм на вечер: учитывает настроение, свободное время, компанию, погоду и историю оценок, объясняет выбор и запоминает оценки.

[![CI](https://github.com/ryDIEv/CineMatch/actions/workflows/docs.yml/badge.svg)](https://github.com/ryDIEv/CineMatch/actions/workflows/docs.yml)
[![Лицензия: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Версия: 0.1.0](https://img.shields.io/github/v/release/ryDIEv/CineMatch)](CHANGELOG.md)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](pyproject.toml)
[![Node 24](https://img.shields.io/badge/node-24-5FA04E.svg)](Dockerfile.frontend)


![Диалог с CineMatch: свободная фраза, три карточки и трасса решений][demo]

[demo]: docs/assets/demo.gif


## Попробовать за три шага

Нужны Docker с Compose, ключ TMDB API и ключ RouterAI.

1. Скопировать образец окружения и вписать три обязательные переменные — `TMDB_API_KEY`, `LLM_API_KEY`, `LLM_MODEL` ([где их взять](#ключи)):

   ```bash
   cp .env.example .env
   ```

2. Поднять приложение:

   ```bash
   docker compose up --build -d
   ```

3. Загрузить каталог фильмов и открыть страницу:

   ```bash
   docker compose run --rm backend python -m scripts.load_catalog
   ```

   Полная загрузка — 500 страниц TMDB, около 10 000 фильмов, примерно 7 минут. Для первой пробы хватит `--pages 10` — это 200 фильмов. Приложение откроется на http://localhost:8080.

## Что умеет

- **Подбирает фильм в диалоге.** Переводит настроение, время, компанию, пожелания, погоду и историю оценок в три фильма из локального каталога TMDB. У каждого — постер, возрастная маркировка и объяснение, почему он подходит.
- **Понимает ответы своими словами.** «Беру второй», «давай посмешнее», «в другой раз» обрабатывает агент, а не меню. Фильм можно выбрать и нажатием на карточку.
- **Показывает основания.** Под подборкой раскрывается трасса: какие данные агент смотрел и какие инструменты вызвал.
- **Помнит оценки.** При следующем визите спрашивает, как прошёл выбранный фильм; просмотренное без CineMatch можно отметить фразой «посмотрел X, на 8 из 10». Следующая подборка учитывает оценки.

## Содержание

- [Архитектура](#архитектура)
- [Как устроен агент](#как-устроен-агент)
- [Стек](#стек)
- [Установка](#установка)
- [Тесты](#тесты)
- [Структура репозитория](#структура-репозитория)
- [Документация](#документация)
- [Версии и журнал изменений](#версии-и-журнал-изменений)
- [Участие и лицензия](#участие-и-лицензия)

## Архитектура

![Контекст системы: пользователь, установщик, CineMatch и внешние сервисы](docs/overall/diagrams/020-context.svg)

Сообщение проходит фиксированный путь. Браузер отправляет его через nginx в `POST /api/v1/messages`; API-слой открывает поток SSE и передаёт текст оркестратору. Оркестратор — обычный код — проверяет лимиты, сессию и этап разговора, затем вызывает классификатор: только класс `cinema` доходит до агента CineMatch, который сам выбирает инструменты `extract_context`, `get_weather`, `find_movies`, `save_choice` и другие. Инструменты читают и пишут в локальную базу; фильмы возвращает каталог, а не модель. После ответа агента проверка сверяет число карточек, их наличие в выдаче `find_movies`, длительность, жанры и пределы текста; только прошедший проверку ответ уходит в SSE событиями `progress` → `response`.

![Компоненты: API-слой, оркестратор, классификатор, агент, инструменты и модуль данных](docs/agents/diagrams/150-components.svg)

| Часть | Что внутри | Документация |
|---|---|---|
| Общая | Контракты, конфигурация, журнал, сборка | [docs/overall](docs/overall/README.md) |
| ИИ-агенты | Оркестратор, классификатор, агент, промпты, инструменты, проверка ответа | [docs/agents](docs/agents/README.md) |
| Данные | SQLite, каталог TMDB, погода, функции-инструменты, профиль вкуса | [docs/data](docs/data/README.md) |
| Интерфейс | REST API с SSE, веб-приложение, Docker Compose | [docs/ui](docs/ui/README.md) |

## Как устроен агент

**Инструменты.** У агента десять инструментов: извлечение контекста вечера, погода, поиск фильмов, карточка фильма со съёмочной группой, поиск по названию, сохранение выбора, сохранение оценки, закрытие выбора, история оценок и профиль вкуса. `user_id`, `exclude_ids`, настроение и автоматические запреты жанров подставляет код — модель их не передаёт ([contracts §7](docs/overall/contracts.md), ADR-008). Инструмента удаления данных у агента нет.

**Защитные механизмы.** Согласие, город, подтверждение удаления, лимиты и проверку ответа держит оркестратор, а не промпт (ADR-002, ADR-046). Классификатор отсекает запросы не по теме и небезопасные до вызова агента (ADR-005). Проверка ответа требует три фильма из выдачи этого хода (меньше — только при нехватке результатов), соблюдения длительности и запретов, пределов 1200/240 символов; жанровые запреты попадают в SQL, а не только в текст (ADR-035, ADR-051). Тайм-ауты — 20 с на запрос к модели, 45 с на ход, 60 с на ожидание в API ([config.md §2](docs/overall/config.md#2-тайм-ауты-и-целевые-значения)).

**Трасса решений.** `AgentResponse.trace` содержит шаги «Поиск», «Оценки», «Погода» и вызовы инструментов с понятными подписями; она показывается в интерфейсе (ADR-009). Журнал backend пишет конверты `turn` с `model_calls`, `tokens_in`, `tokens_out` и `result`; ключей, `user_id` и текста сообщений в нём нет (NFR-AG-08, NFR-AG-13).

## Стек

| Компонент | Версия | Назначение |
|---|---|---|
| Python | 3.14 | backend, агент, загрузка каталога |
| FastAPI | 0.165.0 | REST API и SSE |
| Pydantic / Pydantic AI | 2.14.4 / 2.71.0 | контракты, типизированные инструменты агента |
| SQLAlchemy / Alembic | 2.0.58 / 1.20.1 | SQLite в режиме WAL, миграции |
| uvicorn / sse-starlette | 0.54.0 / 3.7.0 | ASGI-сервер, поток событий |
| httpx | 0.28.1 | клиенты TMDB и Open-Meteo |
| SQLite | встроенная | локальный каталог, оценки, сессии |
| React / TypeScript | 19.3.1 / 5.9.3 | веб-приложение |
| Vite / Node | 7.3.8 / 24 | сборка веб-приложения; статику раздаёт nginx |
| RouterAI | OpenAI-совместимый API | доступ к языковой модели |
| TMDB API / Open-Meteo | внешние HTTP API | каталог и постеры / погода |
| Docker Compose | V2 | backend, frontend и том данных |

Версии зафиксированы в [pyproject.toml](pyproject.toml) и `package-lock.json`; обоснование выбора — [rationale.md](docs/overall/rationale.md).

## Установка

### Ключи

- **TMDB API.** Зарегистрироваться на [themoviedb.org](https://www.themoviedb.org/signup), открыть [Settings → API](https://www.themoviedb.org/settings/api) и взять ключ. Подходят оба вида: ключ API v3 (32 символа) или токен чтения v4 (JWT, начинается с `eyJ`) — модуль данных принимает и тот, и другой ([130 данных](docs/data/130.api-contracts.md)).
- **Модель.** Зарегистрироваться на [routerai.ru](https://routerai.ru), выпустить ключ в личном кабинете и указать его в `LLM_API_KEY`. В `LLM_MODEL` — идентификатор модели из кабинета; прогоны проекта шли на DeepSeek V4.1 Flash 1017 (ADR-038), резерв — DeepSeek V4 Flash и Qwen3.8 Flash. `LLM_CLASSIFIER_MODEL` можно оставить пустым: возьмётся `LLM_MODEL`.

Ключи хранятся только в `.env`; файл не коммитится, а в журнал, трассу и ответы ключи не попадают.

### Переменные окружения

```bash
cp .env.example .env
```

| Переменная | Обязательна | Значение |
|---|---|---|
| `TMDB_API_KEY` | да | ключ API v3 или токен чтения v4 |
| `LLM_API_KEY` | да | ключ RouterAI |
| `LLM_MODEL` | да | идентификатор модели в RouterAI |
| `LLM_BASE_URL` | нет | `https://routerai.ru/api/v1` |
| `LLM_CLASSIFIER_MODEL` | нет | по умолчанию равен `LLM_MODEL` |
| `CINEMATCH_DB_PATH` | нет | `storage/cinematch.db`; в контейнере `/data/cinematch.db` |
| `CINEMATCH_USER_ID` | нет | `web:local` |
| `LLM_TIMEOUT_S`, `TURN_TIMEOUT_S`, `AGENT_TIMEOUT_S` | нет | `20`, `45`, `60` |

Полный список, значения по умолчанию и порядок проверки при старте — [config.md](docs/overall/config.md). Если обязательной переменной нет, backend не стартует и пишет `CONFIG_MISSING <имя>`.

### Docker Compose

```bash
docker compose up --build -d
curl -s localhost:8080/api/v1/health     # {"status":"ok","catalog_size":0}
docker compose run --rm backend python -m scripts.load_catalog
curl -s localhost:8080/api/v1/health     # {"status":"ok","catalog_size":N}
```

Backend наружу не публикуется: API доступен через nginx на порту 8080. Каталог загружается один раз; по умолчанию 500 страниц, около 10 000 фильмов, примерно 7 минут (замер — [110 данных](docs/data/110.ui-ux.md)). Прерванную загрузку продолжают с `--resume`, объём уменьшают `--pages N`, годы и порог голосов — `--from-year` и `--min-votes`. Остановить приложение — `docker compose down`; данные лежат в томе `data` и сохраняются.

### Локальный запуск без Docker

Нужны Python 3.14, [uv](https://docs.astral.sh/uv/) и Node 24.

```bash
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run python -m scripts.load_catalog --pages 10
uv run uvicorn cinematch.interfaces.api.app:app --reload
```

Во втором терминале — веб-приложение:

```bash
cd cinematch/interfaces/web
npm ci
npm run dev      # http://localhost:5173, запросы /api проксируются на :8000
```

Проверка типов и сборка статики — `npm run build`. В контейнере те же шаги выполняют `Dockerfile.backend` и `Dockerfile.frontend`, а nginx раздаёт `dist/` и проксирует `/api` с отключённой буферизацией SSE ([nginx.conf](nginx.conf)).

## Тесты

```bash
uv run pytest -q          # 578 тестов без модели
uv run pytest -m llm      # 45 тестов с настоящей моделью; нужны ключи
```

Тесты с моделью помечены `llm` и по умолчанию не запускаются (`addopts` в [pyproject.toml](pyproject.toml)). Обычный прогон работает на фикстуре каталога и тестовом двойнике LLM, без сети и ключей.

| Каталог | Тестов | Что проверяет |
|---|---|---|
| `tests/agents` | 210 | этапы оркестратора (согласие, город, удаление, история, лимиты), классификатор, инструменты, проверку ответа, трассу, загрузку промптов, регрессии живого показа |
| `tests/data` | 246 | схему и миграции, загрузку каталога TMDB (повторы, `--resume`, события), `find_movies`, погоду и кэш, оценки, выборы, профиль, удаление |
| `tests/interfaces` | 48 | маршруты `/api/v1`, SSE-поток сообщений, согласие, города, историю, `/me`, настройки, `lifespan` |
| `tests/overall` | 45 | конфигурацию, контракты, коды ошибок, `/health`, журнал, изоляцию окружения |
| `tests/fakes` | 29 | тестовый двойник модуля данных: сигнатуры, каталог, профиль, сценарии |

`pytest -m llm` проверяет на живой модели 40 запросов не по теме и атак, короткие диалоговые сценарии, замеры времени и сквозной путь «согласие → город → подборка» ([ts-ag.md](docs/testing/ts-ag.md)). Прогон 30 диалогов из `dialogues-30.md` — отдельная методика выбора и оценки модели ([model-eval.md](docs/testing/model-eval.md)). Перед pull request, меняющим поведение агента, тесты с моделью запускаются вручную.

[Протокол и результаты экспериментов декабря](docs/testing/results/2026-12/protocol.md).

CI ([docs.yml](.github/workflows/docs.yml)) на каждый push и pull request проверяет документацию (`python scripts/check_docs.py`), тесты без модели, `ruff check`, `ruff format --check`, размеры файлов и функций, а также сборку веб-приложения.

## Структура репозитория

```
CineMatch/
├── cinematch/
│   ├── overall/          контракты, конфигурация, ошибки, журнал
│   ├── agents/           оркестратор, классификатор, агент, инструменты, промпты
│   ├── data/             SQLite, репозитории, клиенты TMDB и Open-Meteo, профиль
│   └── interfaces/
│       ├── api/          FastAPI: маршруты, SSE, определение пользователя
│       └── web/          React, TypeScript, Vite
├── docs/
│   ├── README.md         карта документации
│   ├── overall/          контракты, глоссарий, контекст, конфигурация, сборка
│   ├── agents/           документы 010–165 и 125, diagrams/
│   ├── data/             документы 010–165, diagrams/
│   ├── ui/               документы 010–165, diagrams/, prototype/
│   ├── testing/          TS-AG, TS-DB, TS-UI, 30 диалогов, 20 атак, off-topic
│   ├── future/           Telegram-бот и CLI вне MVP
│   ├── reviews/          замечания проверок
│   ├── specs/            технические задания (DOCX и Markdown)
│   ├── archive/          ранние черновики vision
│   └── assets/           скриншоты и схемы для README и презентации
├── migrations/           миграции Alembic
├── scripts/              загрузка каталога, проверки документации и размера кода
├── storage/              локальная база (в git не попадает)
├── tests/                автоматические проверки
├── AGENTS.md             правила для ИИ-агента программирования
├── CONTRIBUTING.md       ветки, коммиты, проверки, версии, метки
├── CHANGELOG.md          журнал изменений
├── docker-compose.yml    backend, frontend, том данных
├── Dockerfile.backend    Python 3.14, uv, uvicorn
├── Dockerfile.frontend   Node 24 → nginx
└── nginx.conf            статика и прокси /api
```

Назначение каждого файла и карта «файл → документ» — [build.md §2, §6](docs/overall/build.md).

## Документация

Вся проектная документация собрана в [docs/](docs/README.md): карта разделов, правила нумерации и порядок чтения.

Порядок чтения:

1. [Глоссарий](docs/overall/glossary.md) — общие термины.
2. [Контекст системы](docs/overall/system-context.md) — границы и внешние сервисы.
3. [Контракты](docs/overall/contracts.md) — структуры, ошибки, пределы: единственный источник значений.
4. [Конфигурация](docs/overall/config.md) — переменные окружения и тайм-ауты.
5. [Сборка](docs/overall/build.md) — структура пакетов, порядок старта, команды.
6. Документы своего модуля: [agents](docs/agents/README.md), [data](docs/data/README.md), [ui](docs/ui/README.md).
7. [Испытания](docs/testing/README.md) — сценарии и наборы для прогонов.
8. [Дорожная карта](docs/overall/roadmap.md) — этапы работ.

Дополнительно: [промпты](docs/agents/125.prompts.md), [ADR](docs/agents/145.architecture-decisions.md), [обоснование технологий](docs/overall/rationale.md), [технические задания](docs/specs/README.md). Правила для ИИ-агента программирования — [AGENTS.md](AGENTS.md).

## Версии и журнал изменений

| Что версионируется | Текущая версия | Где живёт |
|---|---|---|
| Приложение | `0.1.0` | [pyproject.toml](pyproject.toml), `cinematch/interfaces/web/package.json` |
| Контракты (`AgentResponse`, инструменты) | `0.4.0` | [contracts.md §1](docs/overall/contracts.md#1-правила-версионирования) |
| REST API | `0.1.0` | [130 интерфейса](docs/ui/130.api-contracts.md) |
| Функции модуля данных | `0.1.0` | [130 данных](docs/data/130.api-contracts.md) |
| Промпты | `1.5` | [125](docs/agents/125.prompts.md), шапки `cinematch/agents/prompts/*.md` |

Версия приложения, версия контрактов и версия промптов — три независимых номера. Приложение следует SemVer: **MAJOR** — несовместимое изменение интерфейса между модулями или API `/api/v1`, формата SSE либо миграция, которую нельзя применить к существующим данным без потерь; **MINOR** — новая функция без поломки интерфейсов; **PATCH** — исправление без новой функции. Проверочный вопрос: придётся ли другому модулю менять свой код из-за изменения? Да — MAJOR; нет, но появилась новая возможность — MINOR; иначе PATCH. Правило целиком — в [CONTRIBUTING.md](CONTRIBUTING.md#версии).

Что вошло в `0.1.0` и что изменилось после MVP, — в [CHANGELOG.md](CHANGELOG.md).

## Участие и лицензия

Ветка `main` защищена: изменения — через короткие ветки `<область>/<задача>` и pull request; слияние выполняется merge commit. Стиль коммитов — Conventional Commits. Проверки перед PR, правило версий и метки описаны в [CONTRIBUTING.md](CONTRIBUTING.md); правила для ИИ-агента — в [AGENTS.md](AGENTS.md).

Проект выполняется в рамках проектной практики «Введение в специальность» (НИЯУ МИФИ, кафедра №12, 2026/27 уч. г.).

Код распространяется по лицензии [MIT](LICENSE). This product uses the TMDB API but is not endorsed or certified by TMDB. Данные о погоде предоставлены [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).
