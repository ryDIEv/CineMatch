"""Инструмент `find_movies`: подстановка полей, трасса и ослабление — 120 §2.1.

Модель передаёт только содержательные параметры, а `user_id`, `exclude_ids` и
`mood` подставляет код (ADR-008, ADR-050). `max_runtime` не ослабляется: при
заданном `available_minutes` действует он, иначе — ограничение из таблицы
настроения (120 §2, §2.1).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field

from cinematch.agents import trace as trace_builder
from cinematch.overall.contracts import MovieCard
from cinematch.overall.errors import ServiceError, ToolError

from .genres import GenreRules

# Ослабление критериев при пустой выдаче — 120 §2.1, ADR-054. Шагов не больше
# двух, порядок закрытый: сначала годовые рамки и рейтинг, затем пожелания по
# жанрам. `max_runtime` не ослабляется никогда.
WEAKEN_YEAR_RATING = "1"
WEAKEN_GENRES = "2"
WEAKEN_TEXT: dict[str, str] = {
    WEAKEN_YEAR_RATING: "без года и минимального рейтинга",
    WEAKEN_GENRES: "без пожеланий по жанрам",
}

type GenreWishes = Annotated[
    list[str] | None,
    Field(
        max_length=5,
        description=(
            "Желаемые жанры (genre_wishes), русские названия из справочника; "
            "достаточно совпадения с одним"
        ),
    ),
]
type GenreAvoid = Annotated[
    list[str] | None,
    Field(
        max_length=5,
        description="Запрещённые жанры (genre_avoid); фильм с любым из них не возвращается",
    ),
]
type YearFrom = Annotated[int | None, Field(ge=1900)]
type YearTo = Annotated[int | None, Field(le=2030)]
type MinRating = Annotated[float | None, Field(ge=0, le=10)]
type RuntimeLimit = Annotated[
    int | None, Field(ge=30, le=600, description="Максимальная длительность в минутах")
]
type ResultLimit = Annotated[int, Field(ge=3, le=30)]


class SearchTools(GenreRules):
    """Поиск фильмов и ослабление критериев — agents/130 §4.4, 120 §2.1."""

    def _search(
        self,
        *,
        genres: list[str] | None,
        exclude: list[str] | None,
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
        runtime: int | None,
        limit: int,
    ) -> list[MovieCard]:
        """Один запрос к модулю данных с уже подставленными служебными полями.

        Ошибки инструмента и сервиса не перехватываются: их обрабатывает
        `find_movies` — модель и пользователь получают разные ответы
        (contracts.md §6, п. 1).
        """
        return self.data.find_movies(
            user_id=self.user_id,
            genres=genres,
            exclude_genres=exclude,
            year_from=year_from,
            year_to=year_to,
            min_rating=min_rating,
            max_runtime=runtime,
            exclude_ids=list(self.state.shown_ids),
            mood=self.context.mood,
            limit=limit,
        )

    def _record_search(
        self,
        movies: list[MovieCard],
        *,
        genres: list[str] | None,
        exclude: list[str] | None,
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
        runtime: int | None,
        weakened: str | None,
    ) -> None:
        """Шаг «Поиск» трассы: критерии, с которыми шёл запрос, и результат.

        Ослабление видно и в параметрах действия, и в сводке — 120 §2.1.
        """
        summary = f"найдено {len(movies)} фильмов"
        if weakened is not None:
            summary += f", ослабление {weakened}"
        self.record(
            trace_builder.trace_entry(
                "find_movies",
                trace_builder.find_movies_action(
                    genres=genres,
                    exclude_genres=exclude,
                    year_from=year_from,
                    year_to=year_to,
                    min_rating=min_rating,
                    max_runtime=runtime,
                    weakened=weakened,
                ),
                summary,
            )
        )

    def _criteria(
        self,
        genres: list[str] | None,
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
    ) -> tuple[dict[str, Any], list[str]]:
        """Подготовить содержательные параметры поиска и неизвестные жанры."""
        wished, unknown = self._canonical_genres(genres)
        params: dict[str, Any] = {
            "genres": wished or None,
            "year_from": year_from,
            "year_to": year_to,
            "min_rating": min_rating,
        }
        return params, unknown

    def _run_search(
        self,
        params: dict[str, Any],
        *,
        exclude: list[str] | None,
        runtime: int | None,
        limit: int,
    ) -> list[MovieCard] | dict[str, Any]:
        """Первый запрос хода: карточки, ошибка модели или `ServiceError`."""
        try:
            movies = self._search(**params, exclude=exclude, runtime=runtime, limit=limit)
        except ToolError as error:
            return self._error(error)
        except ServiceError:
            # CATALOG_EMPTY и DATA_UNAVAILABLE получает пользователь: их
            # обрабатывает оркестратор (contracts.md §6).
            raise
        self._remember_excluded(exclude)
        self._record_search(movies, **params, exclude=exclude, runtime=runtime, weakened=None)
        return movies

    @staticmethod
    def _cache_key(
        params: dict[str, Any],
        exclude: list[str] | None,
        runtime: int | None,
        limit: int,
    ) -> tuple[Any, ...]:
        """Ключ повтора: содержательные критерии и фактически ушедшие запреты."""
        return (
            tuple(params["genres"] or ()),
            params["year_from"],
            params["year_to"],
            params["min_rating"],
            tuple(exclude or ()),
            runtime,
            limit,
        )

    def _repeat(self, previous: list[MovieCard] | dict[str, Any]) -> list[MovieCard] | dict:
        """Прежний результат с пометкой о повторе — без нового шага трассы."""
        note = "Уже искали с этими критериями, результат тот же."
        if isinstance(previous, dict):
            if "error" in previous:
                return previous
            result = dict(previous)
            result["note"] = f"{result.get('note', '')} {note}".strip()
            return result
        return {
            "movies": [card.model_dump(mode="json") for card in previous],
            "note": note,
        }

    def find_movies(
        self,
        genres: GenreWishes = None,
        exclude_genres: GenreAvoid = None,
        year_from: YearFrom = None,
        year_to: YearTo = None,
        min_rating: MinRating = None,
        max_runtime: RuntimeLimit = None,
        limit: ResultLimit = 15,
    ) -> list[MovieCard] | dict[str, Any]:
        """Найти фильмы по критериям.

        Жанры объединяются по ИЛИ, выше идут фильмы с большим числом
        совпавших жанров, затем по рейтингу. Порядок учитывает вкус
        пользователя: фильмы его любимых жанров идут выше. Уже показанные в
        сессии и оценённые пользователем исключаются автоматически. Все
        параметры необязательные.

        Если поиск ничего не нашёл, код сам ослабляет критерии по 120 §2.1 (не
        больше двух шагов) и возвращает `{"movies": [...], "note": "..."}`:
        `note` говорит модели, какой шаг применён, чтобы она назвала изменение
        честно. Повтор с теми же аргументами возвращает прежний результат с
        пометкой «уже искали» и в модуль данных не идёт. `max_runtime` не
        ослабляется (ADR-054).
        """
        self.notify("find_movies")
        with self._search_lock:
            return self._find_movies(
                genres,
                exclude_genres,
                year_from,
                year_to,
                min_rating,
                max_runtime,
                limit,
            )

    def _find_movies(
        self,
        genres: list[str] | None,
        exclude_genres: list[str] | None,
        year_from: int | None,
        year_to: int | None,
        min_rating: float | None,
        max_runtime: int | None,
        limit: int,
    ) -> list[MovieCard] | dict[str, Any]:
        """Тело поиска под блокировкой: кэш, ослабление и ответ модели."""
        exclude = self._exclude_genres(exclude_genres)
        runtime = self._effective_runtime(max_runtime)
        params, unknown = self._criteria(genres, year_from, year_to, min_rating)
        key = self._cache_key(params, exclude, runtime, limit)
        cached = self.cached_result("find_movies", key)
        if cached is not None:
            return self._repeat(cached)
        if genres and not params["genres"]:
            # В запросе не осталось ни одного жанра справочника: искать «всё
            # подряд» нельзя — модель получила бы не то, что просил человек.
            answer = self._answer([], weakened=None, unknown=unknown)
            self.remember_result("find_movies", key, answer)
            return answer

        movies = self._run_search(params, exclude=exclude, runtime=runtime, limit=limit)
        if isinstance(movies, dict):
            self.remember_result("find_movies", key, movies)
            return movies

        weakened: str | None = None
        if not movies:
            movies, weakened = self._weaken(params, exclude=exclude, runtime=runtime, limit=limit)
        answer = self._answer(movies, weakened, unknown)
        self.remember_result("find_movies", key, answer)
        return answer

    def _answer(
        self,
        movies: list[MovieCard],
        weakened: str | None,
        unknown: list[str] | None = None,
    ) -> list[MovieCard] | dict:
        """Запомнить карточки хода и собрать ответ модели — 120 §2.1, contracts §5.

        `note` объединяет две ситуации: жанр не найден в справочнике и критерии
        ослаблены кодом. Модель обязана назвать изменение честно, поэтому
        пометка не теряется ни в одном из случаев.
        """
        self.turn_state.found.update((card.movie_id, card) for card in movies)
        self.turn_state.best_found = max(self.turn_state.best_found, len(movies))
        notes: list[str] = []
        if unknown:
            notes.append(self._unknown_note(unknown))
        if weakened is not None:
            notes.append(
                f"Критерии ослаблены шагом {weakened} ({WEAKEN_TEXT[weakened]}): "
                f"найдено {len(movies)} фильмов. Скажите, что именно изменили."
            )
        if not notes:
            return movies
        return {
            "movies": [card.model_dump(mode="json") for card in movies],
            "note": " ".join(notes),
        }

    def _unknown_note(self, unknown: list[str]) -> str:
        """Пометка о жанрах, которых нет в справочнике — 125 §2, ADR-051."""
        names = ", ".join(f"«{name}»" for name in unknown)
        word = "жанр" if len(unknown) == 1 else "жанры"
        verb = "не найден" if len(unknown) == 1 else "не найдены"
        return f"{word} {names} {verb} в справочнике, доступны: " + ", ".join(self._genres) + "."

    def _weaken(
        self,
        params: dict[str, Any],
        *,
        exclude: list[str] | None,
        runtime: int | None,
        limit: int,
    ) -> tuple[list[MovieCard], str | None]:
        """Ослабить критерии по 120 §2.1: не больше двух шагов, по порядку.

        Шаг 1 — убрать годы и `min_rating`, шаг 2 — убрать пожелания по жанрам;
        запреты пользователя и `max_runtime` остаются. Каждая попытка даёт шаг
        «Поиск» в трассе. Возвращается выдача и номер шага, который её дал;
        `None` — не помог ни один.
        """
        steps: list[tuple[str, dict[str, Any]]] = []
        if (
            params["year_from"] is not None
            or params["year_to"] is not None
            or params["min_rating"] is not None
        ):
            steps.append(
                (WEAKEN_YEAR_RATING, {"year_from": None, "year_to": None, "min_rating": None})
            )
        if params["genres"]:
            steps.append((WEAKEN_GENRES, {"genres": None}))

        current = dict(params)
        movies: list[MovieCard] = []
        for step, change in steps:
            current.update(change)
            movies = self._search(**current, exclude=exclude, runtime=runtime, limit=limit)
            self._record_search(movies, **current, exclude=exclude, runtime=runtime, weakened=step)
            if movies:
                return movies, step
        return movies, None
