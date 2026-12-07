"""Справочник жанров: чтение и загрузка — data/130 §4.4, §7.1, §7.3."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from cinematch.data.clients.tmdb import GenreRef
from cinematch.data.models import Genre, normalize_text


def genre_names(session: Session) -> list[str]:
    """Названия жанров по возрастанию `tmdb_id` — data/130 §4.21."""
    return list(session.scalars(select(Genre.name).order_by(Genre.tmdb_id)))


def genre_ids_by_norm(session: Session, norms: Sequence[str]) -> dict[str, int]:
    """Сопоставить нормализованные названия жанров их `id` (data/130 §4.4, п. 4)."""
    if not norms:
        return {}
    rows = session.execute(
        select(Genre.name_norm, Genre.id).where(Genre.name_norm.in_(norms))
    ).all()
    return {name_norm: genre_id for name_norm, genre_id in rows}


def upsert_genres(session: Session, genres: Sequence[GenreRef]) -> None:
    """Загрузить справочник целиком: обновить существующие, добавить новые.

    Жанр, которого нет в TMDB, не удаляется: на него ссылаются фильмы
    (data/130 §9, п. 4). Одна транзакция — data/146 §2.
    """
    existing = {genre.tmdb_id: genre for genre in session.scalars(select(Genre))}
    for ref in genres:
        row = existing.get(ref.tmdb_id)
        if row is None:
            session.add(
                Genre(tmdb_id=ref.tmdb_id, name=ref.name, name_norm=normalize_text(ref.name))
            )
            continue
        row.name = ref.name
        row.name_norm = normalize_text(ref.name)
    session.flush()


def genre_ids_by_tmdb(session: Session) -> dict[int, int]:
    """Справочник `tmdb_id → genres.id` для перевода жанров фильма (§7.2)."""
    return dict(session.execute(select(Genre.tmdb_id, Genre.id)).all())
