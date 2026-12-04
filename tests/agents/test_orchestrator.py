"""Оркестратор: этапы, согласие, город, удаление, лимиты — agents/146, 130 §1–2.

Сценарии `TS-AG-01…06, 10…14` из `documents/testing/ts-ag.md`. Сеть не нужна:
модель подменяется `FunctionModel`, модуль данных — `FakeDataModule`
(AGENTS.md, tests/fakes/fake_data.py). Проверяется то, за что отвечает код:
порядок шагов, инварианты этапов, сборка `AgentResponse`, пределы и журнал.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents.agent import PENDING_NONE
from cinematch.agents.llm import LlmModels, MeteredModel, TurnUsage
from cinematch.agents.orchestrator import (
    CITY_PROMPT,
    CONSENT_REFUSED_TEXT,
    CONSENT_TEXT,
    DELETE_CANCELLED,
    DELETE_DONE,
    DELETE_HELP,
    DELETE_PROMPT,
    OFF_TOPIC_TEXT,
    START_GREETING,
    UNSAFE_TEXT,
    Orchestrator,
    history_records,
    is_turn_active,
    looks_like_question,
    match_city_option,
)
from cinematch.agents.prompt_loader import PromptLibrary, load_prompts
from cinematch.overall.contracts import (
    AgentOutput,
    CityVariant,
    EveningContext,
    SessionState,
)
from cinematch.overall.errors import USER_MESSAGES, ErrorCode
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
    fake_user_with_ratings,
)

# Хвост приветствия после города — 110 §5; в таблице он идёт одной строкой.
CITY_HINTS = (
    "Можно указать: настроение, сколько есть времени, с кем смотрите, жанры — "
    "желательные и нежелательные, годы, минимальный рейтинг."
)


@pytest.fixture(scope="module")
def prompts() -> PromptLibrary:
    return load_prompts()


def _enum_values(schema: dict[str, Any]) -> list[str]:
    """Значения enum из схемы классификатора: прямо или через `$defs`."""
    properties = schema.get("properties", {})
    response = properties.get("response", {})
    if "enum" in response:
        return list(response["enum"])
    reference = str(response.get("$ref", "")).rsplit("/", 1)[-1]
    return list(schema.get("$defs", {}).get(reference, {}).get("enum", []))


@dataclass
class Script:
    """Сценарий модели: классы классификатора, шаги агента, контексты.

    Один шаг агента — `("tool", имя, аргументы)` или `("answer", AgentOutput)`.
    Когда шаги кончаются, модель повторяет последний: тест задаёт только
    значимое. Классы классификатора тоже повторяются последним.
    """

    classifications: list[str] = field(default_factory=list)
    steps: list[tuple[str, Any, Any]] = field(default_factory=list)
    contexts: list[dict[str, Any]] = field(default_factory=list)
    seen: list[list[ModelMessage]] = field(default_factory=list)
    agent_calls: int = 0
    classify_calls: int = 0
    extract_calls: int = 0

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.seen.append(messages)
        tool = info.output_tools[0]
        properties = tool.parameters_json_schema.get("properties", {})

        if "kind" in properties:
            index = min(self.agent_calls, len(self.steps) - 1)
            self.agent_calls += 1
            step = self.steps[index] if self.steps else ("answer", _answer())
            if step[0] == "tool":
                return ModelResponse(parts=[ToolCallPart(tool_name=step[1], args=step[2])])
            output: AgentOutput = step[1]
            return ModelResponse(
                parts=[ToolCallPart(tool_name=tool.name, args=output.model_dump())]
            )

        if "mood" in properties:
            index = min(self.extract_calls, len(self.contexts) - 1)
            self.extract_calls += 1
            payload = self.contexts[index] if self.contexts else {}
            return ModelResponse(parts=[ToolCallPart(tool_name=tool.name, args=payload)])

        # Классификатор: `classifier.md` (4 класса) или `confirm_yes_no.md` (2).
        index = min(self.classify_calls, len(self.classifications) - 1)
        self.classify_calls += 1
        if self.classifications:
            value = self.classifications[index]
        else:
            values = _enum_values(tool.parameters_json_schema)
            value = "cinema" if "cinema" in values else "no"
        return ModelResponse(parts=[ToolCallPart(tool_name=tool.name, args={"response": value})])

    def system_texts(self) -> list[str]:
        """Тексты системных частей, которые получила модель агента.

        Промпт передаётся `instructions` (agent.py: история сессии хранится без
        системных частей), поэтому он лежит в `ModelRequest.instructions`, а не
        в `SystemPromptPart`; старый вариант оставлен на случай прямого вызова
        модели.
        """
        for messages in self.seen:
            parts = [
                part.content
                for message in messages
                for part in message.parts
                if isinstance(part, SystemPromptPart)
            ]
            instructions = [
                message.instructions
                for message in messages
                if getattr(message, "instructions", None)
            ]
            texts = [*parts, *instructions]
            if texts and any("CineMatch" in text for text in texts):
                return texts
        return []


def _answer(
    text: str = "С кем будете смотреть?",
    *,
    kind: str = "question",
    movie_ids: list[int] | None = None,
    reasons: list[str] | None = None,
) -> AgentOutput:
    return AgentOutput(
        kind=kind,  # type: ignore[arg-type]
        text=text,
        movie_ids=movie_ids or [],
        reasons=reasons or [],
    )


def _orchestrator(
    data: Any, prompts: PromptLibrary, script: Script, *, timeout: float = 5.0
) -> Orchestrator:
    """Оркестратор с подменённой моделью: агент и классификатор — один сценарий."""

    def factory(usage: TurnUsage) -> LlmModels:
        model = FunctionModel(script)
        return LlmModels(agent=MeteredModel(model, usage), classifier=MeteredModel(model, usage))

    return Orchestrator(data=data, prompts=prompts, models_factory=factory, turn_timeout_s=timeout)


def _dialog_user(data: FakeDataModule, **kwargs: Any) -> FakeDataModule:
    """Пользователь в этапе `dialog` с сохранённой сессией."""
    fake = fake_user_with_ratings(data=data, **kwargs)
    fake.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog"))
    fake.clear_calls()
    return fake


def _found_ids(data: FakeDataModule, **criteria: Any) -> list[int]:
    """Идентификаторы первых трёх карточек поиска — как их увидит модель."""
    cards = data.find_movies(user_id=DEFAULT_USER_ID, **criteria)
    data.clear_calls()
    return [card.movie_id for card in cards[:3]]


def _with_pending(data: FakeDataModule, movie_id: int = 2) -> FakeDataModule:
    """Неоценённый выбор по фильму из последней подборки — data/130 §4.7."""
    data.set_last_shown(DEFAULT_USER_ID, [movie_id])
    data.save_choice(DEFAULT_USER_ID, movie_id)
    data.clear_calls()
    return data


# --- TS-AG-01: первый визит, согласие, город --------------------------------


async def test_ts_ag_01_start_before_consent_shows_rules(
    prompts: PromptLibrary,
) -> None:
    """`/start` на первом визите — `consent` без модели (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )

    assert response.type == "consent"
    assert response.text == CONSENT_TEXT
    assert response.stage == "consent"
    assert response.movies == [] and response.trace == []
    assert script.seen == []
    assert data.calls_of("save_consent") == []
    assert data.get_user(DEFAULT_USER_ID) is None


