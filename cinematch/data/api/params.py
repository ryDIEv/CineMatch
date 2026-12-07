"""Проверка параметров функций модуля данных — data/130 §4."""

from __future__ import annotations

from sqlalchemy.orm import Session

from cinematch.data.models import normalize_text
from cinematch.data.repositories import catalog
from cinematch.overall.errors import ErrorCode, ToolError

# Пределы параметров — data/130 §4.
MAX_GENRES = 5
MAX_GENRE_LEN = 40
MIN_YEAR = 1900
MAX_YEAR = 2030
MIN_RUNTIME = 30
MAX_RUNTIME_PARAM = 600
MAX_EXCLUDE_IDS = 50
MIN_LIMIT = 3
MAX_LIMIT = 30
DEFAULT_LIMIT = 15
MAX_CANDIDATES = 45

MOODS = {"calm", "cheerful", "sad", "tired", "tense", "other"}
MOOD_MATCHES = {"yes", "partly", "no"}
RATING_SOURCES = {"after_choice", "manual"}
USER_SOURCES = {"web"}


def invalid(message: str) -> ToolError:
    """`INVALID_PARAM` — параметр вне диапазона или неверного типа."""
    return ToolError(ErrorCode.INVALID_PARAM, message)


def require_int(value: object, name: str, low: int, high: int) -> int:
    """Целое в диапазоне `low…high` (bool не считается целым)."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise invalid(f"{name}: ожидается целое {low}…{high}")
    return value


def require_number(value: object, name: str, low: float, high: float) -> float:
    """Число в диапазоне `low…high` (bool не считается числом)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise invalid(f"{name}: ожидается число {low}…{high}")
    if not low <= value <= high:
        raise invalid(f"{name}: ожидается число {low}…{high}")
    return float(value)


def require_str(value: object, name: str, max_length: int) -> str:
    """Обрезанная непустая строка не длиннее `max_length`."""
    if not isinstance(value, str):
        raise invalid(f"{name}: ожидается строка")
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise invalid(f"{name}: ожидается строка 1…{max_length} символов")
    return trimmed


def require_positive_int(value: object, name: str) -> int:
    """Целое больше нуля — проверки `movie_id` и `choice_id` (data/130 §4.5–4.9)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise invalid(f"{name}: ожидается целое больше нуля")
    return value


def genre_norms(names: list[str] | None) -> list[str]:
    """Проверить список жанров и вернуть нормализованные названия (data/130 §4.4)."""
    if names is None:
        return []
    if not isinstance(names, list) or len(names) > MAX_GENRES:
        raise invalid(f"genres: ожидается до {MAX_GENRES} названий")
    norms: list[str] = []
    for name in names:
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_GENRE_LEN:
            raise invalid(f"genres: каждое название — строка 1…{MAX_GENRE_LEN} символов")
        norms.append(normalize_text(name))
    return norms


def resolve_genres(session: Session, norms: list[str]) -> list[int]:
    """Названия жанров → id; неизвестный жанр — `UNKNOWN_GENRE` (data/130 §4.4)."""
    if not norms:
        return []
    known = catalog.genre_names(session)
    by_norm = catalog.genre_ids_by_norm(session, norms)
    resolved: list[int] = []
    for norm in norms:
        genre_id = by_norm.get(norm)
        if genre_id is None:
            raise ToolError(
                ErrorCode.UNKNOWN_GENRE,
                f"Жанр «{norm}» отсутствует. Допустимые: " + ", ".join(known[:20]),
            )
        if genre_id not in resolved:
            resolved.append(genre_id)
    return resolved
