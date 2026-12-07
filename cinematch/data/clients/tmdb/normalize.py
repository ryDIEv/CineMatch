"""Нормализация ответа TMDB — data/130 §7.2."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .certification import age_rating
from .models import CastRef, GenreRef, MovieRecord
from .values import as_float, as_int, text


def normalize_genre(raw: Mapping[str, Any]) -> GenreRef | None:
    """Жанр справочника: без числового `id` или названия — пропуск."""
    tmdb_id = raw.get("id")
    name = raw.get("name")
    if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int):
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    return GenreRef(tmdb_id=tmdb_id, name=name.strip())


def normalize_cast(raw: Mapping[str, Any], *, billing_order: int = 0) -> CastRef | None:
    """Актёр `credits.cast`: нужен числовой `id` и имя.

    `billing_order` — индекс элемента в исходном массиве (data/120 §4):
    передаёт `normalize_movie`, а не сам ответ TMDB.
    """
    tmdb_id = raw.get("id")
    name = raw.get("name")
    if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int):
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    character = raw.get("character")
    return CastRef(
        tmdb_id=tmdb_id,
        name=name.strip(),
        character=character.strip() if isinstance(character, str) and character.strip() else None,
        billing_order=billing_order,
    )


def movie_title(item: Mapping[str, Any]) -> str:
    """`title`, затем `original_title`, затем «Без названия» — §7.2, contracts §2.1.

    Проверка «оба пусты» — в `normalize_movie`: такой фильм пропускается,
    поэтому «Без названия» здесь достижимо только для прямого вызова.
    """
    return text(item.get("title")) or text(item.get("original_title")) or "Без названия"


def movie_year(item: Mapping[str, Any]) -> int | None:
    """Первые 4 символа `release_date`; пустая или нечисловая дата — `None`."""
    date = text(item.get("release_date"))
    if date is None or len(date) < 4:
        return None
    head = date[:4]
    if not head.isdigit():
        return None
    return int(head)


def normalize_movie(
    item: Mapping[str, Any], details: Mapping[str, Any] | None
) -> MovieRecord | None:
    """Собрать `MovieRecord` из ответа `discover` и деталей фильма (§7.2).

    `None` — фильм без `id` или с пустыми `title` и `original_title`: такой
    фильм пропускается и считается в `movies_skipped` (§7.2, последний абзац).
    Фильм без жанров сохраняется — жанровый фильтр его просто не найдёт.
    """
    # §7.2: `movies.tmdb_id` — `id` из `discover`; фильм без него пропускается.
    tmdb_id = as_int(item.get("id"))
    if tmdb_id is None:
        return None
    if not (text(item.get("title")) or text(item.get("original_title"))):
        return None

    adult = bool(item.get("adult"))
    # §7.2: `vote_count` — из `discover`; детали нужны, если страница его не отдала.
    vote_count = as_int(item.get("vote_count"))
    if vote_count is None:
        vote_count = as_int((details or {}).get("vote_count")) or 0
    rating = as_float(item.get("vote_average"))
    if vote_count == 0:
        # §7.2: `0` при `vote_count = 0` — NULL.
        rating = None

    runtime = as_int((details or {}).get("runtime"))
    if runtime == 0:
        runtime = None

    return MovieRecord(
        tmdb_id=tmdb_id,
        title=movie_title(item),
        original_title=text(item.get("original_title")),
        year=movie_year(item),
        runtime=runtime,
        rating=rating,
        vote_count=vote_count,
        popularity=as_float(item.get("popularity")),
        age_rating=age_rating(details or {}, adult=adult),
        overview=text((details or {}).get("overview")),
        poster_path=text(item.get("poster_path")),
        adult=1 if adult else 0,
        genres=tuple(_movie_genres(details)),
        cast=tuple(_movie_cast(details)),
    )


def _movie_genres(details: Mapping[str, Any] | None) -> list[GenreRef]:
    """Жанры деталей без повторов (§7.2)."""
    genres: list[GenreRef] = []
    for raw in (details or {}).get("genres") or []:
        genre = normalize_genre(raw)
        if genre is not None and genre not in genres:
            genres.append(genre)
    return genres


def _movie_cast(details: Mapping[str, Any] | None) -> list[CastRef]:
    """Первые 10 актёров; повтор человека остаётся первым вхождением (§4)."""
    cast: list[CastRef] = []
    seen: set[int] = set()
    credits = (details or {}).get("credits") or {}
    for index, raw in enumerate(list(credits.get("cast") or [])[:10]):
        actor = normalize_cast(raw, billing_order=index)
        # Один человек в cast дважды — остаётся первое вхождение (data/120 §4);
        # `billing_order` — индекс именно в исходном массиве, поэтому он может
        # идти с пропуском (0, 2, …), но остаётся в границах 0…9.
        if actor is not None and actor.tmdb_id not in seen:
            seen.add(actor.tmdb_id)
            cast.append(actor)
    return cast


def normalize_genres(raw_genres: Iterable[Mapping[str, Any]]) -> list[GenreRef]:
    """Справочник жанров без повторов; негодные записи пропускаются."""
    result: list[GenreRef] = []
    seen: set[int] = set()
    for raw in raw_genres:
        genre = normalize_genre(raw)
        if genre is not None and genre.tmdb_id not in seen:
            seen.add(genre.tmdb_id)
            result.append(genre)
    return result
