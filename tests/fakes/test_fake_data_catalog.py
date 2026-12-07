"""Каталог и подбор заглушки — data/130 §4.4–4.6."""

from __future__ import annotations

import pytest

from cinematch.overall.errors import ToolError
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


def test_catalog_comes_from_fixture(fake: FakeDataModule) -> None:
    """Каталог — 23 фильма фикстуры, жанры и карточки на месте (ADR-042)."""
    assert fake.get_catalog_size() == 23
    assert "Драма" in fake.get_genres()
    card = fake.get_movie_with_credits(1)
    assert card.title == "Тихий дом у моря"
    assert card.actors == ["Анна Петрова", "Иван Сергеев"]
    assert card.overview and "Тихий дом" in card.overview


def test_default_order_is_rating_then_id(fake: FakeDataModule) -> None:
    """Порядок без критериев — `rating` по убыванию, затем `id`."""
    cards = fake.find_movies(user_id=DEFAULT_USER_ID, limit=30)

    assert [card.movie_id for card in cards][:5] == [21, 5, 17, 15, 1]
    # Равный рейтинг 7.0: id 6, 16, 22, 23 — по возрастанию id.
    sevens = [card.movie_id for card in cards if card.rating == 7.0]
    assert sevens == [6, 16, 22, 23]


def test_genres_use_or_logic(fake: FakeDataModule) -> None:
    """Жанры объединяются по «ИЛИ», без оценки числа совпадений."""
    cards = fake.find_movies(user_id=DEFAULT_USER_ID, genres=["Комедия", "Драма"], limit=30)
    found = {card.movie_id for card in cards}

    assert {1, 2, 6, 9, 17} <= found
    assert 5 not in found and 7 not in found
    # Имена нормализуются: регистр не важен.
    lower = fake.find_movies(user_id=DEFAULT_USER_ID, genres=["комедия"], limit=30)
    upper = fake.find_movies(user_id=DEFAULT_USER_ID, genres=["Комедия"], limit=30)
    assert {card.movie_id for card in lower} == {card.movie_id for card in upper}


def test_exclude_genres_and_exclude_ids(fake: FakeDataModule) -> None:
    """`exclude_genres` отбрасывает любой совпавший жанр, `exclude_ids` — фильм."""
    cards = fake.find_movies(
        user_id=DEFAULT_USER_ID,
        exclude_genres=["Ужасы", "Триллер"],
        exclude_ids=[1, 2],
        limit=30,
    )
    found = {card.movie_id for card in cards}

    assert not {7, 9, 10, 13, 18, 23} & found
    assert not {1, 2} & found
    assert 6 in found


def test_rated_and_untimeable_movies_are_skipped(fake: FakeDataModule) -> None:
    """Оценённые исключаются; фильм без `runtime` не проходит `max_runtime`."""
    fake.save_rating(user_id=DEFAULT_USER_ID, movie_id=5, rating=10, source="manual")

    rated = fake.find_movies(user_id=DEFAULT_USER_ID, limit=30)
    assert 5 not in {card.movie_id for card in rated}

    short = fake.find_movies(user_id=DEFAULT_USER_ID, max_runtime=90, limit=30)
    found = {card.movie_id for card in short}
    # 22 — «Без хронометража» (runtime = None): условие её не берёт.
    assert 22 not in found
    assert all((card.runtime or 0) <= 90 for card in short)


def test_year_and_rating_filters(fake: FakeDataModule) -> None:
    """Годовые рамки и `min_rating` — те же условия, что в data/130 §4.4."""
    by_year = fake.find_movies(user_id=DEFAULT_USER_ID, year_from=2020, limit=30)
    assert {card.movie_id for card in by_year} == {5, 7, 9, 14, 16, 19, 21, 22, 23}

    by_rating = fake.find_movies(user_id=DEFAULT_USER_ID, min_rating=7.9, limit=30)
    assert {card.movie_id for card in by_rating} == {5, 15, 17, 21}


def test_mood_is_accepted_but_does_not_reorder(fake: FakeDataModule) -> None:
    """`mood` принимается и попадает в журнал, но порядок не меняет."""
    without = fake.find_movies(user_id=DEFAULT_USER_ID, limit=5)
    with_mood = fake.find_movies(user_id=DEFAULT_USER_ID, mood="tired", limit=5)

    assert [card.movie_id for card in without] == [card.movie_id for card in with_mood]
    assert fake.last_call("find_movies").arguments["mood"] == "tired"


def test_resolve_city_and_search_movie(fake: FakeDataModule) -> None:
    """Геокодирование и поиск по названию — data/130 §4.6, §4.12."""
    assert [city.name for city in fake.resolve_city("москва")] == ["Москва"]
    assert fake.resolve_city("Атлантида") == []

    found = fake.search_movie("северный свет")
    assert [item.movie_id for item in found] == [3, 4]
    assert fake.search_movie("северный свет", year=1987)[0].movie_id == 4


def test_save_choice_requires_last_shown(fake: FakeDataModule) -> None:
    """`save_choice` вне `last_shown_ids` — `NOT_FOUND` (data/130 §4.7)."""
    fake.set_last_shown(DEFAULT_USER_ID, [1, 2, 3])

    with pytest.raises(ToolError) as error:
        fake.save_choice(DEFAULT_USER_ID, 5)

    assert error.value.code == "NOT_FOUND"

    result = fake.save_choice(DEFAULT_USER_ID, 2, mood="calm")
    assert result == {"choice_id": 1}
    assert fake.choices[DEFAULT_USER_ID][0].mood == "calm"

    # Второй выбор закрывает прежний `pending` и получает новый id.
    second = fake.save_choice(DEFAULT_USER_ID, 3)
    assert second["choice_id"] == 2
    assert [choice.status for choice in fake.choices[DEFAULT_USER_ID]] == ["dismissed", "pending"]


def test_save_choice_rejects_unknown_movie(fake: FakeDataModule) -> None:
    """Неизвестный фильм — `NOT_FOUND`, неверный id — `INVALID_PARAM`."""
    fake.set_last_shown(DEFAULT_USER_ID, [999])

    with pytest.raises(ToolError) as missing:
        fake.save_choice(DEFAULT_USER_ID, 999)
    assert missing.value.code == "NOT_FOUND"

    with pytest.raises(ToolError) as invalid:
        fake.save_choice(DEFAULT_USER_ID, 0)
    assert invalid.value.code == "INVALID_PARAM"
