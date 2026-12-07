"""Запись порции каталога: фильм, жанры и актёры — data/130 §7.3."""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cinematch.data.clients.tmdb import CastRef, MovieRecord
from cinematch.data.db import utc_now
from cinematch.data.models import Movie, MovieCast, MovieGenre, Person, normalize_text
from cinematch.overall.logging import write_event


def upsert_movie(
    session: Session, record: MovieRecord, genre_ids: Mapping[int, int]
) -> tuple[Movie, bool]:
    """Upsert фильма по `tmdb_id`, замена жанров и актёров (§7.3, п. 4).

    `movies.id` не меняется, поэтому оценки и выборы переживают перезагрузку.
    Возвращает строку и признак «вставлен» для счётчика `inserted`.
    """
    movie = session.scalar(select(Movie).where(Movie.tmdb_id == record.tmdb_id))
    inserted = movie is None
    if movie is None:
        movie = _new_movie(record)
        session.add(movie)
        session.flush()
    else:
        _update_movie(movie, record)

    # Наборы заменяются целиком: удаление и вставка в той же транзакции.
    _replace_genres(session, movie, record, genre_ids)
    _replace_cast(session, movie, record)
    session.flush()
    return movie, inserted


def _new_movie(record: MovieRecord) -> Movie:
    """Новая строка `movies` из нормализованного фильма (§7.3)."""
    return Movie(
        tmdb_id=record.tmdb_id,
        title=record.title,
        title_norm=normalize_text(record.title),
        original_title=record.original_title,
        year=record.year,
        runtime=record.runtime,
        rating=record.rating,
        vote_count=record.vote_count,
        popularity=record.popularity,
        age_rating=record.age_rating,
        overview=record.overview,
        poster_path=record.poster_path,
        adult=record.adult,
        updated_at=utc_now(),
    )


def _update_movie(movie: Movie, record: MovieRecord) -> None:
    """Обновить поля существующего фильма; `movies.id` не меняется (§7.3)."""
    movie.title = record.title
    movie.title_norm = normalize_text(record.title)
    movie.original_title = record.original_title
    movie.year = record.year
    movie.runtime = record.runtime
    movie.rating = record.rating
    movie.vote_count = record.vote_count
    movie.popularity = record.popularity
    movie.age_rating = record.age_rating
    movie.overview = record.overview
    movie.poster_path = record.poster_path
    movie.adult = record.adult
    movie.updated_at = utc_now()


def _replace_genres(
    session: Session, movie: Movie, record: MovieRecord, genre_ids: Mapping[int, int]
) -> None:
    """Заменить набор жанров; неизвестный жанр пропускается с записью в журнал (§7.2)."""
    session.execute(delete(MovieGenre).where(MovieGenre.movie_id == movie.id))
    known: list[int] = []
    for ref in record.genres:
        genre_id = genre_ids.get(ref.tmdb_id)
        if genre_id is None:
            # §7.2: неизвестный жанр пропускается; факт пишется в журнал.
            # Запись ошибки — `event=error` с `code` и `layer` (data/140 §2, п. 6);
            # `stage` не передаётся: перечень этапов относится к диалогу.
            write_event(
                "error",
                payload={"code": "UNKNOWN_GENRE", "layer": "data"},
            )
            continue
        if genre_id not in known:
            known.append(genre_id)
            session.add(MovieGenre(movie_id=movie.id, genre_id=genre_id))


def _replace_cast(session: Session, movie: Movie, record: MovieRecord) -> None:
    """Заменить актёров; `billing_order` — индекс в исходном `credits.cast` (§4)."""
    session.execute(delete(MovieCast).where(MovieCast.movie_id == movie.id))
    for actor in record.cast:
        person = _upsert_person(session, actor)
        session.add(
            MovieCast(
                movie_id=movie.id,
                person_id=person.id,
                # Индекс элемента в исходном `credits.cast` (data/120 §4), а не
                # номер в уже отфильтрованном списке: пропуски допустимы.
                billing_order=actor.billing_order,
                character=actor.character,
            )
        )


def _upsert_person(session: Session, actor: CastRef) -> Person:
    """Человек по `tmdb_id`: обновить имя или добавить (data/120 §4)."""
    person = session.scalar(select(Person).where(Person.tmdb_id == actor.tmdb_id))
    if person is None:
        person = Person(tmdb_id=actor.tmdb_id, name=actor.name)
        session.add(person)
        session.flush()
    else:
        person.name = actor.name
    return person
