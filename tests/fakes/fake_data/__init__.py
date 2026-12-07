"""Заглушка модуля данных для тестов модуля ИИ-агентов.

Назначение: тесты агента не должны поднимать SQLite и миграции. Заглушка
повторяет **сигнатуры** `cinematch/data/api` (data/130 §3–4) — имена функций,
параметры, значения по умолчанию и аннотации типов, — но держит данные в
памяти и упрощает поведение.

Функции синхронные, как требует ADR-047: Pydantic AI выполняет их в пуле
потоков, оркестратор вызывает служебные функции через `asyncio.to_thread`.

Что упрощено намеренно (это логика модуля данных, её проверяет TS-DB):
`find_movies` не пересортировывает выдачу по профилю и не штрафует жанры за
`mood_match = no` (ADR-049, ADR-050); нет порога голосов `vote_count >= 100`,
кэша погоды и загрузки TMDB; сессии не истекают (`purge_expired` возвращает 0).

Пакет разбит при этапе 2: `base.py` — состояние и журнал, `ratings.py` — оценки,
`catalog.py` — подбор, `users.py` — пользователь и город, `choices.py` — выборы
и история, `sessions.py` — сессии, `factory.py` — сценарии TS-AG. Имена
`FakeDataModule`, `FakeCall`, `DEFAULT_USER_ID` и `fake_user_with_ratings`
сохранены.
"""

from __future__ import annotations

from .base import DEFAULT_USER_ID, FakeCall, FakeDataModuleBase
from .catalog import CatalogMixin
from .choices import ChoicesMixin
from .ratings import RatingsMixin
from .sessions import SessionsMixin
from .users import UsersMixin


class FakeDataModule(
    CatalogMixin,
    RatingsMixin,
    UsersMixin,
    ChoicesMixin,
    SessionsMixin,
    FakeDataModuleBase,
):
    """Функции модуля данных в памяти — сигнатуры и коды ошибок как в data/130."""


from .factory import fake_user_with_ratings  # noqa: E402  (после класса: фабрика его создаёт)

__all__ = [
    "DEFAULT_USER_ID",
    "FakeCall",
    "FakeDataModule",
    "fake_user_with_ratings",
]