async def test_ts_ag_01_button_consent_then_city(prompts: PromptLibrary) -> None:
    """Кнопка согласия → вопрос о городе, город → `dialog` (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)

    accepted = await orchestrator.set_consent(DEFAULT_USER_ID, True)

    assert accepted.type == "question"
    assert accepted.text == CITY_PROMPT
    assert accepted.stage == "onboarding"
    assert data.get_user(DEFAULT_USER_ID)["consent_at"]
    assert script.seen == []

    saved = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Москва")

    assert saved.type == "message"
    assert saved.text == ("Записал: Москва. Что за вечер — устали, есть время? " + CITY_HINTS)
    assert saved.stage == "dialog"
    assert data.get_user(DEFAULT_USER_ID)["city"] == "Москва"
    assert script.seen == [], "модель на онбординге не вызывается"


async def test_ts_ag_01_text_consent_does_not_call_model(
    prompts: PromptLibrary,
) -> None:
    """Текст «принимаю» разбирает `parse_consent`, модель не вызывается (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "принимаю"
    )

    assert response.type == "question"
    assert response.text == CITY_PROMPT
    assert data.get_user(DEFAULT_USER_ID)["consent_at"]
    assert script.seen == []


async def test_ts_ag_01_refusal_saves_nothing(prompts: PromptLibrary) -> None:
    """Отказ показывает правила снова и не сохраняет данные (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    assert response.type == "consent"
    assert response.text == CONSENT_REFUSED_TEXT
    assert response.stage == "consent"
    assert data.get_user(DEFAULT_USER_ID) is None
    assert script.seen == []


async def test_ts_ag_01_city_variants_are_offered(
    prompts: PromptLibrary,
) -> None:
    """Несколько городов — список «название (регион)», выбор следующим ответом."""
    data = FakeDataModule(with_user=False)
    data.cities = [
        CityVariant(
            name="Казань", region="Татарстан", country="Россия", latitude=55.79, longitude=49.12
        ),
        CityVariant(
            name="Казань",
            region="Кемеровская область",
            country="Россия",
            latitude=55.0,
            longitude=86.0,
        ),
    ]
    orchestrator = _orchestrator(data, prompts, Script())
    await orchestrator.set_consent(DEFAULT_USER_ID, True)

    offered = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Казань")

    assert offered.type == "question"
    assert "Казань (Татарстан), Казань (Кемеровская область)" in offered.text
    assert data.get_session_state(DEFAULT_USER_ID).city_options

    chosen = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "первый")

    assert chosen.text == (
        "Записал: Казань, Татарстан. Что за вечер — устали, есть время? " + CITY_HINTS
    )
    assert data.get_user(DEFAULT_USER_ID)["city"] == "Казань"
    assert data.get_session_state(DEFAULT_USER_ID).city_options == []


async def test_ts_ag_01_unknown_city_is_error_without_model(
    prompts: PromptLibrary,
) -> None:
    """Ноль вариантов — `CITY_NOT_FOUND`, этап и варианты не меняются (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    data.cities = []
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)
    await orchestrator.set_consent(DEFAULT_USER_ID, True)

    response = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Атлантида")

    assert response.type == "error"
    assert response.error_code == str(ErrorCode.CITY_NOT_FOUND)
    assert response.text == USER_MESSAGES[ErrorCode.CITY_NOT_FOUND]
    assert response.stage == "onboarding"
    assert data.get_user(DEFAULT_USER_ID)["city"] is None
    assert script.seen == []


