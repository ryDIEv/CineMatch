"""Инструменты записи: выбор, оценка и закрытие — agents/130 §4.7–4.9."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, ValidationError

from cinematch.overall.contracts import PendingChoice
from cinematch.overall.errors import ToolError

from .base import ToolRegistryBase

type ChoiceMovie = Annotated[int, Field(description="Фильм из последней подборки")]
type RatingMovie = Annotated[int, Field(description="Идентификатор фильма из каталога")]
type RatingValue = Annotated[int, Field(ge=1, le=10, description="Оценка от 1 до 10")]
type MoodMatch = Annotated[str | None, Field(description="yes, partly, no или null")]


class ChoiceTools(ToolRegistryBase):
    """Запись выбора и оценки; проверка `last_shown_ids` — data/130 §4.7."""

    def save_choice(self, movie_id: ChoiceMovie) -> dict[str, int] | dict[str, dict[str, str]]:
        """Сохранить выбор фильма из последней подборки."""
        self.notify("save_choice")
        if movie_id not in self.state.last_shown_ids:
            # Фильм выбирают следующим сообщением, когда last_shown_ids — уже
            # прошлая подборка (data/130 §4.7).
            return self._error(
                ToolError("NOT_FOUND", "Фильм не входит в последнюю подборку. Уточните выбор.")
            )
        try:
            result = self.data.save_choice(self.user_id, movie_id, mood=self.context.mood)
        except ToolError as error:
            return self._error(error)
        self.pending = PendingChoice(choice_id=result["choice_id"], movie_id=movie_id)
        return result

    def save_rating(
        self,
        movie_id: RatingMovie,
        rating: RatingValue,
        mood_match: MoodMatch = None,
    ) -> dict[str, Any] | dict[str, dict[str, str]]:
        """Сохранить оценку 1–10 и подошёл ли фильм под настроение."""
        self.notify("save_rating")
        # `source` подставляет код: после выбора из подборки — after_choice,
        # иначе — manual (130 §4, п. 6).
        source = (
            "after_choice"
            if self.pending is not None and self.pending.movie_id == movie_id
            else "manual"
        )
        try:
            result = self.data.save_rating(
                user_id=self.user_id,
                movie_id=movie_id,
                rating=rating,
                source=source,
                mood_match=mood_match,
            )
        except (ToolError, ValidationError, ValueError) as error:
            if isinstance(error, ToolError):
                return self._error(error)
            return self._error(ToolError("INVALID_PARAM", "mood_match: недопустимое значение"))
        if self.pending is not None and self.pending.movie_id == movie_id:
            self.pending = None
        return result

    def close_choice(self) -> dict[str, bool] | dict[str, dict[str, str]]:
        """Закрыть неоценённый выбор без оценки."""
        self.notify("close_choice")
        if self.pending is None:
            return self._error(ToolError("NOT_FOUND", "Ожидающего выбора нет."))
        choice_id = self.pending.choice_id
        try:
            result = self.data.close_choice(choice_id, status="dismissed")
        except ToolError as error:
            return self._error(error)
        self.pending = None
        return result
