"""Выборы, ожидающий ответ и история — data/130 §4.15–4.17."""

from __future__ import annotations

from cinematch.data.schemas import (
    HistoryItem,
    PendingFeedback,
)
from cinematch.overall.contracts import Mood
from cinematch.overall.errors import ErrorCode, ToolError

from .base import (
    MOODS,
    FakeDataModuleBase,
    _invalid,
    _journal,
    _require_int,
    _require_positive_int,
)


class ChoicesMixin(FakeDataModuleBase):
    """Выборы, ожидающий ответ, история и удаление."""

    @_journal
    def save_choice(self, user_id: str, movie_id: int, mood: Mood | None = None) -> dict[str, int]:
        """Выбрать фильм из последней подборки; `mood` сохраняется (§4.7).

        Проверку по `last_shown_ids` в рабочем коде делает реестр инструментов;
        заглушка выполняет её сама — тестам агента так проще проверить отказ.
        """
        movie_id = _require_positive_int(movie_id, "movie_id")
        if mood is not None and mood not in MOODS:
            raise _invalid("mood: недопустимое значение")
        if self._card_by_id(movie_id) is None:
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")
        if movie_id not in self.last_shown.get(user_id, []):
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не входит в последнюю подборку.")
        return {"choice_id": self._insert_choice(user_id, movie_id, mood)}

    @_journal
    def close_choice(self, choice_id: int, status: str = "dismissed") -> dict[str, bool]:
        """Закрыть выбор без оценки — data/130 §4.9."""
        if status != "dismissed":
            raise _invalid("status: единственное значение — dismissed")
        for choices in self.choices.values():
            for choice in choices:
                if choice.choice_id == choice_id and choice.status == "pending":
                    choice.status = "dismissed"
                    choice.closed_at = self._now()
                    return {"closed": True}
        raise ToolError(ErrorCode.NOT_FOUND, "Выбор не найден.")

    @_journal
    def get_pending_feedback(self, user_id: str) -> PendingFeedback | None:
        """Ожидающий выбор с карточкой фильма — data/130 §4.15."""
        for choice in self.choices.get(user_id, []):
            if choice.status == "pending":
                card = self._card_by_id(choice.movie_id)
                if card is None:
                    return None
                return PendingFeedback(
                    choice_id=choice.choice_id,
                    movie=card.model_copy(deep=True),
                    chosen_at=choice.chosen_at,
                )
        return None

    @_journal
    def get_history(self, user_id: str, limit: int = 50) -> list[HistoryItem]:
        """Оценки и выборы по убыванию времени — data/130 §4.16."""
        limit = _require_int(limit, "limit", 1, 50)
        rows: list[tuple[str, HistoryItem]] = []
        for movie_id, rating in self.ratings.get(user_id, {}).items():
            card = self._card_by_id(movie_id)
            if card is None:
                continue
            rows.append(
                (
                    rating.rated_at,
                    HistoryItem(
                        kind="rating",
                        movie=card.model_copy(deep=True),
                        rating=rating.rating,
                        mood_match=rating.mood_match,
                        status=None,
                        at=rating.rated_at,
                    ),
                )
            )
        for choice in self.choices.get(user_id, []):
            card = self._card_by_id(choice.movie_id)
            if card is None:
                continue
            rows.append(
                (
                    choice.chosen_at,
                    HistoryItem(
                        kind="choice",
                        movie=card.model_copy(deep=True),
                        rating=None,
                        mood_match=None,
                        status=choice.status,
                        at=choice.chosen_at,
                    ),
                )
            )
        rows.sort(key=lambda item: item[0], reverse=True)
        return [item for _at, item in rows[:limit]]

    @_journal
    def delete_user_data(self, user_id: str) -> dict[str, dict[str, int]]:
        """Удалить данные пользователя; отсутствующий — нули (§4.17)."""
        counts = {
            "user_ratings": len(self.ratings.get(user_id, {})),
            "user_choices": len(self.choices.get(user_id, [])),
            "sessions": 1 if user_id in self.sessions else 0,
            "users": 1 if user_id in self.users else 0,
        }
        self.users.pop(user_id, None)
        self.ratings.pop(user_id, None)
        self.choices.pop(user_id, None)
        self.sessions.pop(user_id, None)
        self.weather.pop(user_id, None)
        self.last_shown.pop(user_id, None)
        return {"deleted_counts": counts}