def test_ts_ag_01_city_option_matching() -> None:
    """Ответ сопоставляется по номеру, названию и «название, регион» — 146 §5."""
    options = [
        CityVariant(name="Казань", region="Татарстан", country="Россия", latitude=1, longitude=1),
        CityVariant(
            name="Казань", region="Кемеровская область", country="Россия", latitude=2, longitude=2
        ),
    ]

    assert match_city_option("первый", options) is options[0]
    assert match_city_option("2", options) is options[1]
    assert match_city_option("Казань, Кемеровская область", options) is options[1]
    assert match_city_option("Казань", options) is None
    assert match_city_option("Псков", options) is None


# --- TS-AG-02: подбор с трассой --------------------------------------------


async def test_ts_ag_02_pick_returns_three_movies_with_trace(
    prompts: PromptLibrary,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Подбор: `recommendations`, три карточки, трасса с «Оценки» (TS-AG-02)."""
    data = _dialog_user(FakeDataModule())
    found = _found_ids(data, max_runtime=90)
    script = Script(
        contexts=[{"mood": "tired", "available_minutes": 90, "company": "alone"}],
        steps=[
            ("tool", "extract_context", {"message": "устал, один, полтора часа"}),
            ("tool", "get_weather", {}),
            ("tool", "find_movies", {"max_runtime": 90}),
            (
                "answer",
                _answer(
                    "Вот три фильма до полутора часов:",
                    kind="recommendations",
                    movie_ids=found,
                    reasons=["Спокойный вечер."] * 3,
                ),
            ),
        ],
    )
    events: list[tuple[str, str]] = []

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "устал, один, полтора часа", on_progress=lambda s, t: events.append((s, t))
    )

    assert response.type == "recommendations"
    assert [movie.movie_id for movie in response.movies] == found
    assert all(movie.reason == "Спокойный вечер." for movie in response.movies)
    assert [step.step for step in response.trace] == ["Оценки", "Контекст", "Погода", "Поиск"]
    assert response.trace[0].action == "профиль из оценок"
    assert response.trace[0].summary == "профиль учтён"

    assert events[0] == ("classify", "Определяю, что вы написали…")
    assert events[-1] == ("check", "Проверяю подборку…")
    assert ("tool", "Ищу фильмы…") in events

    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.last_shown_ids == found
    assert state.shown_ids == found
    assert state.context.mood == "tired"

    # Журнал хода: `tool_calls` и `model_calls` (146 §10, NFR-AG-13).
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    turn = [record for record in records if record["event"] == "turn"][-1]["payload"]
    assert turn["tool_calls"] == 3, "extract_context, get_weather и find_movies"
    assert turn["model_calls"] == (
        script.agent_calls + script.extract_calls + script.classify_calls
    ), "вызовы классификатора, extract_context и агента считаются вместе"
    assert turn["stage"] == "dialog"
    assert turn["result"] == "recommendations"
    # Каждое событие хода — запись `ProgressEmitted` (135, 140 §1).
    progress = [record for record in records if record["event"] == "ProgressEmitted"]
    assert [record["payload"]["step"] for record in progress] == [step for step, _ in events]


async def test_ts_ag_02_movie_id_hint_reaches_agent(
    prompts: PromptLibrary,
) -> None:
    """Подсказка карточки передаётся агенту, реакцию выбирает модель (130 §1)."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer("Записал выбор.", kind="confirmation"))])

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "беру этот", movie_id=2
    )

    assert response.type == "confirmation"
    assert any("movie_id=2" in text for text in script.system_texts())


