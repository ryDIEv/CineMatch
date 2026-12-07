"""Инструменты и прогресс в ходе агента — agents/130 §4, 110 §4."""

from __future__ import annotations

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
)
from pydantic_ai.models.function import AgentInfo

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    SessionState,
)
from cinematch.overall.errors import ErrorCode
from tests.agents.agent_support import (
    Script,
    _agent,
    _answer,
    _is_extractor,
)
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


async def test_progress_events_follow_documented_steps(prompts: PromptLibrary) -> None:
    """События хода: `tool` перед инструментом, `check` после ответа (110 §4)."""
    data = fake_user_with_ratings()
    events: list[tuple[str, str]] = []
    script = Script(
        steps=[
            ("tool", "get_weather", {}),
            ("answer", _answer("Какая погода вам нравится?", kind="question"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="привет",
        state=SessionState(stage="dialog"),
        on_progress=lambda step, text: events.append((step, text)),
    )

    assert events[0] == ("tool", "Проверяю погоду…")
    assert events[-1] == ("check", "Проверяю подборку…")


async def test_progress_handler_error_does_not_break_turn(prompts: PromptLibrary) -> None:
    """Ошибка обработчика прогресса не прерывает ход (contracts §3, п. 2)."""
    data = fake_user_with_ratings()
    script = Script(steps=[("answer", _answer("Что смотрим?", kind="question"), None)])
    agent = _agent(script, data, prompts)

    def broken(step: str, text: str) -> None:
        raise RuntimeError("SSE закрыт")

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="привет",
        state=SessionState(stage="dialog"),
        on_progress=broken,
    )

    assert turn.output.kind == "question"


async def test_tool_error_reaches_model_as_result(prompts: PromptLibrary) -> None:
    """Ошибка инструмента — результат `{"error": ...}`, ход продолжается (§6)."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            ("tool", "save_choice", {"movie_id": 9}),
            ("answer", _answer("Уточните, какой фильм вы выбрали?", kind="question"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="беру девятый",
        state=SessionState(stage="dialog", last_shown_ids=[1, 2, 3]),
    )

    results = script.tool_results()
    assert results[0]["error"]["code"] == ErrorCode.NOT_FOUND
    assert turn.output.kind == "question"


async def test_extract_context_failure_becomes_tool_error(prompts: PromptLibrary) -> None:
    """Невалидный `extract_context` дважды — `INVALID_PARAM` модели, ход идёт дальше."""
    data = fake_user_with_ratings()

    class BrokenExtractor(Script):
        def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            if _is_extractor(info):
                self.seen.append(messages)
                return ModelResponse(parts=[TextPart(content="не контекст")])
            return super().__call__(messages, info)

    script = BrokenExtractor(
        steps=[
            ("tool", "extract_context", {"message": "какой-то текст"}),
            ("answer", _answer("Что смотрим?", kind="question"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="какой-то текст",
        state=SessionState(stage="dialog"),
    )

    assert script.extract_calls == 0
    results = script.tool_results()
    assert results[0]["error"]["code"] == ErrorCode.INVALID_PARAM
    assert turn.output.kind == "question"
