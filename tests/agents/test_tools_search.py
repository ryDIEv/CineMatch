"""Поиск, ошибки и ослабление критериев — agents/120 §2.1, ADR-054."""

from __future__ import annotations

import pytest

from cinematch.overall.contracts import EveningContext
from cinematch.overall.errors import ErrorCode, ServiceError
from tests.agents.tools_support import _registry
from tests.fakes.fake_data import fake_user_with_ratings


def test_drama_from_second_search_passes_validation() -> None:
    """Фильм с «Драмой» из второй выдачи не отклоняется — пересечение запретов."""
    from cinematch.agents.guardrails import validate_output
    from cinematch.overall.contracts import AgentOutput, MovieCard

    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(genre_avoid=["Ужасы"])

    registry.find_movies(genres=["Драма"], exclude_genres=["Драма"])
    registry.find_movies(genres=["Драма"])

    card = MovieCard(
        movie_id=3,
        tmdb_id=103,
        title="Северный свет",
        year=2011,
        runtime=110,
        rating=7.2,
        vote_count=500,
        genres=["Драма"],
    )
    output = AgentOutput(
        kind="recommendations",
        text="Вот что подошло.",
        movie_ids=[3],
        reasons=["Вы просили драму."],
    )

    assert (
        validate_output(output, found=[card], excluded_genres=registry.turn_state.excluded_genres)
        == []
    )


def test_unknown_genre_is_reported_to_model_as_note() -> None:
    """Неизвестный жанр не уходит в данные: модель получает пометку (125 §2)."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    result = registry.find_movies(genres=["Несуществующий жанр"])

    assert isinstance(result, dict)
    assert result["movies"] == []
    assert "не найден в справочнике" in result["note"]
    assert "error" not in result, "UNKNOWN_GENRE больше не возвращается"
    assert registry.turn_state.found == {}
    assert data.calls_of("find_movies") == []


def test_catalog_empty_reaches_user_not_model() -> None:
    """`CATALOG_EMPTY` — ошибка пользователя, её обрабатывает оркестратор (§6)."""
    data = fake_user_with_ratings()

    def empty(**_: object) -> list:
        raise ServiceError(ErrorCode.CATALOG_EMPTY)

    data.find_movies = empty  # type: ignore[method-assign]
    registry = _registry(data)

    with pytest.raises(ServiceError) as error:
        registry.find_movies(genres=["Драма"])

    assert error.value.code is ErrorCode.CATALOG_EMPTY


def test_find_movies_collects_cards_for_validation() -> None:
    """Проверка ответа видит карточки всех поисков хода (contracts §5, п. 5)."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    first = registry.find_movies(genres=["Драма"], max_runtime=95)
    registry.find_movies(genres=["Комедия"])

    assert {card.movie_id for card in first} <= set(registry.turn_state.found)
    assert registry.turn_state.best_found >= len(first)


# --- Ослабление критериев: 120 §2.1, ADR-054 --------------------------------


def test_empty_search_weakens_years_first() -> None:
    """Пустая выдача — код убирает годы и рейтинг и ищет снова (шаг 1)."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    result = registry.find_movies(genres=["Ужасы"], year_from=2030, min_rating=9)

    assert isinstance(result, dict) and "error" not in result
    assert result["note"].startswith("Критерии ослаблены шагом 1")
    movies = result["movies"]
    assert movies, "после ослабления фильмы нашлись"
    second = data.calls_of("find_movies")[-1].arguments
    assert second["year_from"] is None and second["year_to"] is None
    assert second["min_rating"] is None
    assert second["genres"] == ["Ужасы"], "пожелания по жанрам на шаге 1 остаются"


def test_weakening_keeps_max_runtime() -> None:
    """`max_runtime` не ослабляется никогда — 120 §2.1."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    registry.find_movies(genres=["Ужасы"], year_from=2030, max_runtime=90)

    assert data.calls_of("find_movies")[-1].arguments["max_runtime"] == 90


def test_weakening_is_visible_in_trace() -> None:
    """Шаг «Поиск» показывает новые параметры и результат ослабления."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    registry.find_movies(genres=["Ужасы"], year_from=2030)

    searches = [entry for entry in registry.trace if entry.step == "Поиск"]
    assert len(searches) == 2, "первый пустой поиск и повторный"
    assert "ослабление 1" in searches[-1].action
    assert searches[-1].summary.startswith("найдено ")
    assert "ослабление 1" in searches[-1].summary
    assert "найдено 0 фильмов" in searches[0].summary


def test_two_weakenings_at_most() -> None:
    """Больше двух ослаблений не бывает: три запроса и пустой ответ — 120 §2.1."""
    data = fake_user_with_ratings()
    calls: list[dict[str, object]] = []

    def empty(**arguments: object) -> list:
        calls.append(dict(arguments))
        return []

    data.find_movies = empty  # type: ignore[method-assign]
    registry = _registry(data)

    result = registry.find_movies(genres=["Драма"], year_from=2000, min_rating=9)

    assert result == []
    assert len(calls) == 3, "исходный поиск и два шага ослабления"
    assert calls[1]["year_from"] is None and calls[1]["min_rating"] is None
    assert calls[2]["genres"] is None, "шаг 2 убирает пожелания по жанрам"
    assert calls[2]["max_runtime"] is None


def test_no_weakening_without_criteria_to_drop() -> None:
    """Нечего ослаблять — одного запроса достаточно, ответ пустой список."""
    data = fake_user_with_ratings()
    calls: list[dict[str, object]] = []

    def empty(**arguments: object) -> list:
        calls.append(dict(arguments))
        return []

    data.find_movies = empty  # type: ignore[method-assign]
    registry = _registry(data)

    result = registry.find_movies()

    assert result == []
    assert len(calls) == 1
    assert len([entry for entry in registry.trace if entry.step == "Поиск"]) == 1