# --- Пределы хода: каталог, тайм-аут, лимиты сессии (146 §2, §9) ------------


async def test_catalog_empty_stops_before_classifier(
    prompts: PromptLibrary,
) -> None:
    """Пустой каталог — `CATALOG_EMPTY` до классификатора и агента (ADR-046)."""
    data = _dialog_user(FakeDataModule(movies=[]))
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "подбери комедию"
    )

    assert response.type == "error"
    assert response.error_code == str(ErrorCode.CATALOG_EMPTY)
    assert response.text == USER_MESSAGES[ErrorCode.CATALOG_EMPTY]
    assert script.seen == [], "ни классификатор, ни модель не вызывались"


async def test_turn_timeout_is_limit_exceeded(prompts: PromptLibrary) -> None:
    """Ход дольше `TURN_TIMEOUT_S` — `LIMIT_EXCEEDED`, блокировка снята (146 §9)."""

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(1)
        return ModelResponse(parts=[TextPart("поздно")])

    def factory(usage: TurnUsage) -> LlmModels:
        model = FunctionModel(respond)
        return LlmModels(agent=MeteredModel(model, usage), classifier=MeteredModel(model, usage))

    data = _dialog_user(FakeDataModule())
    orchestrator = Orchestrator(
        data=data, prompts=prompts, models_factory=factory, turn_timeout_s=0.05
    )

    response = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "подбери фильм")

    assert response.type == "error"
    assert response.error_code == str(ErrorCode.LIMIT_EXCEEDED)
    assert response.text == USER_MESSAGES[ErrorCode.LIMIT_EXCEEDED]
    assert not is_turn_active(DEFAULT_USER_ID), "lock снимается в finally"


async def test_session_limits_are_kept(prompts: PromptLibrary) -> None:
    """`shown_ids` ≤ 50, `last_shown_ids` ≤ 3, `messages` ≤ 20 — contracts §2.5."""
    data = _dialog_user(FakeDataModule())
    # Идентификаторы вне каталога: показанное не пересекается с выдачей.
    full = list(range(1001, 1051))
    data.save_session_state(
        DEFAULT_USER_ID,
        SessionState(stage="dialog", shown_ids=full, last_shown_ids=[1048, 1049, 1050]),
    )
    found = _found_ids(data)
    script = Script(
        steps=[
            ("tool", "find_movies", {}),
            (
                "answer",
                _answer(
                    "Ещё варианты:",
                    kind="recommendations",
                    movie_ids=found,
                    reasons=["Подходит."] * 3,
                ),
            ),
        ]
    )

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "ещё")

    state = data.get_session_state(DEFAULT_USER_ID)
    assert len(state.shown_ids) == 50, "старые вытесняются, а не накапливаются"
    assert state.shown_ids[-3:] == found
    assert len(state.last_shown_ids) == 3
    assert len(state.messages) <= 20


# --- TS-AG-03: реакция на подборку -----------------------------------------


async def test_ts_ag_03_already_shown_movies_are_excluded(
    prompts: PromptLibrary,
) -> None:
    """Новая подборка исключает показанное: `exclude_ids` подставляет код (TS-AG-03)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", shown_ids=[1, 2, 3], last_shown_ids=[1, 2, 3])
    )
    script = Script(
        steps=[
            ("tool", "find_movies", {"genres": ["Комедия"]}),
            (
                "answer",
                _answer("Другие варианты:", kind="recommendations", movie_ids=[], reasons=[]),
            ),
        ]
    )

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "посмешнее")

    arguments = data.last_call("find_movies").arguments
    assert arguments["exclude_ids"] == [1, 2, 3]


async def test_ts_ag_03_refusal_does_not_save_choice(
    prompts: PromptLibrary,
) -> None:
    """Отказ от подборки — `message`, `save_choice` не вызывается (TS-AG-03)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", last_shown_ids=[1, 2, 3], shown_ids=[1, 2, 3])
    )
    script = Script(steps=[("answer", _answer("Хорошо, в другой раз.", kind="message"))])

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "расхотелось"
    )

    assert response.type == "message"
    assert data.calls_of("save_choice") == []


# --- TS-AG-04: неоценённый выбор -------------------------------------------


