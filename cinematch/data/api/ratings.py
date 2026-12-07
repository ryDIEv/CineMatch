"""Оценки, профиль и выборы — data/130 §4.1–4.2, 4.7–4.9."""

from __future__ import annotations

from cinematch.data import db
from cinematch.data.repositories import catalog, choices, ratings
from cinematch.data.schemas import PreferenceProfile, RatedMovie
from cinematch.data.services.profile import build_profile
from cinematch.overall.contracts import Mood
from cinematch.overall.errors import ErrorCode, ToolError

from .params import (
    MOOD_MATCHES,
    MOODS,
    RATING_SOURCES,
    invalid,
    require_int,
    require_positive_int,
)


def get_user_ratings(user_id: str, limit: int = 20) -> list[RatedMovie]:
    """Оценки пользователя по убыванию `rated_at` — data/130 §4.1."""
    limit = require_int(limit, "limit", 1, 50)
    with db.translate_db_errors(), db.session_scope() as session:
        rows = catalog.ratings_with_genres(session, user_id, limit)
        genres = catalog.genre_names_for_movies(session, [row.movie_id for row in rows])
        return [
            RatedMovie(
                movie_id=row.movie_id,
                title=row.title,
                year=row.year,
                genres=genres.get(row.movie_id, []),
                rating=row.rating,
                mood_match=row.mood_match,
                rated_at=row.rated_at,
            )
            for row in rows
        ]


def get_user_profile(user_id: str) -> PreferenceProfile:
    """Профиль по всем оценкам, считается при чтении — data/130 §4.2, ADR-013."""
    with db.translate_db_errors(), db.session_scope() as session:
        return build_profile(session, user_id)


def save_choice(user_id: str, movie_id: int, mood: Mood | None = None) -> dict[str, int]:
    """Выбрать фильм: прежний `pending` → `dismissed`, новый — `pending`.

    Проверку по `last_shown_ids` выполняет реестр инструментов до вызова
    (data/130 §4.7); здесь — остальные проверки и запись `mood` (ADR-050).
    """
    movie_id = require_positive_int(movie_id, "movie_id")
    if mood is not None and mood not in MOODS:
        raise invalid("mood: недопустимое значение")
    with db.translate_db_errors(), db.session_scope() as session:
        if not catalog.movie_exists(session, movie_id):
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")
        choices.dismiss_pending(session, user_id)
        choice_id = choices.insert_pending(session, user_id=user_id, movie_id=movie_id, mood=mood)
        return {"choice_id": choice_id}


def save_rating(
    *,
    user_id: str,
    movie_id: int,
    rating: int,
    source: str,
    mood_match: str | None = None,
) -> dict[str, object]:
    """Upsert оценки; `pending` по фильму закрывается как `rated` — data/130 §4.8."""
    movie_id = require_positive_int(movie_id, "movie_id")
    rating = require_int(rating, "rating", 1, 10)
    if source not in RATING_SOURCES:
        raise invalid("source: ожидается after_choice или manual")
    if mood_match is not None and mood_match not in MOOD_MATCHES:
        raise invalid("mood_match: ожидается yes, partly, no или None")
    with db.translate_db_errors(), db.session_scope() as session:
        if not catalog.movie_exists(session, movie_id):
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")
        ratings.upsert_rating(
            session,
            user_id=user_id,
            movie_id=movie_id,
            rating=rating,
            source=source,
            mood_match=mood_match,
        )
        closed_choice_id = ratings.close_pending_choice_for_movie(session, user_id, movie_id)
        return {"saved": True, "closed_choice_id": closed_choice_id}


def close_choice(choice_id: int, status: str = "dismissed") -> dict[str, bool]:
    """Закрыть выбор без оценки — data/130 §4.9.

    Документ проверяет только `status` (`INVALID_PARAM`) и наличие строки в
    `pending` (`NOT_FOUND`); `choice_id` подставляет код из `SessionState.pending`,
    поэтому диапазон здесь не проверяется.
    """
    if status != "dismissed":
        raise invalid("status: единственное значение — dismissed")
    with db.translate_db_errors(), db.session_scope() as session:
        if not choices.close_choice(session, choice_id):
            raise ToolError(ErrorCode.NOT_FOUND, "Выбор не найден.")
        return {"closed": True}
