"""Оценки и профиль вкуса — data/130 §4.1–4.2, ADR-013."""

from __future__ import annotations

from collections.abc import Sequence

from cinematch.data.schemas import (
    PreferenceProfile,
    RatedMovie,
)
from cinematch.overall.errors import ErrorCode, ToolError

from .base import (
    MAX_ACTORS,
    MOOD_MATCHES,
    NEUTRAL_RATING,
    RATING_SCALE,
    RATING_SOURCES,
    FakeDataModuleBase,
    _invalid,
    _journal,
    _Rating,
    _require_int,
    _require_positive_int,
)


class RatingsMixin(FakeDataModuleBase):
    """Оценки, профиль и запись оценки в памяти."""

    @_journal
    def get_user_ratings(self, user_id: str, limit: int = 20) -> list[RatedMovie]:
        """Оценки пользователя по убыванию `rated_at` — data/130 §4.1."""
        limit = _require_int(limit, "limit", 1, 50)
        rows = sorted(
            self.ratings.get(user_id, {}).items(),
            key=lambda item: item[1].rated_at,
            reverse=True,
        )
        result: list[RatedMovie] = []
        for movie_id, rating in rows[:limit]:
            card = self._card_by_id(movie_id)
            if card is None:
                continue
            result.append(
                RatedMovie(
                    movie_id=movie_id,
                    title=card.title,
                    year=card.year,
                    genres=list(card.genres),
                    rating=rating.rating,
                    mood_match=rating.mood_match,
                    rated_at=rating.rated_at,
                )
            )
        return result

    @_journal
    def get_user_profile(self, user_id: str) -> PreferenceProfile:
        """Профиль по всем оценкам по формуле ADR-013 — data/130 §4.2."""
        ratings = self.ratings.get(user_id, {})
        if not ratings:
            return PreferenceProfile(genre_weights={}, actor_weights={}, ratings_count=0)

        normalized = {
            movie_id: (rating.rating - NEUTRAL_RATING) / RATING_SCALE
            for movie_id, rating in ratings.items()
        }
        genre_pairs: list[tuple[int, str]] = []
        actor_pairs: list[tuple[int, str]] = []
        for movie_id in ratings:
            card = self._card_by_id(movie_id)
            if card is None:
                continue
            genre_pairs.extend((movie_id, name) for name in card.genres)
            item = self._details.get(movie_id, {})
            actors = list(item.get("actors", []))[:10]
            actor_pairs.extend((movie_id, name) for name in actors)

        return PreferenceProfile(
            genre_weights=self._weights(genre_pairs, normalized),
            actor_weights=dict(list(self._weights(actor_pairs, normalized).items())[:MAX_ACTORS]),
            ratings_count=len(ratings),
        )

    @staticmethod
    def _weights(
        pairs: Sequence[tuple[int, str]], normalized: dict[int, float]
    ) -> dict[str, float]:
        """`weight = round(raw × n / (n + 3), 3)`, |weight| ≤ 1 (ADR-013)."""
        totals: dict[str, float] = {}
        counts: dict[str, int] = {}
        for movie_id, name in pairs:
            value = normalized.get(movie_id)
            if value is None:
                continue
            totals[name] = totals.get(name, 0.0) + value
            counts[name] = counts.get(name, 0) + 1
        weighted = {
            name: round(
                max(
                    -1.0,
                    min(
                        1.0,
                        (totals[name] / counts[name]) * (counts[name] / (counts[name] + 3)),
                    ),
                ),
                3,
            )
            for name in totals
        }
        # Порядок ключей: |weight| по убыванию, затем название (ADR-013, п. 5).
        return dict(sorted(weighted.items(), key=lambda item: (-abs(item[1]), item[0])))

    @_journal
    def save_rating(
        self,
        *,
        user_id: str,
        movie_id: int,
        rating: int,
        source: str,
        mood_match: str | None = None,
    ) -> dict[str, object]:
        """Upsert оценки; `pending` по фильму закрывается как `rated` (§4.8)."""
        movie_id = _require_positive_int(movie_id, "movie_id")
        rating = _require_int(rating, "rating", 1, 10)
        if source not in RATING_SOURCES:
            raise _invalid("source: ожидается after_choice или manual")
        if mood_match is not None and mood_match not in MOOD_MATCHES:
            raise _invalid("mood_match: ожидается yes, partly, no или None")
        if self._card_by_id(movie_id) is None:
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")

        self.ratings.setdefault(user_id, {})[movie_id] = _Rating(
            rating=rating,
            source=source,
            mood_match=mood_match,
            rated_at=self._now(),
        )
        closed_choice_id: int | None = None
        for choice in self.choices.get(user_id, []):
            if choice.movie_id == movie_id and choice.status == "pending":
                choice.status = "rated"
                choice.closed_at = self._now()
                closed_choice_id = choice.choice_id
        return {"saved": True, "closed_choice_id": closed_choice_id}