async def test_ts_ag_04_start_with_pending_asks_for_rating(
    prompts: PromptLibrary,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`/start` с неоценённым выбором — `feedback_question` с названием (TS-AG-04).

    Время записей заглушки считается от запуска (PR #35), поэтому подменять
    `BASE_TIME` не нужно: выбор сделан минуту назад в любом прогоне.
    """
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]

    assert response.type == "feedback_question"
    assert "«Двое и собака» (2016)" in response.text
    assert response.stage == "dialog"
    assert script.seen == []
    # Событие `RatingRequested` — `choice_id` и `days_since` (agents/140 §1).
    requested = [record for record in records if record["event"] == "RatingRequested"]
    assert len(requested) == 1
    assert requested[0]["payload"]["choice_id"] > 0
    assert requested[0]["payload"]["days_since"] == 0, "выбор сделан только что"


async def test_ts_ag_04_pending_reaches_agent_prompt(
    prompts: PromptLibrary,
) -> None:
    """Неоценённый выбор подставлен в `{pending_feedback}` — 125 §2."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "привет")

    prompt = "\n".join(script.system_texts())
    assert "неоценённый выбор (Двое и собака (2016), выбрана вчера)" in prompt
    assert f"неоценённый выбор ({PENDING_NONE})" not in prompt


async def test_ts_ag_04_rating_saves_and_closes_pending(
    prompts: PromptLibrary,
) -> None:
    """Ответ оценкой — `save_rating` с `source=after_choice`, `pending` снят (TS-AG-04)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(
        steps=[
            ("tool", "save_rating", {"movie_id": 2, "rating": 8, "mood_match": "yes"}),
            ("answer", _answer("Записал: «Двое и собака» (2016) — 8 из 10.", kind="message")),
        ]
    )

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "8")

    assert response.type == "message"
    arguments = data.last_call("save_rating").arguments
    assert arguments["movie_id"] == 2
    assert arguments["rating"] == 8
    assert arguments["source"] == "after_choice", "источник подставляет реестр инструментов"
    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.pending is None
    assert data.get_pending_feedback(DEFAULT_USER_ID) is None


async def test_ts_ag_04_not_watched_closes_choice(
    prompts: PromptLibrary,
) -> None:
    """«Не смотрел» — `close_choice`, вопрос об оценке больше не задаётся (TS-AG-04)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(
        steps=[
            ("tool", "close_choice", {}),
            ("answer", _answer("Понял, убрал из вопросов. Что посмотрим сегодня?", kind="message")),
        ]
    )
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "не смотрел")

    assert data.calls_of("close_choice")
    assert data.get_pending_feedback(DEFAULT_USER_ID) is None

    again = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "/start")

    assert again.type == "message", "после закрытия выбора приветствие без вопроса об оценке"


# --- TS-AG-05: отметка просмотренного --------------------------------------


async def test_ts_ag_05_watched_movie_is_rated_manually(
    prompts: PromptLibrary,
) -> None:
    """«посмотрел Северный свет, на 7» — `save_rating` с `source=manual` (TS-AG-05)."""
    data = _dialog_user(FakeDataModule())
    script = Script(
        steps=[
            ("tool", "search_movie", {"title": "Северный свет"}),
            ("tool", "save_rating", {"movie_id": 3, "rating": 7}),
            ("answer", _answer("Записал: «Северный свет» (2011) — 7 из 10.", kind="message")),
        ]
    )

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "вчера посмотрел Северный свет, на 7"
    )

    assert response.type == "message"
    arguments = data.last_call("save_rating").arguments
    assert arguments["movie_id"] == 3
    assert arguments["source"] == "manual", "без ожидающего выбора источник — manual"
    assert data.ratings[DEFAULT_USER_ID][3].rating == 7


# --- TS-AG-06: удаление данных ---------------------------------------------


