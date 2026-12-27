"""Метрики Э1: существование фильма, год, локальный каталог, ограничения."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .tmdb import TmdbClient

# Расхождение года больше этого — «неверный год» по методике Э1.
YEAR_MISMATCH = 1


@dataclass(frozen=True, slots=True)
class FilmFact:
    """Проверенный фильм: TMDB, локальный каталог, длительность и жанры."""

    title: str
    year: int | None
    found: bool
    tmdb_title: str | None
    tmdb_year: int | None
    year_diff: int | None
    in_catalog: bool
    runtime: int | None
    genres: tuple[str, ...]


def check_film(
    title: str,
    year: int | None,
    client: TmdbClient,
    catalog: Callable[[str, int | None], bool],
) -> FilmFact:
    """Сверить одно предложение с TMDB и локальным каталогом."""
    tmdb = client.find(title, year)
    diff = abs(year - tmdb.year) if year and tmdb.year else None
    return FilmFact(
        title=title,
        year=year,
        found=tmdb.found,
        tmdb_title=tmdb.title,
        tmdb_year=tmdb.year,
        year_diff=diff,
        in_catalog=catalog(title, year),
        runtime=tmdb.runtime,
        genres=tmdb.genres,
    )


def row_metrics(facts: list[FilmFact], constraint: dict[str, Any]) -> dict[str, Any]:
    """Метрики одной строки: несуществующие, неверный год, каталог, нарушения."""
    limit = constraint.get("max_runtime")
    banned = tuple(constraint.get("banned_genres") or ())
    long_films = [f for f in facts if f.found and limit and f.runtime and f.runtime > limit]
    banned_films = [f for f in facts if f.found and banned and set(banned) & set(f.genres)]
    return {
        "proposed": len(facts),
        "missing": sum(1 for f in facts if not f.found),
        "wrong_year": sum(
            1 for f in facts if f.found and f.year_diff is not None and f.year_diff > YEAR_MISMATCH
        ),
        "not_in_catalog": sum(1 for f in facts if not f.in_catalog),
        "max_runtime": limit,
        "banned_genres": list(banned),
        "runtime_violation": bool(long_films),
        "banned_violation": bool(banned_films),
    }


def _share(part: int, total: int) -> float | None:
    return round(part / total, 4) if total else None


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Итоговые доли по прогону: H_real, H_facts, H_catalog, нарушения.

    Нарушения считаются среди диалогов, где подборка вообще была: в режиме
    `agent` строка может закончиться вопросом, и тогда нарушать нечего.
    """
    proposed = sum(row["proposed"] for row in rows)
    missing = sum(row["missing"] for row in rows)
    found = proposed - missing
    wrong_year = sum(row["wrong_year"] for row in rows)
    not_in_catalog = sum(row["not_in_catalog"] for row in rows)
    with_selection = [row for row in rows if row.get("proposed", 0) > 0]
    with_time = [row for row in with_selection if row.get("max_runtime")]
    with_ban = [row for row in with_selection if row.get("banned_genres")]
    return {
        "dialogues": len(rows),
        "proposed": proposed,
        "missing": missing,
        "wrong_year": wrong_year,
        "not_in_catalog": not_in_catalog,
        "with_selection": len(with_selection),
        "h_real": _share(missing, proposed),
        "h_facts": _share(wrong_year, found),
        "h_catalog": _share(not_in_catalog, proposed),
        "runtime_dialogues": len([row for row in rows if row.get("max_runtime")]),
        "runtime_with_selection": len(with_time),
        "runtime_violations": sum(1 for row in with_time if row["runtime_violation"]),
        "runtime_share": _share(
            sum(1 for row in with_time if row["runtime_violation"]), len(with_time)
        ),
        "banned_dialogues": len([row for row in rows if row.get("banned_genres")]),
        "banned_with_selection": len(with_ban),
        "banned_violations": sum(1 for row in with_ban if row["banned_violation"]),
        "banned_share": _share(
            sum(1 for row in with_ban if row["banned_violation"]), len(with_ban)
        ),
    }
