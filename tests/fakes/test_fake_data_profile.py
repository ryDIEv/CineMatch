"""Профиль вкуса заглушки — ADR-013, TS-AG-13."""

from __future__ import annotations

import pytest

from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
    fake_user_with_ratings,
)


def test_profile_formula_on_ts_ag_13_factory() -> None:
    """Фабрика TS-AG-13: «ужасы» ≤ −0,15, «драма» положительна (ADR-013)."""
    fake = fake_user_with_ratings(scenario="ts-ag-13")

    profile = fake.get_user_profile(DEFAULT_USER_ID)

    assert profile.ratings_count == 4
    # Драма: r = 0.778, 1.0, 1.0 → raw 0.926, c = 0.5 → 0.463.
    assert profile.genre_weights["Драма"] == pytest.approx(0.463)
    # Комедия: r = 0.778, 1.0 → raw 0.889, c = 0.4 → 0.356.
    assert profile.genre_weights["Комедия"] == pytest.approx(0.356)
    # Ужасы: r = −0.778, c = 0.25 → −0.194: порог −0,15 пройден.
    assert profile.genre_weights["Ужасы"] == pytest.approx(-0.194)
    assert profile.genre_weights["Ужасы"] <= -0.15


def test_profile_is_empty_on_cold_start() -> None:
    """Пустой профиль: пустые словари и `ratings_count = 0` (data/130 §4.2)."""
    fake = fake_user_with_ratings()

    profile = fake.get_user_profile(DEFAULT_USER_ID)

    assert profile.genre_weights == {}
    assert profile.actor_weights == {}
    assert profile.ratings_count == 0


def test_profile_actor_weights_use_cast() -> None:
    """Актёры считаются по тем же оценкам; в фикстуре они общие."""
    fake = fake_user_with_ratings(scenario="ts-ag-13")

    profile = fake.get_user_profile(DEFAULT_USER_ID)

    assert profile.actor_weights["Анна Петрова"] > 0
    assert len(profile.actor_weights) <= 20


def test_ts_ag_13_horror_is_excluded_and_drama_stays() -> None:
    """После оценок TS-AG-13 подборка без ужасов, но с драмой."""
    fake = fake_user_with_ratings(scenario="ts-ag-13")

    cards = fake.find_movies(user_id=DEFAULT_USER_ID, exclude_genres=["Ужасы"], limit=30)
    found = {card.movie_id for card in cards}

    # Оценённые 1, 2, 3 и 10 исключены как оценённые (data/130 §4.4, п. 2).
    assert not {1, 2, 3, 9, 10, 18} & found
    assert {4, 8, 13} <= found  # драма есть


def test_ts_ag_14_factory_marks_mood_match_no() -> None:
    """Фабрика TS-AG-14: выбор при настроении и оценка с `mood_match = no`."""
    fake = fake_user_with_ratings(scenario="ts-ag-14", mood="tired", genre="Ужасы")

    ratings = fake.get_user_ratings(DEFAULT_USER_ID)
    profile = fake.get_user_profile(DEFAULT_USER_ID)

    assert ratings and all(item.mood_match == "no" for item in ratings)
    assert "Ужасы" in profile.genre_weights
    # Оценка закрыла выбор как `rated`: ожидающего нет (data/130 §4.8).
    assert fake.get_pending_feedback(DEFAULT_USER_ID) is None
    assert [choice.status for choice in fake.choices[DEFAULT_USER_ID]] == ["rated", "rated"]
    # Настроение выбора сохранено (ADR-050).
    assert {choice.mood for choice in fake.choices[DEFAULT_USER_ID]} == {"tired"}


def test_ts_ag_14_requires_mood() -> None:
    """Без настроения сценарий TS-AG-14 невозможен — явная ошибка подготовки."""
    with pytest.raises(ValueError, match="mood"):
        fake_user_with_ratings(scenario="ts-ag-14")


def test_horror_weight_from_one_low_rating() -> None:
    """Одна оценка 2 даёт жанру вес −0,194 — порог −0,15 пройден (ADR-013, п. 11)."""
    fake = FakeDataModule()
    fake.save_rating(user_id=DEFAULT_USER_ID, movie_id=10, rating=2, source="manual")

    profile = fake.get_user_profile(DEFAULT_USER_ID)

    assert profile.genre_weights == {"Ужасы": -0.194}