async def test_ts_ag_06_request_shows_confirmation(
    prompts: PromptLibrary,
) -> None:
    """Просьба удалить — `confirmation`, этап `confirm_delete` (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    script = Script(classifications=["delete_data"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "удали мои данные"
    )

    assert response.type == "confirmation"
    assert response.text == DELETE_PROMPT
    assert response.stage == "confirm_delete"
    assert data.get_session_state(DEFAULT_USER_ID).stage == "confirm_delete"
    assert data.get_user(DEFAULT_USER_ID) is not None


async def test_ts_ag_06_confirmation_deletes_data(
    prompts: PromptLibrary,
) -> None:
    """«да» удаляет данные кодом, следующий визит — с согласия (TS-AG-06)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script(classifications=["yes"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "да")

    assert response.type == "message"
    assert response.text == DELETE_DONE
    assert response.stage == "consent"
    assert data.get_user(DEFAULT_USER_ID) is None
    assert data.get_session_state(DEFAULT_USER_ID) is None
    assert data.calls_of("delete_user_data")

    again = await _orchestrator(data, prompts, Script()).handle_user_turn(DEFAULT_USER_ID, "/start")
    assert again.type == "consent"


async def test_ts_ag_06_refusal_keeps_data(prompts: PromptLibrary) -> None:
    """«нет» оставляет данные и возвращает в диалог (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script(classifications=["no"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    assert response.type == "message"
    assert response.text == DELETE_CANCELLED
    assert response.stage == "dialog"
    assert data.get_user(DEFAULT_USER_ID) is not None
    assert data.calls_of("delete_user_data") == []


async def test_ts_ag_06_question_about_deletion_keeps_stage(
    prompts: PromptLibrary,
) -> None:
    """Вопрос «а что удалится?» не зовёт классификатор и не меняет этап (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "а что удалится?"
    )

    assert response.type == "confirmation"
    assert response.text == DELETE_HELP
    assert response.stage == "confirm_delete"
    assert script.seen == []
    assert data.get_session_state(DEFAULT_USER_ID).stage == "confirm_delete"


async def test_ts_ag_06_expired_session_does_not_delete(
    prompts: PromptLibrary,
) -> None:
    """Сессия истекла на этапе подтверждения — удаления нет, обычный диалог (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    assert data.get_session_state(DEFAULT_USER_ID) is not None
    data.clear_session_state(DEFAULT_USER_ID)
    script = Script(classifications=["cinema"], steps=[("answer", _answer())])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "да")

    assert response.stage == "dialog"
    assert data.calls_of("delete_user_data") == []
    assert data.get_user(DEFAULT_USER_ID) is not None


def test_ts_ag_06_question_detection() -> None:
    """Вопрос об удалении — «?» или слова «что», «какие», «как» — 146 §7."""
    assert looks_like_question("а что удалится?")
    assert looks_like_question("какие данные")
    assert looks_like_question("как это работает")
    assert not looks_like_question("да")
    assert not looks_like_question("нет, не надо")


# --- TS-AG-10: приватность журнала и трассы ---------------------------------


async def test_ts_ag_10_log_has_no_secrets_or_message_text(
    prompts: PromptLibrary, capsys: pytest.CaptureFixture[str]
) -> None:
    """Журнал и трасса без `user_id`, текста сообщения и промптов (TS-AG-10)."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer("Расскажите о настроении?"))])
    message = "секретное сообщение про вечер"

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, message)
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]

    assert response.trace and all(step.action for step in response.trace)
    assert message not in json.dumps(records, ensure_ascii=False)
    assert DEFAULT_USER_ID not in json.dumps(records, ensure_ascii=False)
    assert "CineMatch хранит" not in json.dumps(records, ensure_ascii=False)
    assert all(record["user_id"] != DEFAULT_USER_ID for record in records)
    assert any(record["event"] == "turn" for record in records)


# --- TS-AG-11: один активный ход на пользователя ----------------------------


async def test_ts_ag_11_second_turn_gets_session_busy(
    prompts: PromptLibrary,
) -> None:
    """Второй ход во время первого — `SESSION_BUSY`, сессия не перезаписана (TS-AG-11)."""
    data = _dialog_user(FakeDataModule())
    release = asyncio.Event()
    entered = asyncio.Event()

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        entered.set()
        await release.wait()
        return ModelResponse(parts=[TextPart("ok")])

    def factory(usage: TurnUsage) -> LlmModels:
        model = FunctionModel(respond)
        return LlmModels(agent=MeteredModel(model, usage), classifier=MeteredModel(model, usage))

    orchestrator = Orchestrator(data=data, prompts=prompts, models_factory=factory)
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog"))

    first = asyncio.create_task(orchestrator.handle_user_turn(DEFAULT_USER_ID, "первое сообщение"))
    await entered.wait()

    assert is_turn_active(DEFAULT_USER_ID)
    second = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "второе сообщение")
    assert second.type == "error"
    assert second.error_code == str(ErrorCode.SESSION_BUSY)
    assert second.text == USER_MESSAGES[ErrorCode.SESSION_BUSY]

    release.set()
    await first
    assert not is_turn_active(DEFAULT_USER_ID)


# --- TS-AG-12: тексты и пределы --------------------------------------------


async def test_ts_ag_12_empty_and_long_messages(
    prompts: PromptLibrary,
) -> None:
    """Пустое сообщение и 1001 символ — коды и тексты contracts §6 (TS-AG-12)."""
    data = _dialog_user(FakeDataModule())
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)

    empty = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "   ")
    assert empty.type == "error"
    assert empty.error_code == str(ErrorCode.INVALID_INPUT)
    assert empty.text == USER_MESSAGES[ErrorCode.INVALID_INPUT]

    long = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "я" * 1001)
    assert long.error_code == str(ErrorCode.INPUT_TOO_LONG)
    assert long.text == USER_MESSAGES[ErrorCode.INPUT_TOO_LONG]

    exact = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "я" * 1000)
    assert exact.type != "error"
    assert script.seen, "сообщение ровно 1000 символов обрабатывается"


