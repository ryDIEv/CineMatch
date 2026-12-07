# CineMatch — карта документации

Здесь лежит вся проектная документация CineMatch: общие контракты, документы модулей, испытания, технические задания, замечания проверок и архив. Продукт и запуск описаны в корневом [README.md](../README.md); журнал изменений — в [CHANGELOG.md](../CHANGELOG.md); правила для ИИ-агента программирования — в [AGENTS.md](../AGENTS.md); как вести ветки и pull request — в [CONTRIBUTING.md](../CONTRIBUTING.md).

## С чего начать

1. [README.md](../README.md) — что за продукт, состав, как запустить.
2. [overall/glossary.md](overall/glossary.md) — общие термины системы.
3. [overall/system-context.md](overall/system-context.md) — система целиком и внешние сервисы.
4. [overall/contracts.md](overall/contracts.md) — структуры, коды ошибок, пределы: единственный источник значений.
5. [overall/config.md](overall/config.md) — переменные окружения, тайм-ауты.
6. [overall/build.md](overall/build.md) — структура пакетов, порядок старта, карта «файл → документ».
7. Документ своего модуля — по блокам A–I: [agents/](agents/README.md), [data/](data/README.md), [ui/](ui/README.md).
8. [overall/roadmap.md](overall/roadmap.md) — план работ и вехи.

## Что где лежит

| Раздел | Что внутри | Вход |
|---|---|---|
| [overall/](overall/README.md) | Контракты, глоссарий, контекст системы, конфигурация, сборка, обзор и обоснование, дорожная карта | [contracts](overall/contracts.md), [glossary](overall/glossary.md), [system-context](overall/system-context.md), [config](overall/config.md), [build](overall/build.md), [rationale](overall/rationale.md), [roadmap](overall/roadmap.md) |
| [agents/](agents/README.md) | Документы 010–165 модуля ИИ-агентов и `125` (промпты); диаграммы | [README модуля](agents/README.md) |
| [data/](data/README.md) | Документы 010–165 модуля данных; диаграммы | [README модуля](data/README.md) |
| [ui/](ui/README.md) | Документы 010–165 модуля интерфейса; диаграммы и интерактивный макет `ui/prototype/index.html` | [README модуля](ui/README.md) |
| [testing/](testing/README.md) | Сценарии `TS-AG`, `TS-DB`, `TS-UI`, 30 диалогов, 20 атак, 20 сообщений не по теме, методика оценки модели | [README испытаний](testing/README.md) |
| [future/](future/README.md) | Будущий функционал вне MVP: Telegram-бот, CLI | [README](future/README.md) |
| [reviews/](reviews/2026-11-23-review-2.md) | Замечания проверок и ответы на них | [проверка № 2](reviews/2026-11-23-review-2.md) |
| [specs/](specs/README.md) | Технические задания: DOCX и исходник Markdown | [ТЗ](specs/README.md) |
| [archive/](archive/vision/vision_project.md) | Ранние черновики, заменённые действующими документами | [vision проекта](archive/vision/vision_project.md) |
| [assets/](assets/README.md) | Скриншоты и схемы для README, отчёта и презентации | [README](assets/README.md) |

Полное дерево:

```
docs/
├── README.md              эта карта
├── overall/               contracts, glossary, system-context, diagrams/, config, build, rationale, roadmap
├── agents/                010…165 (плюс 125.prompts.md), diagrams/
├── data/                  010…165, diagrams/
├── ui/                    010…165, diagrams/, prototype/
├── testing/               TS-*, dialogues-30, attacks-20, off-topic-20, model-eval
├── future/                Telegram-бот и CLI
├── reviews/               замечания проверок
├── specs/                 ТЗ: DOCX и Markdown
├── archive/vision/        ранние черновики vision
└── assets/                скриншоты и схемы
```

## Состав комплекта модуля

| Блок | Документ | Что содержит |
|---|---|---|
| Общий слой | `overall/`: README, contracts, config, build | Структуры и ошибки; переменные и тайм-ауты; структура кода, команды, порядок старта |
| A | 010 Глоссарий, 020 System Context, 030 Actors | Термины, границы модуля, участники |
| B | 040 Event Storming, 050 Entities, 060 Use Cases | События, сущности и их жизненный цикл, варианты использования |
| C | 070 RBAC, 075 NFR, 080 User Stories, 090 Epics | Права, нефункциональные требования, истории с критериями приёмки, эпики |
| D | 095 Traceability Matrix | Связь требований, историй, документов и проверок |
| E | 110 UI/UX, 115 Live-прототип | Интерфейс и диалог, прототип |
| F | 120 Data Model, 125 Промпты (только агенты) | Модель данных; тексты промптов и эталонные пары |
| G | 130 API Contracts, 135 Event Catalog, 140 Event Schema | Контракты и события |
| H | 145 ADR, 146 Logic Scheme, 150 Component Diagram | Архитектурные решения, логика, компоненты |
| I | 155 Sequence, 160 Integration Plan, 165 Deployment | Взаимодействия, план стыковки, развёртывание |

Каждый модуль ведёт свой комплект документов; ответственный за модуль — его автор.

## Правила

1. **Одно значение — один документ.** Поля структур, коды и тексты ошибок, переменные окружения и тайм-ауты описаны только в `overall/`. Документы модулей (`120`, `130`, `165`, `075`) ссылаются на них и не дублируют значения.
2. **Основной функционал и будущий функционал.** Документ описывает MVP; в конце каждого документа — раздел «Будущий функционал».
3. **Сквозная нумерация** вариантов использования (UC), историй (US), эпиков (EP) и архитектурных решений (ADR) по всему проекту. Требования и тестовые сценарии — с префиксом модуля: `FR-AG-01`, `NFR-DB-01`, `TS-UI-01`. Будущий функционал — с буквой F: `UC-F1`, `EP-F1`.
4. **Диаграммы — UML.** Исходник PlantUML (`.puml`) и изображение (`.svg`) лежат в `diagrams/` модуля; в документ вставляется изображение. Диаграмма меняется вместе с текстом в одном PR.
5. **Устаревшее не удаляется.** Заменённый документ остаётся на месте с пометкой, чем заменён; ранние черновики переносятся в `archive/` с датой архивации в начале файла.
6. **Язык** — русский, английские термины в скобках; имена в коде — на английском.
7. **Изменения** — через pull request; контракты между модулями (`overall/`, `130`–`140`) — с одобрения всех трёх ответственных.
8. **Проверка** — `python scripts/check_docs.py` перед каждым pull request: структура, ссылки, полнота комплекта, диаграммы, трассировка, переменные окружения.

## Архив

`archive/vision/` — vision проекта и модулей, написанные до проектной документации. Они сохранены для истории решений, но действующим источником не являются: при расхождении правы `overall/` и документы модулей.
