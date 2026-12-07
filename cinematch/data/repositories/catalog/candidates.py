"""Кандидаты подборки: SQL с запасом и подсчёт совпавших жанров — data/130 §4.4."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from cinematch.data.models import Movie, MovieGenre, UserRating

# Порог голосов и обязательный рейтинг — data/130 §5, ADR-041.
MIN_VOTE_COUNT = 100


@dataclass(frozen=True, slots=True)
class Candidate:
    """Строка кандидата `find_movies` до пересортировки (data/130 §4.4)."""

    movie_id: int
    tmdb_id: int
    title: str
    year: int | None
    runtime: int | None
    rating: float | None
    vote_count: int
    age_rating: str | None
    poster_path: str | None
    matched: int


def _matched_subquery(genre_ids: Sequence[int]) -> object:
    """Подзапрос числа совпавших жанров; логика — ИЛИ (data/130 §4.4, п. 3)."""
    return (
        select(MovieGenre.movie_id, func.count().label("matched"))
        .where(MovieGenre.genre_id.in_(genre_ids))
        .group_by(MovieGenre.movie_id)
        .subquery("gm")
    )


def _base_query(genre_ids: Sequence[int]) -> tuple[object, object, object | None]:
    """Запрос `movies` и колонка `matched`; без жанров — 0 у всех строк."""
    matched = _matched_subquery(genre_ids) if genre_ids else None
    if matched is None:
        # Без `genres` подзапрос не выполняется: matched = 0 у всех строк (data/130 §4.4).
        return select(Movie, literal(0).label("matched")), literal(0), None
    query = select(Movie, matched.c.matched).outerjoin(matched, matched.c.movie_id == Movie.id)
    return query, func.coalesce(matched.c.matched, 0), matched


def _base_conditions(user_id: str) -> list[object]:
    """Рейтинг и порог голосов — всегда (data/130 §4.4, п. 1)."""
    return [
        Movie.rating.is_not(None),
        Movie.vote_count >= MIN_VOTE_COUNT,
        Movie.id.not_in(select(UserRating.movie_id).where(UserRating.user_id == user_id)),
    ]


def _filter_conditions(
    *,
    year_from: int | None,
    year_to: int | None,
    min_rating: float | None,
    max_runtime: int | None,
    exclude_ids: Sequence[int],
) -> list[object]:
    """Необязательные условия; в SQL попадают только заданные (data/130 §1, п. 6)."""
    conditions: list[object] = []
    if year_from is not None:
        conditions.append(Movie.year >= year_from)
    if year_to is not None:
        conditions.append(Movie.year <= year_to)
    if min_rating is not None:
        conditions.append(Movie.rating >= min_rating)
    if max_runtime is not None:
        conditions.append(Movie.runtime.is_not(None))
        conditions.append(Movie.runtime <= max_runtime)
    if exclude_ids:
        conditions.append(Movie.id.not_in(list(exclude_ids)))
    return conditions


def _exclude_conditions(genre_ids: Sequence[int]) -> list[object]:
    """Фильм с любым запрещённым жанром не возвращается (data/130 §4.4, п. 3)."""
    return [
        ~(
            select(MovieGenre.movie_id)
            .where(MovieGenre.movie_id == Movie.id)
            .where(MovieGenre.genre_id == genre_id)
            .exists()
        )
        for genre_id in genre_ids
    ]


def find_candidates(
    session: Session,
    *,
    user_id: str,
    genre_ids: Sequence[int] = (),
    exclude_genre_ids: Sequence[int] = (),
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    max_runtime: int | None = None,
    exclude_ids: Sequence[int] = (),
    limit: int,
) -> list[Candidate]:
    """Кандидаты `find_movies` с запасом по порядку SQL — data/130 §4.4.

    `limit` — уже вычисленный размер выдачи `min(3 × limit, 45)` (ADR-049).
    Условия, которые в документе записаны как `:param IS NULL OR …`, добавляются
    в SQL только при заданном значении (data/130 §1, п. 6).
    """
    query, matched_column, matched = _base_query(genre_ids)
    conditions = _base_conditions(user_id)
    conditions += _filter_conditions(
        year_from=year_from,
        year_to=year_to,
        min_rating=min_rating,
        max_runtime=max_runtime,
        exclude_ids=exclude_ids,
    )
    if matched is not None:
        conditions.append(matched.c.matched > 0)
    conditions += _exclude_conditions(exclude_genre_ids)

    query = (
        query.where(*conditions)
        .order_by(
            matched_column.desc(),
            Movie.rating.desc(),
            Movie.vote_count.desc(),
            Movie.id.asc(),
        )
        .limit(limit)
    )
    rows = session.execute(query).all()
    return [_candidate(movie, matched_count) for movie, matched_count in rows]


def _candidate(movie: Movie, matched_count: int | None) -> Candidate:
    """Строка выдачи → `Candidate`; `matched` по умолчанию 0."""
    return Candidate(
        movie_id=movie.id,
        tmdb_id=movie.tmdb_id,
        title=movie.title,
        year=movie.year,
        runtime=movie.runtime,
        rating=movie.rating,
        vote_count=movie.vote_count,
        age_rating=movie.age_rating,
        poster_path=movie.poster_path,
        matched=int(matched_count or 0),
    )