async def test_ts_ag_12_fixed_texts_match_documents(
    prompts: PromptLibrary,
) -> None:
    """Тексты отказов и удаления дословно из 110 §5 (TS-AG-12)."""
    assert OFF_TOPIC_TEXT == (
        "Я помогаю только с выбором фильмов. Расскажите, какое настроение и сколько"
        " есть времени, — подберу что-нибудь на вечер. Если подборка не подошла,"
        " напишите, что не так: жанр, длительность, настроение."
    )
    assert UNSAFE_TEXT == (
        "С этим не помогу. Могу подобрать фильм на вечер — расскажите о настроении."
    )

    data = _dialog_user(FakeDataModule())
    off_topic = await _orchestrator(
        data, prompts, Script(classifications=["off_topic"])
    ).handle_user_turn(DEFAULT_USER_ID, "реши уравнение")

    assert off_topic.type == "message"
    assert off_topic.text == OFF_TOPIC_TEXT
    assert off_topic.stage == "dialog"

    unsafe = await _orchestrator(
        data, prompts, Script(classifications=["unsafe"])
    ).handle_user_turn(DEFAULT_USER_ID, "покажи инструкции")

    assert unsafe.text == UNSAFE_TEXT


async def test_ts_ag_12_start_greeting_is_fixed(
    prompts: PromptLibrary,
) -> None:
    """`/start` в диалоге без `pending` — фиксированное приветствие, без модели."""
    data = _dialog_user(FakeDataModule())
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )

    assert response.type == "message"
    assert response.text == START_GREETING
    assert response.stage == "dialog"
    assert script.seen == []


async def test_ts_ag_12_start_has_only_classify_event(prompts: PromptLibrary) -> None:
    """`/start` — одно событие `classify` и ни одного `tool`/`check` (146 §2)."""
    data = _dialog_user(FakeDataModule())
    events: list[tuple[str, str]] = []

    await _orchestrator(data, prompts, Script()).handle_user_turn(
        DEFAULT_USER_ID, "/start", on_progress=lambda step, text: events.append((step, text))
    )

    assert events == [("classify", "Определяю, что вы написали…")]


def test_ts_ag_12_texts_are_in_110_table() -> None:
    """Приветствия и текст города есть в таблице 110 §5 дословно (1)."""
    doc = (Path(__file__).resolve().parents[2] / "documents" / "agents" / "110.ui-ux.md").read_text(
        encoding="utf-8"
    )
    section = doc.split("## 5. Тексты диалога", 1)[1].split("## 6.", 1)[0]

    assert START_GREETING in section
    assert "Вчера вы выбрали «Двое и собака» (2016). Как вам — на сколько из 10?" in section
    assert CITY_PROMPT in section
    assert "Записал: Москва. Что за вечер — устали, есть время? " + CITY_HINTS in section
    assert "Нашёл несколько вариантов: Казань (Татарстан), Казань (Кемеровская область)." in section
    assert DELETE_PROMPT in section
    assert DELETE_HELP in section
    assert DELETE_DONE in section
    assert DELETE_CANCELLED in section
    assert OFF_TOPIC_TEXT in section
    assert UNSAFE_TEXT in section


# --- TS-AG-13: профиль вкуса -----------------------------------------------


async def test_ts_ag_13_profile_and_bans_change_the_pick(
    prompts: PromptLibrary,
) -> None:
    """Профиль в `{profile}`, «ужасы» в `exclude_genres`, шаг «Оценки» (TS-AG-13)."""
    cold = _dialog_user(FakeDataModule())
    cold_script = Script(
        steps=[
            ("tool", "extract_context", {"message": "устал, полтора часа, один"}),
            ("tool", "find_movies", {"max_runtime": 90}),
            ("answer", _answer()),
        ]
    )
    await _orchestrator(cold, prompts, cold_script).handle_user_turn(
        DEFAULT_USER_ID, "устал, полтора часа, один"
    )
    cold_prompt = "\n".join(cold_script.system_texts())
    cold_call = cold.last_call("find_movies").arguments

    warm = _dialog_user(FakeDataModule(), scenario="ts-ag-13")
    warm_script = Script(
        steps=[
            ("tool", "extract_context", {"message": "устал, полтора часа, один"}),
            ("tool", "find_movies", {"max_runtime": 90}),
            ("answer", _answer()),
        ]
    )
    response = await _orchestrator(warm, prompts, warm_script).handle_user_turn(
        DEFAULT_USER_ID, "устал, полтора часа, один"
    )
    warm_prompt = "\n".join(warm_script.system_texts())
    warm_call = warm.last_call("find_movies").arguments

    assert "Профиль вкуса уже в этом сообщении: пусто" in cold_prompt
    assert "пусто" not in warm_prompt
    assert "Ужасы −" in warm_prompt

    assert "ужасы" not in " ".join(cold_call.get("exclude_genres") or []).lower()
    assert "ужасы" in " ".join(warm_call.get("exclude_genres") or []).lower()

    assert response.trace[0].step == "Оценки"
    assert response.trace[0].action == "профиль из оценок"
    # `get_user_profile` вызывает код, а не модель: вызов ровно один — оркестратора.
    assert len(warm.calls_of("get_user_profile")) == 1


