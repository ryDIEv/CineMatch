"""Каталог: поиск фильмов, карточки и справочник — data/130 §4.4–4.6, 4.20–4.21."""

from __future__ import annotations

from dataclasses import dataclass

from cinematch.data import db
from cinematch.data.models import normalize_text
from cinematch.data.repositories import catalog
from cinematch.data.schemas import MovieDetails, MovieSummary, PreferenceProfile
from cinematch.data.services.profile import build_profile
from cinematch.overall.contracts import Mood, MovieCard
from cinematch.overall.errors import ErrorCode, ServiceError, ToolError

from .params import (
    DEFAULT_LIMIT,
    MAX_CANDIDATES,
    MAX_EXCLUDE_IDS,
    MAX_LIMIT,
    MAX_RUNTIME_PARAM,
    MAX_YEAR,
    MIN_LIMIT,
    MIN_RUNTIME,
    MIN_YEAR,
    MOODS,
    genre_norms,
    invalid,
    require_int,
    require_number,
    require_positive_int,
    require_str,
    resolve_genres,
)


@dataclass(frozen=True, slots=True)
class FindQuery:
    """Проверенные параметры `find_movies` — data/130 §4.4."""

    genre_norms: list[str]
    exclude_norms: list[str]
    year_from: int | None
    year_to: int | None
    min_rating: float | None
    max_runtime: int | None
    exclude_ids: list[int]
    mood: Mood | None
    limit: int
    candidates_limit: int


def _build_query(
    *,
    genres: list[str] | None,
    exclude_genres: list[str] | None,
    year_from: int | None,
    year_to: int | None,
    min_rating: float | None,
    max_runtime: int | None,
    exclude_ids: list[int] | None,
    mood: Mood | None,
    limit: int,
) -> FindQuery:
    """Проверить параметры подборки — data/130 §4.4, таблица пределов."""
    if year_from is not None:
        year_from = require_int(year_from, "year_from", MIN_YEAR, MAX_YEAR)
    if year_to is not None:
        year_to = require_int(year_to, "year_to", MIN_YEAR, MAX_YEAR)
    if year_from is not None and year_to is not None and year_from > year_to:
        raise invalid("year_from: должен быть не больше year_to")
    if min_rating is not None:
        min_rating = require_number(min_rating, "min_rating", 0, 10)
    if max_runtime is not None:
        max_runtime = require_int(max_runtime, "max_runtime", MIN_RUNTIME, MAX_RUNTIME_PARAM)
    if exclude_ids is None:
        exclude_ids = []
    if not isinstance(exclude_ids, list) or len(exclude_ids) > MAX_EXCLUDE_IDS:
        raise invalid(f"exclude_ids: ожидается до {MAX_EXCLUDE_IDS} целых")
    if any(isinstance(item, bool) or not isinstance(item, int) for item in exclude_ids):
        raise invalid("exclude_ids: ожидаются целые идентификаторы")
    if mood is not None and mood not in MOODS:
        raise invalid("mood: недопустимое значение")
    limit = require_int(limit, "limit", MIN_LIMIT, MAX_LIMIT)
    return FindQuery(
        genre_norms=genre_norms(genres),
        exclude_norms=genre_norms(exclude_genres),
        year_from=year_from,
        year_to=year_to,
        min_rating=min_rating,
        max_runtime=max_runtime,
        exclude_ids=exclude_ids,
        mood=mood,
        limit=limit,
        candidates_limit=min(3 * limit, MAX_CANDIDATES),
    )


