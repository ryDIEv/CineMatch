"""Результат хода агента и служебные обёртки — 146 §6, contracts §2.2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic_ai.messages import ModelMessage

from cinematch.overall.contracts import (
    AgentOutput,
    AgentTrace,
    EveningContext,
    MovieCard,
    PendingChoice,
)

# Причина повтора, когда ответ не разобрался как `AgentOutput` — 120 §5, п. 1.
SCHEMA_REASON = "ответ не соответствует схеме AgentOutput"


class InvalidOutput(Exception):
    """Ответ не прошёл проверку; вызывающий решает про повтор (130 §4, п. 8)."""

    def __init__(self, reason: str, messages: list[ModelMessage]) -> None:
        self.reason = reason
        self.messages = messages
        super().__init__(reason)


@dataclass(slots=True)
class AgentTurn:
    """Результат хода агента для оркестратора (146 §6).

    `messages` — история модели для `SessionState.messages`, `pending` — кэш
    неоценённого выбора после `save_choice`, `movies` — карточки всех поисков
    хода: из них оркестратор собирает `RecommendedMovie` по `movie_ids` ответа
    (contracts.md §2.2).
    """

    output: AgentOutput
    movies: list[MovieCard] = field(default_factory=list)
    trace: list[AgentTrace] = field(default_factory=list)
    context: EveningContext = field(default_factory=EveningContext)
    pending: PendingChoice | None = None
    messages: list[ModelMessage] = field(default_factory=list)
    tool_calls: int = 0


def reason_of(errors: list[str]) -> str | None:
    """Причины проверки одной строкой для `{error}`; пусто — ответ годен."""
    return "; ".join(errors) if errors else None


def empty_output() -> AgentOutput:
    """Заглушка вместо невалидного первого ответа: её заменяет повтор."""
    return AgentOutput(kind="message", text="", movie_ids=[], reasons=[])


def safe_progress(
    on_progress: Callable[[str, str], None] | None,
) -> Callable[[str, str], None] | None:
    """Ошибка обработчика прогресса не прерывает ход (contracts.md §3, п. 2)."""
    if on_progress is None:
        return None

    def emit(step: str, text: str) -> None:
        try:
            on_progress(step, text)
        except Exception:
            return

    return emit
