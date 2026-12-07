"""Готовые сценарии заглушки для тестов TS-AG — ADR-013, ADR-050."""

from __future__ import annotations

from cinematch.overall.contracts import Mood

from . import FakeDataModule
from .base import DEFAULT_USER_ID, TS_AG_13_RATINGS, FakeScenario, _normalize


def fake_user_with_ratings(
    data: FakeDataModule | None = None,
    *,
    user_id: str = DEFAULT_USER_ID,
    scenario: FakeScenario = "empty",
    mood: Mood | None = None,
    genre: str = "Ужасы",
    city: str = "Москва",
) -> FakeDataModule:
    """Готовая заглушка с пользователем и оценками под сценарии TS-AG.

    * `empty` — холодный старт: пользователь есть, оценок нет;
    * `ts-ag-13` — три оценки 9–10 в «драме» и одна 2 в «ужасах»: профиль
      даёт «ужасам» вес ≤ −0,15, «драме» — положительный (ADR-013);
    * `ts-ag-14` — один-два фильма жанра `genre` выбраны при настроении `mood`
      и оценены с `mood_match = "no"`; без `mood` сценарий невозможен.

    Журнал вызовов очищается: подготовка данных не должна попадать в проверки
    того, что передал реестр инструментов.
    """
    fake = _prepare_user(data, user_id, city)
    _apply_scenario(fake, user_id, scenario, mood, genre)
    fake.clear_calls()
    return fake


def _prepare_user(data: FakeDataModule | None, user_id: str, city: str) -> FakeDataModule:
    """Заглушка с пользователем, согласием и городом; журнал не очищается."""
    fake = data if data is not None else FakeDataModule(with_user=False)
    if user_id not in fake.users:
        fake.save_consent(user_id, "web")
        fake.save_user_settings(user_id, city, 55.75, 37.62)
    elif fake.users[user_id]["city"] != city:
        fake.save_user_settings(user_id, city, 55.75, 37.62)
    return fake


def _apply_scenario(
    fake: FakeDataModule, user_id: str, scenario: FakeScenario, mood: Mood | None, genre: str
) -> None:
    """Заполнить оценки и выборы выбранного сценария TS-AG."""
    if scenario == "empty":
        return
    if scenario == "ts-ag-13":
        for movie_id, rating in TS_AG_13_RATINGS:
            fake.save_rating(user_id=user_id, movie_id=movie_id, rating=rating, source="manual")
        return
    if scenario == "ts-ag-14":
        _apply_mood_scenario(fake, user_id, mood, genre)
        return
    raise ValueError(f"неизвестный сценарий: {scenario}")


def _apply_mood_scenario(fake: FakeDataModule, user_id: str, mood: Mood | None, genre: str) -> None:
    """TS-AG-14: выбор при настроении и оценка `mood_match = "no"` — ADR-050."""
    if mood is None:
        raise ValueError("сценарию ts-ag-14 нужен mood: настроение выбора (ADR-050)")
    picked = [
        card.movie_id for card in fake.movies if _normalize(genre) in map(_normalize, card.genres)
    ][:2]
    if not picked:
        raise ValueError(f"в каталоге заглушки нет фильмов жанра «{genre}»")
    fake.set_last_shown(user_id, picked)
    for movie_id, rating in zip(picked, (1, 2), strict=False):
        fake.save_choice(user_id, movie_id, mood=mood)
        fake.save_rating(
            user_id=user_id,
            movie_id=movie_id,
            rating=rating,
            source="after_choice",
            mood_match="no",
        )