def find_movies(
    *,
    user_id: str,
    genres: list[str] | None = None,
    exclude_genres: list[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    max_runtime: int | None = None,
    exclude_ids: list[int] | None = None,
    mood: Mood | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[MovieCard]:
    """Кандидаты подборки с пересортировкой по профилю — data/130 §4.4.

    SQL берёт `min(3 × limit, 45)` кандидатов, затем функция пересортировывает их
    по `score = matched + Σ weight_g` со штрафом −1,0 за жанр, получивший
    `mood_match = no` при том же настроении (ADR-049, ADR-050).
    """
    query = _build_query(
        genres=genres,
        exclude_genres=exclude_genres,
        year_from=year_from,
        year_to=year_to,
        min_rating=min_rating,
        max_runtime=max_runtime,
        exclude_ids=exclude_ids,
        mood=mood,
        limit=limit,
    )
    return _select_cards(query, user_id)


def _select_cards(query: FindQuery, user_id: str) -> list[MovieCard]:
    """Выбрать и пересортировать карточки подборки — data/130 §4.4, data/146 §3."""
    with db.translate_db_errors(), db.session_scope() as session:
        genre_ids = resolve_genres(session, query.genre_norms)
        exclude_genre_ids = resolve_genres(session, query.exclude_norms)

        # Порядок шагов — data/146 §3: сначала жанры (UNKNOWN_GENRE), затем
        # пустой каталог (CATALOG_EMPTY), затем SQL.
        if catalog.catalog_is_empty(session):
            raise ServiceError(ErrorCode.CATALOG_EMPTY)

        rows = catalog.find_candidates(
            session,
            user_id=user_id,
            genre_ids=genre_ids,
            exclude_genre_ids=exclude_genre_ids,
            year_from=query.year_from,
            year_to=query.year_to,
            min_rating=query.min_rating,
            max_runtime=query.max_runtime,
            exclude_ids=query.exclude_ids,
            limit=query.candidates_limit,
        )
        if not rows:
            return []

        genres_by_movie = catalog.genre_names_for_movies(session, [row.movie_id for row in rows])
        profile = build_profile(session, user_id)
        penalized = (
            catalog.mood_penalty_genres(session, user_id, query.mood)
            if query.mood is not None
            else set()
        )
        return _rank(rows, genres_by_movie, profile, penalized, query.limit)


def _rank(
    rows: list[catalog.Candidate],
    genres_by_movie: dict[int, list[str]],
    profile: PreferenceProfile,
    penalized: set[str],
    limit: int,
) -> list[MovieCard]:
    """Пересортировать кандидатов по профилю и вернуть карточки — ADR-049, ADR-050."""
    scored: list[tuple[float, int, float, int, int, catalog.Candidate]] = []
    for row in rows:
        movie_genres = genres_by_movie.get(row.movie_id, [])
        score = row.matched + sum(profile.genre_weights.get(name, 0.0) for name in movie_genres)
        penalty = sum(1 for name in movie_genres if name in penalized)
        score -= float(penalty)
        # Веса округлены до 3 знаков (ADR-013), поэтому равенство score —
        # настоящее равенство, а не расхождение сложения float на 1e-16:
        # иначе правило «фильм со штрафом ниже» перестаёт работать.
        scored.append(
            (
                round(score, 6),
                penalty,
                row.rating or 0.0,
                row.vote_count,
                row.movie_id,
                row,
            )
        )

    # При равенстве score: без штрафа выше, затем rating DESC, vote_count DESC,
    # id ASC — прежний SQL-порядок (ADR-049, ADR-050).
    scored.sort(key=lambda item: (-item[0], item[1], -item[2], -item[3], item[4]))

    return [
        catalog.card_from_candidate(row, genres_by_movie.get(row.movie_id, []))
        for *_rest, row in scored[:limit]
    ]


def get_movie_with_credits(movie_id: int) -> MovieDetails:
    """Карточка, первые 10 актёров и описание — data/130 §4.5."""
    movie_id = require_positive_int(movie_id, "movie_id")
    with db.translate_db_errors(), db.session_scope() as session:
        movie = catalog.movie_by_id(session, movie_id)
        if movie is None:
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")
        genres = catalog.genre_names_for_movies(session, [movie_id]).get(movie_id, [])
        card = catalog.card_from_movie(movie, genres)
        return MovieDetails(
            **card.model_dump(),
            actors=catalog.actors_for_movie(session, movie_id),
            overview=movie.overview,
        )


def search_movie(title: str, year: int | None = None) -> list[MovieSummary]:
    """Поиск по `title_norm`, не больше 5 результатов — data/130 §4.6."""
    title = require_str(title, "title", 100)
    if year is not None:
        year = require_int(year, "year", MIN_YEAR, MAX_YEAR)
    with db.translate_db_errors(), db.session_scope() as session:
        rows = catalog.search_by_title(session, normalize_text(title), year)
        return [MovieSummary(movie_id=row.id, title=row.title, year=row.year) for row in rows]


def get_catalog_size() -> int:
    """`SELECT COUNT(*) FROM movies` — data/130 §4.20."""
    with db.translate_db_errors(), db.session_scope() as session:
        return catalog.catalog_size(session)


def get_genres() -> list[str]:
    """`SELECT name FROM genres ORDER BY tmdb_id` — data/130 §4.21."""
    with db.translate_db_errors(), db.session_scope() as session:
        return catalog.genre_names(session)
