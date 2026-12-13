"""Подсказки хода агента одним объектом — 146 §6, п. 1.

Оркестратор знает о ходе больше, чем сессия и профиль: сколько вопросов
осталось, какой выбор ждёт оценки, на какую карточку нажали и что было в
прошлой подборке. Все эти значения идут в промпт одним аргументом, чтобы
`build` и `run` не обрастали параметрами.
"""

from __future__ import annotations

from dataclasses import dataclass

from .prompt import PENDING_NONE


@dataclass(frozen=True, slots=True)
class TurnHints:
    """Подсказки хода: вопросы, ожидающий выбор, карточка и прошлая подборка."""

    questions_left: int | None = None
    pending_feedback: str = PENDING_NONE
    movie_id: int | None = None
    movie_title: str | None = None
    last_shown: str | None = None
