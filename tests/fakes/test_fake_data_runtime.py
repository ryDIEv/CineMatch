"""Погода, сессии, пользователь, журнал и ошибки заглушки."""

from __future__ import annotations

import pytest

from cinematch.data.schemas import Weather
from cinematch.overall.contracts import SessionState
from cinematch.overall.errors import ServiceError, ToolError
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
    fake_user_with_ratings,
)


def test_weather_is_none_until_set() -> None:
    """Погода — подсказка: по умолчанию `None`, затем задаётся тестом (§4.3)."""
    fake = FakeDataModule()
    assert fake.get_weather(DEFAULT_USER_ID) is None

    fake.set_weather(
        DEFAULT_USER_ID,
        Weather(city="Москва", condition="rain", temp_c=9.0, is_day=False),
    )

    weather = fake.get_weather(DEFAULT_USER_ID)
    assert weather is not None and weather.condition == "rain"
    assert fake.last_call("get_weather").arguments == {"user_id": DEFAULT_USER_ID}


def test_session_state_round_trip_keeps_last_shown() -> None:
    """`save_session_state` запоминает подборку, `clear` удаляет (§4.14)."""
    fake = FakeDataModule()
    state = SessionState(stage="dialog", last_shown_ids=[1, 2, 3])

    fake.save_session_state(DEFAULT_USER_ID, state)
    stored = fake.get_session_state(DEFAULT_USER_ID)
    assert stored is not None and stored.last_shown_ids == [1, 2, 3]
    assert fake.last_shown[DEFAULT_USER_ID] == [1, 2, 3]

    fake.clear_session_state(DEFAULT_USER_ID)
    assert fake.get_session_state(DEFAULT_USER_ID) is None


def test_user_lifecycle_and_delete() -> None:
    """Согласие, город, удаление данных — data/130 §4.10–4.17 без базы."""
    fake = FakeDataModule(with_user=False)
    assert fake.get_user(DEFAULT_USER_ID) is None

    fake.save_consent(DEFAULT_USER_ID, "web")
    user = fake.get_user(DEFAULT_USER_ID)
    assert user is not None and user["consent_at"] and user["city"] is None

    fake.save_user_settings(DEFAULT_USER_ID, "Казань", 55.79, 49.12)
    assert fake.get_user(DEFAULT_USER_ID)["city"] == "Казань"

    fake.save_rating(user_id=DEFAULT_USER_ID, movie_id=1, rating=9, source="manual")
    counts = fake.delete_user_data(DEFAULT_USER_ID)

    assert counts["deleted_counts"]["user_ratings"] == 1
    assert counts["deleted_counts"]["users"] == 1
    assert fake.get_user(DEFAULT_USER_ID) is None
    # Идемпотентность: повтор даёт нули (data/130 §4.17).
    assert fake.delete_user_data(DEFAULT_USER_ID)["deleted_counts"]["users"] == 0


def test_calls_journal_records_name_and_arguments(fake: FakeDataModule) -> None:
    """Журнал `calls` хранит имя функции и аргументы вместе с умолчаниями."""
    fake.find_movies(
        user_id=DEFAULT_USER_ID,
        genres=["Драма"],
        exclude_genres=["Ужасы"],
        max_runtime=120,
        exclude_ids=[4, 5],
        mood="tired",
    )

    call = fake.last_call("find_movies")
    assert call.name == "find_movies"
    assert call.arguments["user_id"] == DEFAULT_USER_ID
    assert call.arguments["genres"] == ["Драма"]
    assert call.arguments["exclude_genres"] == ["Ужасы"]
    assert call.arguments["max_runtime"] == 120
    assert call.arguments["exclude_ids"] == [4, 5]
    assert call.arguments["mood"] == "tired"
    # Незаданные параметры тоже видны — со значениями по умолчанию.
    assert call.arguments["year_from"] is None
    assert call.arguments["limit"] == 15


def test_calls_journal_filters_by_name(fake: FakeDataModule) -> None:
    """`calls_of` и `clear_calls` помогают проверять реестр инструментов."""
    fake.get_user_profile(DEFAULT_USER_ID)
    fake.find_movies(user_id=DEFAULT_USER_ID, limit=3)
    fake.save_rating(
        user_id=DEFAULT_USER_ID, movie_id=1, rating=9, source="manual", mood_match="yes"
    )

    assert [call.name for call in fake.calls] == [
        "get_user_profile",
        "find_movies",
        "save_rating",
    ]
    assert fake.calls_of("find_movies")[0].arguments["limit"] == 3
    assert fake.last_call("save_rating").arguments["mood_match"] == "yes"

    fake.clear_calls()
    assert fake.calls == []
    with pytest.raises(LookupError):
        fake.last_call()


def test_factory_clears_preparation_calls() -> None:
    """Журнал фабрики пуст: подготовка данных не мешает проверкам агента."""
    fake = fake_user_with_ratings(scenario="ts-ag-13")

    assert fake.calls == []


def test_tool_errors_use_contract_codes(fake: FakeDataModule) -> None:
    """Коды ошибок — из data/130 §6: `INVALID_PARAM`, `UNKNOWN_GENRE`."""
    with pytest.raises(ToolError) as unknown:
        fake.find_movies(user_id=DEFAULT_USER_ID, genres=["Киберпанк"])
    assert unknown.value.code == "UNKNOWN_GENRE"
    assert "Драма" in unknown.value.message

    with pytest.raises(ToolError) as invalid:
        fake.find_movies(user_id=DEFAULT_USER_ID, limit=2)
    assert invalid.value.code == "INVALID_PARAM"


def test_empty_catalog_raises_service_error() -> None:
    """Пустой каталог — `ServiceError(CATALOG_EMPTY)` (data/130 §4.4, п. 7)."""
    fake = FakeDataModule(movies=[])

    with pytest.raises(ServiceError) as error:
        fake.find_movies(user_id=DEFAULT_USER_ID)

    assert error.value.code == "CATALOG_EMPTY"
