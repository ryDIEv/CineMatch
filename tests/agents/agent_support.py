"""Общие помощники тестов агента: сценарий модели и фабрика агента.

Вынесены из `test_agent.py` при разбиении: сценарий `Script` и `_agent` одни
и те же для всех проверок (ADR-026, tests/fakes/fake_data.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents.agent import (
    CineMatchAgent,
)
from cinematch.agents.llm import LlmModels, MeteredModel, TurnUsage
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    AgentOutput,
)


def _prompt_texts(messages: list[ModelMessage]) -> list[str]:
    """Системные тексты вызова: `instructions` и `SystemPromptPart`.

    Промпт идёт `instructions` (agent.py: история сессии хранится без системных
    частей, contracts §2.5), поэтому он лежит в `ModelRequest.instructions`;
    `SystemPromptPart` остаётся для прямых вызовов модели.
    """
    parts = [
        part.content
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart)
    ]
    instructions = [
        message.instructions for message in messages if getattr(message, "instructions", None)
    ]
    return [*parts, *instructions]


def _is_extractor(info: AgentInfo) -> bool:
    """Вызов `extract_context` узнаётся по схеме `EveningContext`."""
    properties = info.output_tools[0].parameters_json_schema.get("properties", {})
    return "mood" in properties


@dataclass
class Script:
    """Сценарий вызовов модели: шаги агента и ответы `extract_context`.

    Один шаг — `("tool", имя, аргументы)` или `("answer", AgentOutput)`.
    Когда шаги кончаются, модель отвечает последним ответом: так тест задаёт
    только то, что важно, и не зависит от числа внутренних вызовов.
    """

    steps: list[tuple[str, Any, Any]] = field(default_factory=list)
    contexts: list[dict[str, Any]] = field(default_factory=list)
    seen: list[list[ModelMessage]] = field(default_factory=list)
    calls: int = 0
    extract_calls: int = 0

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.seen.append(messages)
        output_tool = info.output_tools[0].name

        if _is_extractor(info):
            index = min(self.extract_calls, len(self.contexts) - 1)
            self.extract_calls += 1
            payload = self.contexts[index] if self.contexts else {}
            return ModelResponse(parts=[ToolCallPart(tool_name=output_tool, args=payload)])

        index = min(self.calls, len(self.steps) - 1)
        self.calls += 1
        step = self.steps[index] if self.steps else ("answer", None, None)

        if step[0] == "tool":
            return ModelResponse(parts=[ToolCallPart(tool_name=step[1], args=step[2])])
        if step[0] == "invalid":
            return ModelResponse(parts=[TextPart(content=str(step[1]))])

        output: AgentOutput = step[1]
        return ModelResponse(parts=[ToolCallPart(tool_name=output_tool, args=output.model_dump())])

    def tool_results(self) -> list[Any]:
        """Содержимое всех результатов инструментов в истории вызовов."""
        return [
            part.content
            for messages in self.seen
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]

    def system_texts(self) -> list[str]:
        """Тексты системных сообщений первого вызова агента."""
        for messages in self.seen:
            texts = _prompt_texts(messages)
            if texts:
                return texts
        return []


def _is_extractor(info: AgentInfo) -> bool:
    """Вызов `extract_context` узнаётся по схеме `EveningContext`."""
    properties = info.output_tools[0].parameters_json_schema.get("properties", {})
    return "mood" in properties


def _agent(
    script: Script,
    data: Any,
    prompts: PromptLibrary,
    *,
    usage: TurnUsage | None = None,
) -> CineMatchAgent:
    """Агент с одной и той же подменённой моделью для агента и классификатора."""
    turn_usage = usage if usage is not None else TurnUsage()
    model = MeteredModel(FunctionModel(script), turn_usage)
    return CineMatchAgent(LlmModels(agent=model, classifier=model), prompts, data)


def _answer(
    text: str = "Расскажите, какое у вас настроение?",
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
