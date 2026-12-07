"""Заглушка модуля данных: состояние, журнал и общие помощники.

Пакет `fake_data/` заменил один файл при разбиении: `base.py` — состояние и
журнал вызовов, `ratings.py` — оценки и профиль, `catalog.py` — подбор и
каталог, `users.py` — пользователь и город, `choices.py` — выборы и история,
`sessions.py` — сессии, `factory.py` — готовые сценарии TS-AG.
"""

from __future__ import annotations

import copy
import functools
import inspect
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from cinematch.data.schemas import (
    Weather,
)
from cinematch.overall.contracts import CityVariant, MovieCard, SessionState
from cinematch.overall.errors import ErrorCode, ToolError

SEED_MOVIES = Path(__file__).resolve().parents[2] / "fixtures" / "seed_movies.json"

# Пользователь по умолчанию совпадает с `CINEMATCH_USER_ID` (overall/config.md).
DEFAULT_USER_ID = "web:local"

MOODS: frozenset[str] = frozenset({"calm", "cheerful", "sad", "tired", "tense", "other"})
MOOD_MATCHES: frozenset[str] = frozenset({"yes", "partly", "no"})
RATING_SOURCES: frozenset[str] = frozenset({"after_choice", "manual"})
USER_SOURCES: frozenset[str] = frozenset({"web"})

# База времени записей: детерминированный шаг в одну секунду на запись.
# Отсчёт от момента запуска тестов, а не от зашитой даты: код сравнивает метки
# с настоящим временем (`days_since` — agents/140), и фиксированная дата в
# прошлом превращала «выбор сделан только что» в «прошло N дней».
BASE_TIME = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)

# Формула профиля — ADR-013.
NEUTRAL_RATING = 5.5
RATING_SCALE = 4.5
TRUST_COEFFICIENT = 3
MAX_ACTORS = 20

type FakeScenario = Literal["empty", "ts-ag-13", "ts-ag-14"]

# TS-AG-13: три оценки 9–10 в «драме» и одна 2 в «ужасах».
TS_AG_13_RATINGS: tuple[tuple[int, int], ...] = ((1, 9), (2, 10), (3, 10), (10, 2))


def _normalize(name: str) -> str:
    """Нормализация названий: `lower`, `ё → е`, сжатие пробелов (data/130 §4.4)."""
    return " ".join(name.lower().replace("ё", "е").split())


def _invalid(message: str) -> ToolError:
    """`INVALID_PARAM` — параметр вне диапазона или неверного типа."""
    return ToolError(ErrorCode.INVALID_PARAM, message)


