"""Фильмы каталога: размер, поиск и карточка — data/130 §4.5–4.6, 4.20."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from cinematch.data.models import Movie, MovieCast, Person


def catalog_size(session: Session) -> int:
    """`SELECT COUNT(*) FROM movies` — data/130 §4.20."""
    return int(session.scalar(select(func.count()).select_from(Movie)) or 0)


def catalog_is_empty(session: Session) -> bool:
    """`SELECT 1 FROM movies LIMIT 1` пуст — каталог не загружен."""
    return session.scalar(select(Movie.id).limit(1)) is None


def movie_exists(session: Session, movie_id: int) -> bool:
    """Есть ли фильм в каталоге (data/130 §4.5, §4.7, §4.8)."""
    return session.scalar(select(Movie.id).where(Movie.id == movie_id)) is not None


def movie_by_id(session: Session, movie_id: int) -> Movie | None:
    """Строка `movies` для `get_movie_with_credits` (data/130 §4.5)."""
    return session.get(Movie, movie_id)


def actors_for_movie(session: Session, movie_id: int) -> list[str]:
    """Имена первых 10 актёров по `billing_order` — data/130 §4.5."""
    return list(
        session.scalars(
            select(Person.name)
            .join(MovieCast, MovieCast.person_id == Person.id)
            .where(MovieCast.movie_id == movie_id)
            .order_by(MovieCast.billing_order)
            .limit(10)
        )
    )


def search_by_title(
    session: Session, title_norm: str, year: int | None, limit: int = 5
) -> list[Movie]:
    """Поиск по `title_norm`: точное, с начала, подстрока — data/130 §4.6."""
    exact = Movie.title_norm == title_norm
    prefix = Movie.title_norm.startswith(title_norm, autoescape=True)
    contains = Movie.title_norm.contains(title_norm, autoescape=True)
    query = select(Movie).where(or_(exact, prefix, contains))
    if year is not None:
        query = query.where(Movie.year == year)
    query = query.order_by(
        exact.desc(),
        prefix.desc(),
        Movie.vote_count.desc(),
        Movie.id.asc(),
    ).limit(limit)
    return list(session.scalars(query))
