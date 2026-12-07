"""Запись выбора, оценки и трасса — agents/130 §4.7–4.9, contracts §2.7."""

from __future__ import annotations

import pytest

from cinematch.agents.tools import (
    PROFILE_BAN_THRESHOLD,
)
from cinematch.overall.contracts import EveningContext, PendingChoice, SessionState
from cinematch.overall.errors import ErrorCode, ToolError
from tests.agents.tools_support import _registry
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


def test_save_choice_rejects_movie_outside_last_selection() -> None:
    """`save_choice` принимает только фильм последней подборки (130 §4, п. 4)."""
    data = fake_user_with_ratings()
    data.set_last_shown(DEFAULT_USER_ID, [1, 2, 3])
    registry = _registry(data, state=SessionState(stage="dialog", last_shown_ids=[1, 2, 3]))

    result = registry.save_choice(9)

    assert result["error"]["code"] == ErrorCode.NOT_FOUND
    assert data.calls_of("save_choice") == []


def test_save_choice_passes_mood_and_sets_pending() -> None:
    """Выбор сохраняет настроение и становится `pending` (ADR-050, 130 §4)."""
    data = fake_user_with_ratings()
    data.set_last_shown(DEFAULT_USER_ID, [1, 2, 3])
    registry = _registry(data, state=SessionState(stage="dialog", last_shown_ids=[1, 2, 3]))
    registry.context = EveningContext(mood="calm")

    result = registry.save_choice(2)

    assert result["choice_id"] == 1
    assert data.last_call("save_choice").arguments["mood"] == "calm"
    assert registry.pending == PendingChoice(choice_id=1, movie_id=2)


def test_save_rating_source_is_after_choice_for_pending() -> None:
    """`source` подставляет код: после выбора — `after_choice` (130 §4, п. 6)."""
    data = fake_user_with_ratings()
    registry = _registry(
        data,
        state=SessionState(stage="dialog", pending=PendingChoice(choice_id=7, movie_id=2)),
    )
    data._insert_choice(DEFAULT_USER_ID, 2, None)

    result = registry.save_rating(movie_id=2, rating=9, mood_match="yes")

    assert result["saved"] is True
    assert data.last_call("save_rating").arguments["source"] == "after_choice"
    assert registry.pending is None


def test_save_rating_invalid_mood_match_is_model_error() -> None:
    """Неверное значение `mood_match` — `INVALID_PARAM`, а не падение хода."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    result = registry.save_rating(movie_id=1, rating=9, mood_match="наверное")

    assert result["error"]["code"] == ErrorCode.INVALID_PARAM


def test_close_choice_without_pending_is_not_found() -> None:
    """`close_choice` без ожидающего выбора — `NOT_FOUND` для модели (§6)."""
    registry = _registry(fake_user_with_ratings())

    assert registry.close_choice()["error"]["code"] == ErrorCode.NOT_FOUND


def test_trace_follows_contract_table() -> None:
    """Шаг трассы задаёт код по инструменту, а не модель (contracts §2.7)."""
    data = fake_user_with_ratings()
    data.set_weather(DEFAULT_USER_ID, None)
    registry = _registry(data)

    registry.get_user_ratings()
    registry.get_weather()
    registry.find_movies(genres=["Драма"])

    steps = [entry.step for entry in registry.trace]
    assert steps == ["Оценки", "Погода", "Поиск"]
    assert registry.trace[-1].summary.startswith("найдено ")


def test_write_tools_do_not_add_trace_steps() -> None:
    """У инструментов записи шага в таблице contracts §2.7 нет."""
    data = fake_user_with_ratings()
    registry = _registry(
        data,
        state=SessionState(stage="dialog", pending=PendingChoice(choice_id=3, movie_id=1)),
    )

    registry.close_choice()

    assert registry.trace == []


def test_progress_phrases_come_from_ui_document() -> None:
    """Фразы событий `tool` — 110 §4; набор закрытый."""
    data = fake_user_with_ratings()
    events: list[tuple[str, str]] = []
    registry = _registry(data, progress=events)

    registry.find_movies(genres=["Драма"])
    registry.notify_check()

    assert events == [("tool", "Ищу фильмы…"), ("check", "Проверяю подборку…")]


def test_get_user_profile_returns_weights() -> None:
    """`get_user_profile` отдаёт веса жанров из оценок (data/130 §4.2)."""
    data = fake_user_with_ratings(scenario="ts-ag-13")
    registry = _registry(data)

    profile = registry.get_user_profile()

    assert profile.ratings_count == 4
    assert profile.genre_weights["Драма"] > 0
    assert profile.genre_weights["Ужасы"] <= PROFILE_BAN_THRESHOLD


def test_tools_list_matches_documented_order() -> None:
    """Список инструментов — по таблице 130 §4; инструмента удаления нет."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    names = [tool.__name__ for tool in registry.tools()]

    assert names == [
        "get_user_ratings",
        "get_user_profile",
        "get_weather",
        "find_movies",
        "get_movie_with_credits",
        "search_movie",
        "save_choice",
        "save_rating",
        "close_choice",
    ]
    assert "delete_user_data" not in names


def test_tool_error_requires_model_code() -> None:
    """Кодом для модели может быть только `INVALID_PARAM`, `UNKNOWN_GENRE`, `NOT_FOUND`."""
    with pytest.raises(ValueError):
        ToolError(ErrorCode.LLM_UNAVAILABLE, "не та ошибка")