def _require_int(value: object, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _invalid(f"{name}: ожидается целое {low}…{high}")
    return value


def _require_number(value: object, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid(f"{name}: ожидается число {low}…{high}")
    if not low <= value <= high:
        raise _invalid(f"{name}: ожидается число {low}…{high}")
    return float(value)


def _require_str(value: object, name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise _invalid(f"{name}: ожидается строка")
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise _invalid(f"{name}: ожидается строка 1…{max_length} символов")
    return trimmed


def _require_positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _invalid(f"{name}: ожидается целое больше нуля")
    return value


@dataclass
class FakeCall:
    """Запись журнала: имя функции и её аргументы (с значениями по умолчанию)."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Rating:
    """Оценка пользователя — строка `user_ratings` (data/120 §7)."""

    rating: int
    source: str
    mood_match: str | None
    rated_at: str


@dataclass
class _Choice:
    """Выбор пользователя — строка `user_choices` (data/120 §8)."""

    choice_id: int
    movie_id: int
    mood: str | None
    status: str
    chosen_at: str
    closed_at: str | None = None


def _journal[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Записать вызов в `self.calls`: имя функции и связанные аргументы.

    `functools.wraps` сохраняет `__wrapped__`, поэтому `inspect.signature`
    видит исходную сигнатуру и тест сравнивает её с data/130 §4.
    """

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        owner = args[0]
        bound = inspect.signature(func).bind(*args, **kwargs)
        bound.apply_defaults()
        arguments = {
            key: copy.deepcopy(value) for key, value in bound.arguments.items() if key != "self"
        }
        owner.calls.append(FakeCall(name=func.__name__, arguments=arguments))
        return func(*args, **kwargs)

    return wrapper


class FakeDataModuleBase:
    """Функции модуля данных в памяти — сигнатуры и коды ошибок как в data/130.

    Данные: каталог из фикстуры, пользователи, оценки, выборы, сессии, погода
    и варианты городов. Состояние живёт в экземпляре, поэтому каждый тест
    получает чистую копию.
    """

    def __init__(
        self,
        *,
        movies: Sequence[dict[str, Any]] | None = None,
        seed_path: Path | None = None,
        with_user: bool = True,
        user_id: str = DEFAULT_USER_ID,
        city: str = "Москва",
    ) -> None:
        payload = (
            list(movies)
            if movies is not None
            else json.loads((seed_path or SEED_MOVIES).read_text(encoding="utf-8"))
        )
        self.movies: list[MovieCard] = [self._card(item) for item in payload]
        self._details: dict[int, dict[str, Any]] = {item["movie_id"]: item for item in payload}
        self._genres: list[str] = self._collect_genres(payload)

        self.users: dict[str, dict[str, Any]] = {}
        self.ratings: dict[str, dict[int, _Rating]] = {}
        self.choices: dict[str, list[_Choice]] = {}
        self.sessions: dict[str, SessionState] = {}
        self.weather: dict[str, Weather] = {}
        self.last_shown: dict[str, list[int]] = {}

        # Варианты `resolve_city`: по умолчанию один город, как в тестах data.
        self.cities: list[CityVariant] = [
            CityVariant(
                name="Москва",
                region=None,
                country="Россия",
                latitude=55.75,
                longitude=37.62,
            )
        ]

        self.calls: list[FakeCall] = []
        self._tick = 0
        self._next_choice_id = 1
        self._next_load_id = 1

        if with_user:
            self._create_user(user_id, city=city)

    # --- Вспомогательное ---------------------------------------------------

    @staticmethod
    def _card(item: dict[str, Any]) -> MovieCard:
        return MovieCard(
            movie_id=item["movie_id"],
            tmdb_id=item["tmdb_id"],
            title=item["title"],
            year=item["year"],
            runtime=item["runtime"],
            rating=item["rating"],
            vote_count=item["vote_count"],
            age_rating=item.get("age_rating"),
            genres=list(item["genres"]),
            poster_url=item.get("poster_url"),
        )

    @staticmethod
    def _collect_genres(payload: Sequence[dict[str, Any]]) -> list[str]:
        names: list[str] = []
        for item in payload:
            for name in item["genres"]:
                if name not in names:
                    names.append(name)
        return names

    def _now(self) -> str:
        """Следующая метка времени: `BASE_TIME` + секунда на запись."""
        self._tick += 1
        moment = BASE_TIME + timedelta(seconds=self._tick)
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _create_user(self, user_id: str, *, city: str = "Москва") -> None:
        moment = self._now()
        self.users[user_id] = {
            "user_id": user_id,
            "source": "web",
            "consent_at": moment,
            "city": city,
            "latitude": 55.75,
            "longitude": 37.62,
            "created_at": moment,
        }

    def _card_by_id(self, movie_id: int) -> MovieCard | None:
        return next((card for card in self.movies if card.movie_id == movie_id), None)

    def _rated_ids(self, user_id: str) -> set[int]:
        return set(self.ratings.get(user_id, {}))

    def _insert_choice(self, user_id: str, movie_id: int, mood: str | None) -> int:
        """Новый `pending`; прежние ожидающие закрываются как `dismissed`."""
        moment = self._now()
        choices = self.choices.setdefault(user_id, [])
        for choice in choices:
            if choice.status == "pending":
                choice.status = "dismissed"
                choice.closed_at = moment
        choice = _Choice(
            choice_id=self._next_choice_id,
            movie_id=movie_id,
            mood=mood,
            status="pending",
            chosen_at=moment,
        )
        self._next_choice_id += 1
        choices.append(choice)
        return choice.choice_id

    # --- Журнал вызовов ----------------------------------------------------

    def clear_calls(self) -> None:
        """Очистить журнал: в тесте видны только вызовы после подготовки."""
        self.calls.clear()

    def calls_of(self, name: str) -> list[FakeCall]:
        """Все вызовы функции `name` в порядке выполнения."""
        return [call for call in self.calls if call.name == name]

    def last_call(self, name: str | None = None) -> FakeCall:
        """Последний вызов (или последний вызов функции `name`)."""
        if name is None:
            if not self.calls:
                raise LookupError("журнал вызовов пуст")
            return self.calls[-1]
        found = self.calls_of(name)
        if not found:
            raise LookupError(f"в журнале нет вызовов {name}")
        return found[-1]

    def set_last_shown(self, user_id: str, movie_ids: Sequence[int]) -> None:
        """Задать `last_shown_ids` последней подборки — проверка `save_choice`."""
        self.last_shown[user_id] = list(movie_ids)

    def set_weather(self, user_id: str, weather: Weather | None) -> None:
        """Задать погоду города; `None` — сервис недоступен (data/130 §4.3)."""
        if weather is None:
            self.weather.pop(user_id, None)
        else:
            self.weather[user_id] = weather
