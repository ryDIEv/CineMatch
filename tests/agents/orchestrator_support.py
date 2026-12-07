"""Общие помощники тестов оркестратора: сценарий модели и фабрики данных.

Вынесены из `test_orchestrator` при разбиении: сценарий `Script` один и тот
же для всех этапов сессии (agents/146).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    SystemPromptPart,
    ToolCallPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents.llm import LlmModels, MeteredModel, TurnUsage
from cinematch.agents.orchestrator import (
    Orchestrator,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    AgentOutput,
    SessionState,
)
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
