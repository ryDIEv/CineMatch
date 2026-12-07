"""Пользователь, город и погода — data/130 §4.3, 4.10–4.13."""

from __future__ import annotations

from cinematch.data.schemas import Weather
from cinematch.overall.contracts import CityVariant

from .base import (
    USER_SOURCES,
    FakeDataModuleBase,
    _invalid,
    _journal,
    _normalize,
    _require_number,
    _require_str,
)


class UsersMixin(FakeDataModuleBase):
    """Пользователь, согласие, город и погода в памяти."""

    @_journal
    def get_weather(self, user_id: str) -> Weather | None:
        """Погода города пользователя; `None` — города нет или сервис отказал."""
        return self.weather.get(user_id)

    @_journal
    def get_user(self, user_id: str) -> dict[str, object] | None:
        """Пользователь или `None` — data/130 §4.10."""
        user = self.users.get(user_id)
        return dict(user) if user is not None else None

    @_journal
    def save_consent(self, user_id: str, source: str) -> None:
        """Создать пользователя с согласием; повтор не меняет время (§4.11)."""
        if source not in USER_SOURCES:
            raise _invalid("source: ожидается web")
        if user_id in self.users:
            return
        moment = self._now()
        self.users[user_id] = {
            "user_id": user_id,
            "source": source,
            "consent_at": moment,
            "city": None,
            "latitude": None,
            "longitude": None,
            "created_at": moment,
        }

    @_journal
    def resolve_city(self, name: str) -> list[CityVariant]:
        """Варианты города; пустой список — город не найден (§4.12)."""
        query = _normalize(_require_str(name, "name", 100))
        return [
            city.model_copy(deep=True) for city in self.cities if query in _normalize(city.name)
        ]

    @_journal
    def save_user_settings(
        self, user_id: str, city: str, latitude: float, longitude: float
    ) -> None:
        """Сохранить город и координаты — data/130 §4.13."""
        city = _require_str(city, "city", 100)
        latitude = _require_number(latitude, "latitude", -90, 90)
        longitude = _require_number(longitude, "longitude", -180, 180)
        if user_id not in self.users:
            raise ValueError("пользователь не найден: согласие обязательно (ADR-002)")
        self.users[user_id].update({"city": city, "latitude": latitude, "longitude": longitude})
