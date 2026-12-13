"""Клиент TMDB для проверки предложенных моделью фильмов — `search/movie` + `movie/{id}`.

Сеть нужна настоящая: ключ берётся из `.env` (`TMDB_API_KEY`). Ответы кэшируются
по паре «название, год», чтобы три повтора не тратили лимит запросов.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

import httpx

BASE_URL = "https://api.themoviedb.org/3"
LANGUAGE = "ru-RU"
TIMEOUT_S = 15
YEAR_TOLERANCE = 1


@dataclass(frozen=True, slots=True)
class TmdbFilm:
    """Результат проверки одного предложения модели."""

    found: bool
    movie_id: int | None = None
    title: str | None = None
    year: int | None = None
    runtime: int | None = None
    genres: tuple[str, ...] = ()


def _normalize(text: str) -> str:
    """Сравнение названий: регистр, ё и лишние пробелы не важны."""
    folded = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(folded.split())


def _year(release: str | None) -> int | None:
    if not release:
        return None
    try:
        return int(release[:4])
    except ValueError:
        return None


@dataclass
class TmdbClient:
    """Поиск фильма по названию и году с кэшем ответов."""

    api_key: str
    _cache: dict[tuple[str, int | None], TmdbFilm] = field(default_factory=dict)
    _http: httpx.Client = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._http = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {self.api_key}", "accept": "application/json"},
            timeout=TIMEOUT_S,
        )

    def find(self, title: str, year: int | None) -> TmdbFilm:
        """Найти фильм: точное название и год (±1), иначе первый результат поиска."""
        key = (_normalize(title), year)
        if key in self._cache:
            return self._cache[key]
        result = self._lookup(title, year)
        self._cache[key] = result
        return result

    def _lookup(self, title: str, year: int | None) -> TmdbFilm:
        params: dict[str, str | int] = {"query": title, "language": LANGUAGE}
        if year:
            params["year"] = year
        response = self._http.get("/search/movie", params=params)
        response.raise_for_status()
        results = response.json().get("results", [])
        if not results:
            return TmdbFilm(found=False)
        wanted = _normalize(title)
        best = next(
            (
                item
                for item in results
                if _normalize(item.get("title") or "") == wanted
                and year
                and abs((_year(item.get("release_date")) or 0) - year) <= YEAR_TOLERANCE
            ),
            results[0],
        )
        return self._details(int(best["id"]))

    def _details(self, movie_id: int) -> TmdbFilm:
        response = self._http.get(f"/movie/{movie_id}", params={"language": LANGUAGE})
        response.raise_for_status()
        payload = response.json()
        genres = tuple(str(item.get("name", "")).lower() for item in payload.get("genres", []))
        return TmdbFilm(
            found=True,
            movie_id=movie_id,
            title=payload.get("title"),
            year=_year(payload.get("release_date")),
            runtime=payload.get("runtime"),
            genres=genres,
        )
