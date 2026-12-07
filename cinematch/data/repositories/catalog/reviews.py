"""Оценки и профиль: выборки для ADR-013 и ADR-050."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Row, and_, select
from sqlalchemy.orm import Session

from cinematch.data.models import (
    Genre,
    Movie,
    MovieCast,
    MovieGenre,
    Person,
    UserChoice,
    UserRating,
)


def ratings_with_genres(session: Session, user_id: str, limit: int) -> list[Row]:
    """Оценки пользователя по убыванию `rated_at` — data/130 §4.1."""
    return list(
        session.execute(
            select(
                UserRating.movie_id,
                Movie.title,
                Movie.year,
                UserRating.rating,
                UserRating.mood_match,
                UserRating.rated_at,
            )
            .join(Movie, Movie.id == UserRating.movie_id)
            .where(UserRating.user_id == user_id)
            .order_by(UserRating.rated_at.desc(), UserRating.movie_id.asc())
            .limit(limit)
        ).all()
    )


def all_ratings(session: Session, user_id: str) -> list[tuple[int, int]]:
    """Все оценки `(movie_id, rating)` — профиль считается по всем (ADR-013)."""
    return list(
        session.execute(
            select(UserRating.movie_id, UserRating.rating).where(UserRating.user_id == user_id)
        ).all()
    )


def movie_genre_pairs(session: Session, movie_ids: Sequence[int]) -> list[tuple[int, str]]:
    """Пары `(movie_id, название жанра)` для профиля (ADR-013)."""
    if not movie_ids:
        return []
    return list(
        session.execute(
            select(MovieGenre.movie_id, Genre.name)
            .join(Genre, Genre.id == MovieGenre.genre_id)
            .where(MovieGenre.movie_id.in_(movie_ids))
        ).all()
    )


def movie_actor_pairs(session: Session, movie_ids: Sequence[int]) -> list[tuple[int, str]]:
    """Пары `(movie_id, имя актёра)` по `movie_cast` (ADR-013)."""
    if not movie_ids:
        return []
    return list(
        session.execute(
            select(MovieCast.movie_id, Person.name)
            .join(Person, Person.id == MovieCast.person_id)
            .where(MovieCast.movie_id.in_(movie_ids))
        ).all()
    )


def mood_penalty_genres(session: Session, user_id: str, mood: str) -> set[str]:
    """Жанры с `mood_match = 'no'` при том же настроении — ADR-050.

    Выборка: `user_ratings`, соединённая с `user_choices` по `(user_id, movie_id)`,
    где выбор `rated`, оценка `mood_match = 'no'`, а `user_choices.mood` равен
    текущему настроению.
    """
    rows = session.execute(
        select(Genre.name)
        .join(MovieGenre, MovieGenre.genre_id == Genre.id)
        .join(UserRating, UserRating.movie_id == MovieGenre.movie_id)
        .join(
            UserChoice,
            and_(
                UserChoice.user_id == UserRating.user_id,
                UserChoice.movie_id == UserRating.movie_id,
            ),
        )
        .where(UserRating.user_id == user_id)
        .where(UserRating.mood_match == "no")
        .where(UserChoice.status == "rated")
        .where(UserChoice.mood == mood)
        .distinct()
    ).all()
    return {name for (name,) in rows}
