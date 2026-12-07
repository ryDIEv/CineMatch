"""Состояние одного хода и разобранный этап сессии — agents/120 §3, 146 §1."""

from __future__ import annotations

from dataclasses import dataclass, field

from cinematch.agents.llm import TurnUsage
from cinematch.data.schemas import PendingFeedback
from cinematch.overall.contracts import RequestClass, SessionState, Stage


@dataclass(slots=True)
class TurnLog:
    """Поля журнала хода; заполняются по мере шагов 146 §1.

    Этап и класс запроса нужны журналу даже тогда, когда дальше случилась
    ошибка, поэтому они живут в изменяемом объекте, а не в локальных значениях.
    """

    usage: TurnUsage = field(default_factory=TurnUsage)
    stage: Stage = "consent"
    request_class: RequestClass | None = None
    result: str = "error"
    tool_calls: int = 0


@dataclass(slots=True)
class Resolved:
    """Этап, состояние сессии и неоценённый выбор одного хода (120 §3)."""

    stage: Stage
    state: SessionState | None
    feedback: PendingFeedback | None