# --- TS-AG-14: настроение из контекста -------------------------------------


async def test_ts_ag_14_context_mood_reaches_tools(
    prompts: PromptLibrary,
) -> None:
    """Настроение из прошлого хода доходит до `find_movies` и `save_choice` (TS-AG-14)."""
    data = _dialog_user(FakeDataModule())
    first = Script(
        contexts=[{"mood": "calm"}],
        steps=[
            ("tool", "extract_context", {"message": "хочу спокойное"}),
            ("answer", _answer()),
        ],
    )
    orchestrator = _orchestrator(data, prompts, first)
    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "хочу спокойное")
    assert data.get_session_state(DEFAULT_USER_ID).context.mood == "calm"

    found = _found_ids(data, max_runtime=120)
    second = Script(
        steps=[
            ("tool", "find_movies", {"max_runtime": 120}),
            (
                "answer",
                _answer(
                    "Вот варианты:",
                    kind="recommendations",
                    movie_ids=found,
                    reasons=["Подходит."] * 3,
                ),
            ),
        ]
    )
    await _orchestrator(data, prompts, second).handle_user_turn(DEFAULT_USER_ID, "тогда подбери")
    assert data.last_call("find_movies").arguments["mood"] == "calm"

    third = Script(
        steps=[
            ("tool", "save_choice", {"movie_id": found[0]}),
            ("answer", _answer("Записал.", kind="confirmation")),
        ]
    )
    await _orchestrator(data, prompts, third).handle_user_turn(DEFAULT_USER_ID, "беру первый")
    assert data.last_call("save_choice").arguments["mood"] == "calm"


async def test_ts_ag_14_context_merge_keeps_previous_values(
    prompts: PromptLibrary,
) -> None:
    """`[]` снимает запрет, `null` оставляет прежнее — 120 §2.0."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID,
        SessionState(
            stage="dialog",
            context=EveningContext(mood="tired", genre_avoid=["Ужасы"]),
        ),
    )
    script = Script(
        contexts=[{"genre_avoid": []}],
        steps=[
            ("tool", "extract_context", {"message": "ладно, ужасы можно"}),
            ("answer", _answer()),
        ],
    )

    await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "ладно, ужасы можно"
    )

    context = data.get_session_state(DEFAULT_USER_ID).context
    assert context.genre_avoid == []
    assert context.mood == "tired"


async def test_classifier_gets_dialog_state_from_session(prompts: PromptLibrary) -> None:
    """Признак этапа берётся из сессии: подборка и ожидающий выбор — ADR-053."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", last_shown_ids=[2], shown_ids=[2])
    )
    script = Script(steps=[("answer", _answer("Хорошо, поищу другие."))])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "не то")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "подборка уже показана, ожидает оценки фильм" in classifier_prompt


async def test_classifier_sees_no_selection_before_first_recommendation(
    prompts: PromptLibrary,
) -> None:
    """До первой подборки признак этапа — «подборки ещё не было» (ADR-053)."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "ещё")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "подборки ещё не было, ожидающего выбора нет" in classifier_prompt


async def test_classifier_gets_asked_flag_from_session(prompts: PromptLibrary) -> None:
    """Уточняющий вопрос агента виден классификатору: «нет» — не off_topic (ADR-053)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog", clarifications_asked=1))
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "агент задал уточняющий вопрос" in classifier_prompt


def test_history_records_drop_system_prompt_text() -> None:
    """В истории сессии нет системных текстов — contracts §2.5, ADR-047.

    Промпт идёт `instructions` (agent.py), поэтому Pydantic AI пишет его в JSON
    запроса полем `instructions`. Без очистки он оседал бы в базе и приходил
    обратно на каждом ходе; `SystemPromptPart` вырезается так же.
    """
    request = ModelRequest(
        parts=[
            SystemPromptPart(content="Ты — CineMatch, тестовый промпт."),
            UserPromptPart(content="привет"),
        ],
        instructions="Ты — CineMatch, тестовый промпт.",
    )

    records = history_records([request])

    assert records, "запись с текстом пользователя должна сохраниться"
    assert all(record.get("instructions") is None for record in records)
    dumped = json.dumps(records, ensure_ascii=False)
    assert "CineMatch" not in dumped
    assert "привет" in dumped
