"""Типы клиента TMDB: ошибка загрузки и нормализованные записи — data/130 §7."""

from __future__ import annotations

from dataclasses import dataclass


class IngestError(Exception):
    """Остановка загрузки; видит только сопровождающий — data/130 §6.

    `reason = "unauthorized"` — ответ 401 или нет `TMDB_API_KEY` (exit code 2);
    `reason = "unavailable"` — TMDB не ответил после пяти попыток (exit code 4).
    `report` заполняет `ingest_movies`, чтобы скрипт напечатал отчёт и при отказе.
    """

    def __init__(
        self,
        reason: str,
        message: str,
        *,
        report: dict[str, object] | None = None,
    ) -> None:
        self.reason = reason
        self.message = message
        self.report = report
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class GenreRef:
    """Жанр из ответа TMDB: `id` и русское название (data/130 §7.1)."""

    tmdb_id: int
    name: str


@dataclass(frozen=True, slots=True)
class CastRef:
    """Актёр из `credits.cast`: `billing_order` — его индекс в массиве (data/120 §4)."""

    tmdb_id: int
    name: str
    character: str | None
    billing_order: int = 0


@dataclass(frozen=True, slots=True)
class MovieRecord:
    """Фильм после нормализации §7.2 — вход репозитория каталога."""

    tmdb_id: int
    title: str
    original_title: str | None
    year: int | None
    runtime: int | None
    rating: float | None
    vote_count: int
    popularity: float | None
    age_rating: str | None
    overview: str | None
    poster_path: str | None
    adult: int
    genres: tuple[GenreRef, ...]
    cast: tuple[CastRef, ...]
