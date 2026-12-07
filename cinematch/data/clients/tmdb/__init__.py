"""Клиент TMDB: запросы, темп, повторы, нормализация — data/130 §7.

Запросы (§7.1): справочник жанров, страница `discover`, детали фильма с
`append_to_response=credits,release_dates`. Все запросы синхронные (ADR-047),
`language=ru-RU` и `Accept: application/json`.

Клиент не знает о базе: он отдаёт нормализованные `MovieRecord`, `GenreRef`,
`CastRef`; запись выполняет репозиторий каталога (data/150 §1, п. 6).

Пакет разбит по ответственности: `transport.py` — HTTP, темп и повторы,
`normalize.py` — разбор ответа, `certification.py` — возрастная маркировка
(ADR-018), `models.py` — типы записей. Имена прежнего модуля `clients/tmdb`
сохранены.
"""

from __future__ import annotations

from .certification import (
    AGE_RATINGS,
    CERTIFICATION_TYPES,
    US_CERTIFICATIONS,
    age_rating,
    normalize_russian_certification,
)
from .models import CastRef, GenreRef, IngestError, MovieRecord
from .normalize import (
    movie_title,
    movie_year,
    normalize_cast,
    normalize_genre,
    normalize_genres,
    normalize_movie,
)
from .transport import (
    BACKOFF_S,
    BASE_URL,
    LANGUAGE,
    MAX_ATTEMPTS,
    MIN_INTERVAL_S,
    REQUEST_TIMEOUT_S,
    TmdbClient,
)

__all__ = [
    "AGE_RATINGS",
    "BACKOFF_S",
    "BASE_URL",
    "CERTIFICATION_TYPES",
    "LANGUAGE",
    "MAX_ATTEMPTS",
    "MIN_INTERVAL_S",
    "REQUEST_TIMEOUT_S",
    "US_CERTIFICATIONS",
    "CastRef",
    "GenreRef",
    "IngestError",
    "MovieRecord",
    "TmdbClient",
    "age_rating",
    "movie_title",
    "movie_year",
    "normalize_cast",
    "normalize_genre",
    "normalize_genres",
    "normalize_movie",
    "normalize_russian_certification",
]
