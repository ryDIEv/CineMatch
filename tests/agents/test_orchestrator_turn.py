"""Ход диалога: подборка, каталог, тайм-аут и лимиты — agents/146 §1–2, TS-AG-02, 03, 10, 11."""

from __future__ import annotations

import asyncio
import json

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents.llm import LlmModels, MeteredModel, TurnUsage
from cinematch.agents.orchestrator import (
    Orchestrator,
    is_turn_active,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    SessionState,
)
from cinematch.overall.errors import USER_MESSAGES, ErrorCode
from tests.agents.orchestrator_support import (
    Script,
    _answer,
    _dialog_user,
    _found_ids,
    _orchestrator,
)
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


def _recommendation_script(found: list[int]) -> Script:
    """Сценарий полного подбора для TS-AG-02."""
    return Script(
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


async def test_ts_ag_02_pick_returns_three_movies_with_trace(
    prompts: PromptLibrary,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Подбор: `recommendations`, три карточки, трасса с «Оценки» (TS-AG-02)."""
    data = _dialog_user(FakeDataModule())
    found = _found_ids(data, max_runtime=90)
    script = _recommendation_script(found)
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
