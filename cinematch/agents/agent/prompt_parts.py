"""Сборка частей `instructions` хода агента — 125 §2, 146 §6.

Промпт, контекст вечера и подсказки хода собираются здесь, а `core.py` держит
сам ход: модель, инструменты и один повтор. Разделение по ответственности
такое же, как у пакета оркестратора (этапы сессии — отдельные модули).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import EveningContext, SessionState

from ..trace import context_summary
from .prompt import (
    CITY_UNKNOWN,
    MINUTES_UNKNOWN,
    PENDING_NONE,
    QUESTIONS_BEFORE_PICK,
    format_profile,
    format_today,
)
from .turn_state import TurnHints


class PromptPartsMixin:
    """Части инструкций одного хода: плейсхолдеры 125 §2 и подсказки 146 §6."""

    prompts: Any
    data: Any

    def system_prompt(
        self,
        *,
        today: str,
        city: str,
        questions_left: int,
        context: EveningContext,
        profile: PreferenceProfile | None,
        pending_feedback: str = PENDING_NONE,
    ) -> str:
        """Собрать `system_agent.md` по таблице плейсхолдеров 125 §2."""
        minutes = (
            str(context.available_minutes)
            if context.available_minutes is not None
            else MINUTES_UNKNOWN
        )
        return self.prompts.render(
            "system_agent.md",
            today=today,
            city=city or CITY_UNKNOWN,
            genres=", ".join(self.data.get_genres()),
            questions_left=questions_left,
            available_minutes=minutes,
            pending_feedback=pending_feedback,
            profile=format_profile(profile),
        )

    @staticmethod
    def context_block(context: EveningContext) -> str:
        """Накопленный контекст вечера отдельной частью системного сообщения.

        Плейсхолдера для контекста в таблице 125 нет, а 146 §6, п. 1 требует
        передать агенту накопленный `context`; блок повторяет данные сессии и
        не содержит собственных указаний. Настроение из этого блока пришло из
        прошлых сообщений: автоматические ограничения по нему не действуют,
        пока оно не названо в текущем (ADR-051).
        """
        summary = f"Что уже известно о вечере: {context_summary(context)}."
        if context.mood is not None:
            summary += (
                " Настроение здесь из прошлых сообщений: таблицу настроений"
                " по нему не применяй, пока оно не названо в текущем."
            )
        return summary

    def prompt_parts(
        self,
        *,
        state: SessionState,
        profile: PreferenceProfile | None,
        today: str | None,
        city: str | None,
        hints: TurnHints,
    ) -> list[str]:
        """Части инструкций: промпт, контекст вечера, прошлая подборка, карточка."""
        context = state.context or EveningContext()
        left = (
            hints.questions_left
            if hints.questions_left is not None
            else max(QUESTIONS_BEFORE_PICK - state.clarifications_asked, 0)
        )
        parts = [
            self.system_prompt(
                today=today or format_today(date.today()),
                city=city or CITY_UNKNOWN,
                questions_left=left,
                context=context,
                profile=profile,
                pending_feedback=hints.pending_feedback,
            )
        ]
        if state.context is not None:
            parts.append(self.context_block(context))
        if hints.last_shown:
            # Прошлая подборка: без неё «второй» и «этот фильм» не разрешаются.
            parts.append(hints.last_shown)
        if hints.movie_id is not None:
            # Подсказка при нажатии на карточку: реакцию выбирает модель (130 §1).
            # Название снимает вопрос «какой именно фильм», когда в подборке их три.
            label = f" «{hints.movie_title}»" if hints.movie_title else ""
            parts.append(f"Человек нажал карточку фильма{label} с movie_id={hints.movie_id}.")
        return parts
