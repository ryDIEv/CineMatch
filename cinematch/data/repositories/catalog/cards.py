"""Карточки `MovieCard` и жанры фильмов — data/120 §3–4, data/130 §4.4–4.6."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from cinematch.data.models import Genre, Movie, MovieGenre
from cinematch.overall.contracts import MovieCard

from .candidates import Candidate

POSTER_BASE = "https://image.tmdb.org/t/p/w342"


def genre_names_for_movies(session: Session, movie_ids: Iterable[int]) -> dict[int, list[str]]:
    """Жанры фильмов по возрастанию `genres.tmdb_id` — data/120 §4."""
    ids = list(movie_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(MovieGenre.movie_id, Genre.name)
        .join(Genre, Genre.id == MovieGenre.genre_id)
        .where(MovieGenre.movie_id.in_(ids))
        .order_by(Genre.tmdb_id)
    ).all()
    grouped: dict[int, list[str]] = defaultdict(list)
    for movie_id, name in rows:
        grouped[movie_id].append(name)
    return dict(grouped)


def poster_url(poster_path: str | None) -> str | None:
    """`poster_url` из `poster_path` — data/120 §3."""
    if not poster_path:
        return None
    return f"{POSTER_BASE}{poster_path}"


def card_from_movie(movie: Movie, genres: list[str]) -> MovieCard:
    """Собрать `MovieCard` из строки `movies` (contracts §2.1)."""
    return MovieCard(
        movie_id=movie.id,
        tmdb_id=movie.tmdb_id,
        title=movie.title,
        year=movie.year,
        runtime=movie.runtime,
        rating=movie.rating,
        vote_count=movie.vote_count,
        age_rating=movie.age_rating,
        genres=genres,
        poster_url=poster_url(movie.poster_path),
    )


def card_from_candidate(candidate: Candidate, genres: list[str]) -> MovieCard:
    """`MovieCard` из строки кандидата: второй запрос к `movies` не нужен."""
    return MovieCard(
        movie_id=candidate.movie_id,
        tmdb_id=candidate.tmdb_id,
        title=candidate.title,
        year=candidate.year,
        runtime=candidate.runtime,
        rating=candidate.rating,
        vote_count=candidate.vote_count,
        age_rating=candidate.age_rating,
        genres=genres,
        poster_url=poster_url(candidate.poster_path),
    )


def cards_for_movies(session: Session, movie_ids: Sequence[int]) -> dict[int, MovieCard]:
    """Карточки для набора фильмов одним запросом жанров (data/146 §3, п. 5)."""
    if not movie_ids:
        return {}
    movies = session.scalars(select(Movie).where(Movie.id.in_(movie_ids))).all()
    genres = genre_names_for_movies(session, [movie.id for movie in movies])
    return {movie.id: card_from_movie(movie, genres.get(movie.id, [])) for movie in movies}
