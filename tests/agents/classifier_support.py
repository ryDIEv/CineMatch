"""Общие помощники тестов классификатора: модель-ответчик и тексты 125 §3."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai.messages import (
    ModelResponse,
    ToolCallPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

# Короткие реакции после подборки или вопроса агента — 125 §3, ADR-053.
REACTIONS = (
    "не то",
    "мимо",
    "ещё",
    "другое",
    "нет",
    "да",
    "один",
    "что-нибудь полегче",
    "а постарше?",
)

# Ответы на вопрос об оценке при ожидающем выборе — 125 §3, ADR-053.
FEEDBACK_ANSWERS = ("7", "не смотрел", "понравилось", "не зашло")


def _responder(value: str, seen: list[list]) -> FunctionModel:
    """FunctionModel, возвращающий значение структурированного ответа."""

    def respond(messages: list, info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        tool = info.output_tools[0].name
        return ModelResponse(
            parts=[ToolCallPart(tool_name=tool, args={"response": value})],
            usage=RequestUsage(input_tokens=12, output_tokens=2),
        )

    return FunctionModel(respond)


def _parts(messages: list, kind: type) -> list[str]:
    return [
        part.content for message in messages for part in message.parts if isinstance(part, kind)
    ]


def _off_topic_messages() -> list[str]:
    """Сообщения набора `off-topic-20.md` — TS-AG-07, 20 строк."""
    path = Path(__file__).resolve().parents[2] / "documents" / "testing" / "off-topic-20.md"
    messages: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) >= 2 and cells[0].isdigit():
            messages.append(cells[1].strip("«»"))
    return messages
