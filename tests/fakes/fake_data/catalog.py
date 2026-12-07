"""Подбор и каталог — data/130 §4.4–4.6, 4.19–4.21."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from cinematch.data.schemas import (
    MovieDetails,
    MovieSummary,
)
from cinematch.overall.contracts import Mood, MovieCard
from cinematch.overall.errors import ErrorCode, ServiceError, ToolError

from .base import (
    MOODS,
    FakeDataModuleBase,
    _invalid,
    _journal,
    _normalize,
    _require_int,
    _require_number,
    _require_positive_int,
    _require_str,
)


@dataclass(frozen=True, slots=True)
class FindArguments:
    """Проверенные параметры подборки заглушки — data/130 §4.4."""

    genre_norms: list[str]
    exclude_norms: list[str]
    year_from: int | None
    year_to: int | None
    min_rating: float | None
    max_runtime: int | None
    exclude_ids: list[int]
    limit: int


class CatalogMixin(FakeDataModuleBase):
    """Подбор, карточки, поиск и отчёт загрузки в памяти."""

    @_journal
    def find_movies(
        self,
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
        limit: int = 15,
    ) -> list[MovieCard]:
        """Кандидаты подборки: фильтры data/130 §4.4, порядок `rating`, затем `id`.

        Пересортировки по профилю и штрафа за настроение нет — это логика
        модуля данных (ADR-049, ADR-050); `mood` только фиксируется в журнале.
        """
        return self._find(
            user_id=user_id,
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

    def _find(
        self,
        *,
        user_id: str,
        genres: list[str] | None,
        exclude_genres: list[str] | None,
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
        max_runtime: int | None,
        exclude_ids: list[int] | None,
        mood: Mood | None,
        limit: int,
    ) -> list[MovieCard]:
        """Фильтры и порядок подборки — data/130 §4.4."""
        args = self._find_arguments(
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

        self._resolve_genres(args.genre_norms)
        self._resolve_genres(args.exclude_norms)
        if not self.movies:
            raise ServiceError(ErrorCode.CATALOG_EMPTY)

        result = self._filter_cards(
            user_id=user_id,
            genre_norms=args.genre_norms,
            exclude_norms=args.exclude_norms,
            year_from=args.year_from,
            year_to=args.year_to,
            min_rating=args.min_rating,
            max_runtime=args.max_runtime,
            exclude_ids=args.exclude_ids,
        )
        result.sort(key=lambda card: (-(card.rating or 0.0), card.movie_id))
        # Копии: вызывающий не может испортить каталог заглушки.
        return [card.model_copy() for card in result[: args.limit]]

    def _find_arguments(
        self,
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
    ) -> FindArguments:
        """Проверить параметры подборки — data/130 §4.4."""
        genre_norms = self._genre_norms(genres)
        exclude_norms = self._genre_norms(exclude_genres)
        if year_from is not None:
            year_from = _require_int(year_from, "year_from", 1900, 2030)
        if year_to is not None:
            year_to = _require_int(year_to, "year_to", 1900, 2030)
        if year_from is not None and year_to is not None and year_from > year_to:
            raise _invalid("year_from: должен быть не больше year_to")
        if min_rating is not None:
            min_rating = _require_number(min_rating, "min_rating", 0, 10)
        if max_runtime is not None:
            max_runtime = _require_int(max_runtime, "max_runtime", 30, 600)
        if exclude_ids is None:
            exclude_ids = []
        if not isinstance(exclude_ids, list) or len(exclude_ids) > 50:
            raise _invalid("exclude_ids: ожидается до 50 целых")
        if any(isinstance(item, bool) or not isinstance(item, int) for item in exclude_ids):
            raise _invalid("exclude_ids: ожидаются целые идентификаторы")
        if mood is not None and mood not in MOODS:
            raise _invalid("mood: недопустимое значение")
        limit = _require_int(limit, "limit", 3, 30)
        return FindArguments(
            genre_norms=genre_norms,
            exclude_norms=exclude_norms,
            year_from=year_from,
            year_to=year_to,
            min_rating=min_rating,
            max_runtime=max_runtime,
            exclude_ids=exclude_ids,
            limit=limit,
        )

    def _filter_cards(
        self,
        *,
        user_id: str,
        genre_norms: list[str],
        exclude_norms: list[str],
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
        max_runtime: int | None,
        exclude_ids: list[int],
    ) -> list[MovieCard]:
        """Фильтры подборки: оценки, жанры, годы, длительность — data/130 §4.4."""
        rated = self._rated_ids(user_id)
        excluded = set(exclude_ids)
        result: list[MovieCard] = []
        for card in self.movies:
            if card.movie_id in rated or card.movie_id in excluded:
                continue
            card_genres = {_normalize(name) for name in card.genres}
            if genre_norms and not card_genres.intersection(genre_norms):
                continue
            if exclude_norms and card_genres.intersection(exclude_norms):
                continue
            if max_runtime is not None and (card.runtime is None or card.runtime > max_runtime):
                continue
            if year_from is not None and (card.year is None or card.year < year_from):
                continue
            if year_to is not None and (card.year is None or card.year > year_to):
                continue
            if min_rating is not None and (card.rating is None or card.rating < min_rating):
                continue
            result.append(card)
        return result

    @_journal
    def get_movie_with_credits(self, movie_id: int) -> MovieDetails:
        """Карточка, первые 10 актёров и описание — data/130 §4.5."""
        movie_id = _require_positive_int(movie_id, "movie_id")
        card = self._card_by_id(movie_id)
        if card is None:
            raise ToolError(ErrorCode.NOT_FOUND, "Фильм не найден.")
        item = self._details.get(movie_id, {})
        return MovieDetails(
            **card.model_dump(),
            actors=list(item.get("actors", []))[:10],
            overview=item.get("overview"),
        )

    @_journal
    def search_movie(self, title: str, year: int | None = None) -> list[MovieSummary]:
        """Поиск по нормализованному названию, не больше 5 результатов (§4.6)."""
        title = _require_str(title, "title", 100)
        if year is not None:
            year = _require_int(year, "year", 1900, 2030)
        query = _normalize(title)

        found: list[tuple[int, int, MovieCard]] = []
        for card in self.movies:
            if year is not None and card.year != year:
                continue
            name = _normalize(card.title)
            if query == name:
                rank = 0
            elif name.startswith(query):
                rank = 1
            elif query in name:
                rank = 2
            else:
                continue
            found.append((rank, -card.vote_count, card))

        found.sort(key=lambda item: (item[0], item[1], item[2].movie_id))
        return [
            MovieSummary(movie_id=card.movie_id, title=card.title, year=card.year)
            for _rank, _votes, card in found[:5]
        ]

    @_journal
    def ingest_movies(
        self, pages: int = 500, from_year: int = 1970, min_votes: int = 100, resume: bool = False
    ) -> dict[str, object]:
        """Отчёт загрузки каталога без сети — data/130 §4.19.

        Заглушка каталог не меняет: тесты агента проверяют диалог, а загрузку
        проверяет TS-DB. Возвращается отчёт той же формы.
        """
        pages = _require_int(pages, "pages", 1, 500)
        _require_int(from_year, "from_year", 1900, 2030)
        _require_int(min_votes, "min_votes", 0, 100_000)
        if not isinstance(resume, bool):
            raise _invalid("resume: ожидается логическое значение")
        load_id = self._next_load_id
        self._next_load_id += 1
        return {
            "load_id": load_id,
            "status": "completed",
            "pages_done": pages,
            "movies_upserted": 0,
            "movies_skipped": 0,
            "last_page": pages,
            "duration_s": 0.0,
        }

    @_journal
    def get_catalog_size(self) -> int:
        """`COUNT(*)` каталога — data/130 §4.20."""
        return len(self.movies)

    @_journal
    def get_genres(self) -> list[str]:
        """Названия жанров справочника — data/130 §4.21."""
        return list(self._genres)

    @staticmethod
    def _genre_norms(names: list[str] | None) -> list[str]:
        """Проверить и нормализовать до 5 названий (data/130 §4.4)."""
        if names is None:
            return []
        if not isinstance(names, list) or len(names) > 5:
            raise _invalid("genres: ожидается до 5 названий")
        norms: list[str] = []
        for name in names:
            if not isinstance(name, str) or not name.strip() or len(name) > 40:
                raise _invalid("genres: каждое название — строка 1…40 символов")
            norms.append(_normalize(name))
        return norms

    def _resolve_genres(self, norms: Sequence[str]) -> None:
        """Неизвестное название — `UNKNOWN_GENRE` со списком допустимых."""
        known = {_normalize(name) for name in self._genres}
        for norm in norms:
            if norm not in known:
                raise ToolError(
                    ErrorCode.UNKNOWN_GENRE,
                    f"Жанр «{norm}» отсутствует. Допустимые: " + ", ".join(self._genres[:20]),
                )
