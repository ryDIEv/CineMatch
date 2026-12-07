"""Запросы каталога: фильмы, жанры, актёры — data/120 §3–4, data/130 §4.4–4.6.

`MovieCard` собирается здесь: `poster_url` из `poster_path` (data/120 §3),
жанры — по возрастанию `genres.tmdb_id` (data/120 §4).

Пакет разбит по группам запросов: `candidates.py` — SQL подборки, `cards.py` —
карточки и жанры, `movies.py` — поиск и размер каталога, `genres.py` —
справочник жанров, `reviews.py` — оценки и профиль, `ingest.py` — запись
порции каталога. Имена прежнего модуля `repositories/catalog` сохранены.
"""

from __future__ import annotations

from .candidates import MIN_VOTE_COUNT, Candidate, find_candidates
from .cards import (
    POSTER_BASE,
    card_from_candidate,
    card_from_movie,
    cards_for_movies,
    genre_names_for_movies,
    poster_url,
)
from .genres import genre_ids_by_norm, genre_ids_by_tmdb, genre_names, upsert_genres
from .ingest import upsert_movie
from .movies import (
    actors_for_movie,
    catalog_is_empty,
    catalog_size,
    movie_by_id,
    movie_exists,
    search_by_title,
)
from .reviews import (
    all_ratings,
    mood_penalty_genres,
    movie_actor_pairs,
    movie_genre_pairs,
    ratings_with_genres,
)

__all__ = [
    "MIN_VOTE_COUNT",
    "POSTER_BASE",
    "Candidate",
    "actors_for_movie",
    "all_ratings",
    "card_from_candidate",
    "card_from_movie",
    "cards_for_movies",
    "catalog_is_empty",
    "catalog_size",
    "find_candidates",
    "genre_ids_by_norm",
    "genre_ids_by_tmdb",
    "genre_names",
    "genre_names_for_movies",
    "mood_penalty_genres",
    "movie_actor_pairs",
    "movie_by_id",
    "movie_exists",
    "movie_genre_pairs",
    "poster_url",
    "ratings_with_genres",
    "search_by_title",
    "upsert_genres",
    "upsert_movie",
]
