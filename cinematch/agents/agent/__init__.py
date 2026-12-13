"""Агент CineMatch на Pydantic AI — ADR-026, ADR-027, ADR-045, ADR-048.

Один агент со всеми инструментами (ADR-026): модель сама выбирает вызовы, код
исполняет их и проверяет ответ. Тексты промптов — только файлы `prompts/`
(125, ADR-037), строк промпта в коде нет.

Пакет разбит по ответственности: `prompt.py` — плейсхолдеры и слияние
контекста, `prompt_parts.py` — сборка частей инструкций хода, `turn_state.py` —
подсказки хода одним объектом, `result.py` — результат хода и служебные
обёртки, `core.py` — сам агент и один повтор при невалидном ответе. Имя
`CineMatchAgent` и сигнатуры прежнего модуля `agents/agent` сохранены.

Что делает агент: собирает `system_agent.md` (125 §2), отдаёт инструменты
реестра (`tools/`) и `extract_context`, сливает контекст вечера по правилам
120 §2.0 (ADR-044), делает ровно один повтор при невалидном ответе
(`retry_invalid_output.md`) и возвращает `AgentOutput`, карточки, трассу и
итоговый контекст. Проверка ответа — `guardrails.py`; этапы сессии — оркестратор.
"""

from __future__ import annotations

from .core import CineMatchAgent
from .prompt import (
    CITY_UNKNOWN,
    MINUS,
    MINUTES_UNKNOWN,
    MONTHS,
    PENDING_NONE,
    PLUS,
    PROFILE_EMPTY,
    QUESTIONS_BEFORE_PICK,
    format_profile,
    format_today,
    merge_context,
)
from .result import SCHEMA_REASON, AgentTurn, InvalidOutput
from .turn_state import TurnHints

__all__ = [
    "CITY_UNKNOWN",
    "MINUS",
    "MINUTES_UNKNOWN",
    "MONTHS",
    "PENDING_NONE",
    "PLUS",
    "PROFILE_EMPTY",
    "QUESTIONS_BEFORE_PICK",
    "SCHEMA_REASON",
    "AgentTurn",
    "CineMatchAgent",
    "InvalidOutput",
    "TurnHints",
    "format_profile",
    "format_today",
    "merge_context",
]
