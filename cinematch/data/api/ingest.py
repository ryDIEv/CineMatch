"""Загрузка каталога из TMDB — data/130 §4.19, §7; UC-9 (data/060).

Алгоритм — data/146 §2: запись `catalog_loads` (`running` или найденная при
`resume`), справочник жанров одной транзакцией, затем страницы: одна
транзакция на страницу, `last_page` фиксируется после коммита.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from dataclasses import dataclass

from cinematch.data import db
from cinematch.data.clients import tmdb as tmdb_client
from cinematch.data.clients.tmdb import IngestError, MovieRecord, TmdbClient
from cinematch.data.repositories import catalog, loads
from cinematch.overall.config import ENV_FILE, _parse_env_file
from cinematch.overall.errors import ServiceError
from cinematch.overall.logging import write_event

from . import runtime
from .params import MAX_YEAR, MIN_YEAR, invalid, require_int


@dataclass(slots=True)
class LoadRun:
    """Состояние одной загрузки: от `catalog_loads` до терминального статуса."""

    load_id: int
    start_page: int
    pages: int
    started: float
    progress_shown: bool = False


def ingest_movies(
    pages: int = 500,
    from_year: int = 1970,
    min_votes: int = 100,
    resume: bool = False,
) -> dict[str, object]:
    """Загрузка каталога из TMDB — data/130 §4.19, §7; UC-9 (data/060).

    Отчёт: `{load_id, status, pages_done, movies_upserted, movies_skipped,
    last_page, duration_s}` (§4.19). Прерывание `Ctrl+C` коммитит текущую
    страницу и даёт `partial`; 401 — `failed` и `IngestError`, исчерпанные
    повторы — `partial` и `IngestError` (§7.4–§7.5).
    """
    pages, from_year, min_votes = _ingest_arguments(pages, from_year, min_votes, resume)
    run, client = _start_run(pages, from_year, min_votes, resume)
    try:
        _load_genres(client)
        _load_pages(client, run, min_votes=min_votes, from_year=from_year)
    except KeyboardInterrupt:
        # Текущая порция уже закоммичена; прерывание не теряет страницу (§7.5, п. 3).
        result = _finish(run, "partial")
        raise IngestError(
            "interrupted",
            f"Загрузка прервана на странице {result['last_page']}.",
            report=result,
        ) from None
    except IngestError as error:
        status = "failed" if error.reason == "unauthorized" else "partial"
        raise IngestError(error.reason, error.message, report=_finish(run, status)) from error
    except ServiceError:
        # Ошибка базы: уже зафиксированные порции остаются (data/146 §2, п. 4).
        # Сбой записи статуса не должен скрыть исходную ошибку базы.
        with contextlib.suppress(ServiceError):
            _finish(run, "failed")
        raise
    finally:
        client.close()

    return _finish(run, "completed")


def _ingest_arguments(
    pages: int, from_year: int, min_votes: int, resume: bool
) -> tuple[int, int, int]:
    """Проверить аргументы загрузки — data/130 §4.19."""
    pages = require_int(pages, "pages", 1, 500)
    from_year = require_int(from_year, "from_year", MIN_YEAR, MAX_YEAR)
    min_votes = require_int(min_votes, "min_votes", 0, 100_000)
    if not isinstance(resume, bool):
        raise invalid("resume: ожидается логическое значение")
    return pages, from_year, min_votes


def _start_run(
    pages: int, from_year: int, min_votes: int, resume: bool
) -> tuple[LoadRun, TmdbClient]:
    """Открыть запись загрузки, клиента и событие старта — data/146 §2, шаг 1."""
    started = time.monotonic()
    api_key = _tmdb_api_key()
    params = loads.params_json(pages, from_year, min_votes)
    load_id, start_page, resumed = _begin_load(params, resume)
    write_event(
        "CatalogLoadStarted",
        payload={
            "load_id": load_id,
            "pages": pages,
            "from_year": from_year,
            "min_votes": min_votes,
            "resumed": resumed,
        },
    )
    run = LoadRun(load_id=load_id, start_page=start_page, pages=pages, started=started)
    client = TmdbClient(api_key, transport=runtime.TMDB_TRANSPORT, sleep=runtime.SLEEP)
    return run, client


def _tmdb_api_key() -> str:
    """Ключ `TMDB_API_KEY`: окружение важнее `.env` (config.md §1, п. 6).

    Пустое значение — остановка загрузки: `CONFIG_MISSING TMDB_API_KEY`,
    exit code 2 (data/110 §2).
    """
    raw = os.environ.get("TMDB_API_KEY", "").strip()
    if not raw:
        raw = _parse_env_file(ENV_FILE).get("TMDB_API_KEY", "").strip()
    if not raw:
        raise IngestError("unauthorized", "CONFIG_MISSING TMDB_API_KEY")
    return raw


def _begin_load(params: str, resume: bool) -> tuple[int, int, bool]:
    """Запись `catalog_loads`: новая или продолженная — data/146 §2, шаг 1."""
    with db.translate_db_errors(), db.session_scope() as session:
        load = loads.find_resumable(session, params) if resume else None
        if load is None:
            load = loads.create_load(session, params)
            return load.id, 1, False
        loads.mark_running(session, load)
        return load.id, load.last_page + 1, True


def _load_genres(client: TmdbClient) -> None:
    """Справочник жанров одной транзакцией — §7.1, §7.3."""
    genres = tmdb_client.normalize_genres(client.genre_list())
    with db.translate_db_errors(), db.session_scope() as session:
        catalog.upsert_genres(session, genres)


def _load_pages(client: TmdbClient, run: LoadRun, *, min_votes: int, from_year: int) -> None:
    """Страницы по порядку; пустая страница — конец каталога (data/146 §2)."""
    for page in range(run.start_page, run.pages + 1):
        items = client.discover_page(page, min_votes=min_votes, from_year=from_year)
        if not items:
            # Страницы кончились: это успех, а не ошибка (data/146 §2).
            return
        records, skipped = _collect_records(client, items)
        inserted, shown_upserted, shown_skipped = _save_page(run, page, records, skipped)
        write_event(
            "MoviesUpserted",
            payload={
                "load_id": run.load_id,
                "page": page,
                "movies": len(records),
                "inserted": inserted,
                "updated": len(records) - inserted,
            },
        )
        _print_progress(
            page=page,
            pages=run.pages,
            films=shown_upserted,
            skipped=shown_skipped,
            started=run.started,
        )
        run.progress_shown = True


def _collect_records(
    client: TmdbClient, items: list[dict[str, object]]
) -> tuple[list[MovieRecord], int]:
    """Страница `discover` → нормализованные фильмы; негодные считаются (§7.4)."""
    records: list[MovieRecord] = []
    skipped = 0
    for item in items:
        tmdb_id = item.get("id")
        if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int):
            skipped += 1
            continue
        details = client.movie_details(tmdb_id)
        if details is None:
            # 404 на детали — фильм пропускается (§7.4).
            skipped += 1
            continue
        record = tmdb_client.normalize_movie(item, details)
        if record is None:
            skipped += 1
            continue
        records.append(record)
    return records, skipped


def _save_page(
    run: LoadRun, page: int, records: list[MovieRecord], skipped: int
) -> tuple[int, int, int]:
    """Одна транзакция на страницу; `last_page` — после коммита (§7.3)."""
    with db.translate_db_errors(), db.session_scope() as session:
        genre_ids = catalog.genre_ids_by_tmdb(session)
        inserted = 0
        for record in records:
            _, created = catalog.upsert_movie(session, record, genre_ids)
            inserted += 1 if created else 0
        row = loads.by_id(session, run.load_id)
        assert row is not None
        loads.save_progress(
            session,
            row,
            last_page=page,
            upserted=len(records),
            skipped=skipped,
        )
        return inserted, row.movies_upserted, row.movies_skipped


def _finish(run: LoadRun, status: str) -> dict[str, object]:
    """Терминальный статус и отчёт §4.19; вызывается ровно один раз."""
    if run.progress_shown:
        _end_progress()
    duration_s = round(time.monotonic() - run.started, 1)
    with db.translate_db_errors(), db.session_scope() as session:
        row = loads.by_id(session, run.load_id)
        assert row is not None
        loads.finish(session, row, status)
        result: dict[str, object] = {
            "load_id": row.id,
            "status": status,
            "pages_done": max(row.last_page - run.start_page + 1, 0),
            "movies_upserted": row.movies_upserted,
            "movies_skipped": row.movies_skipped,
            "last_page": row.last_page,
            "duration_s": duration_s,
        }
    write_event(
        "CatalogLoadFinished",
        payload={
            "load_id": result["load_id"],
            "status": status,
            "pages_done": result["pages_done"],
            "movies_upserted": result["movies_upserted"],
            "movies_skipped": result["movies_skipped"],
            "last_page": result["last_page"],
            "duration_s": duration_s,
        },
    )
    return result


def _print_progress(*, page: int, pages: int, films: int, skipped: int, started: float) -> None:
    """Строка прогресса в stderr без переносов — data/110 §1.

    Печатается на каждой странице независимо от терминала: при перенаправлении
    вывода `\\r` — разделитель, а отчёт всё равно идёт в stdout.
    """
    elapsed = int(time.monotonic() - started)
    hours, rest = divmod(elapsed, 3600)
    minutes, seconds = divmod(rest, 60)
    stamp = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
    sys.stderr.write(f"\rpage {page}/{pages}  films {films}  skipped {skipped}  elapsed {stamp}")
    sys.stderr.flush()


def _end_progress() -> None:
    """Закрыть строку прогресса перед отчётом или ошибкой (data/110 §1)."""
    sys.stderr.write("\n")
    sys.stderr.flush()
