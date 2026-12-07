"""Проверка ответа агента и косметический ремонт — 120 §5, contracts.md §5.

Модуль вынесен из `agent/core.py`: проверка не зависит от промпта и хода
модели, поэтому её можно читать и тестировать отдельно. Ошибки возвращаются
строками для `retry_invalid_output.md`; ремонт касается только лишних знаков
«?» в вопросе и не заменяет повтор при остальных нарушениях.
"""

from __future__ import annotations

from cinematch.agents.guardrails import validate_output
from cinematch.agents.tools import ToolRegistry
from cinematch.overall.contracts import AgentOutput

from .result import reason_of


def output_errors(registry: ToolRegistry, output: AgentOutput) -> list[str]:
    """Проверка ответа по состоянию хода — 120 §5, contracts.md §5."""
    allowed = list(registry.state.last_shown_ids)
    if registry.pending is not None:
        allowed.append(registry.pending.movie_id)
    return validate_output(
        output,
        found=registry.found_cards(),
        available=registry.turn_state.best_found,
        context=registry.context,
        excluded_genres=registry.turn_state.excluded_genres,
        allowed_ids=allowed,
        title_found=registry.turn_state.title_found,
    )


def checked(registry: ToolRegistry, output: AgentOutput) -> tuple[AgentOutput, str | None]:
    """Проверить ответ и исправить единственное косметическое нарушение.

    Лишние знаки «?» в вопросе не стоят повтора к модели: повтор с той же
    историей часто повторяет ошибку и тратит вызовы. Если это единственная
    причина, текст обрезается до первого вопроса; остальные нарушения
    по-прежнему требуют повтора (120 §5).
    """
    errors = output_errors(registry, output)
    repaired = repair_question(output, errors)
    if repaired is not None:
        output = repaired
        errors = output_errors(registry, output)
    return output, reason_of(errors)


def repair_question(output: AgentOutput, errors: list[str]) -> AgentOutput | None:
    """Оставить первый вопрос, если других ошибок нет — 120 §5, п. 5."""
    if not errors or not all(error.startswith("text: в вопросе") for error in errors):
        return None
    first = output.text.find("?")
    if first < 0:
        return None
    return output.model_copy(update={"text": output.text[: first + 1].rstrip()})
