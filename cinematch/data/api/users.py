"""Пользователь, город, настройки и погода — data/130 §4.3, 4.10–4.13."""

from __future__ import annotations

from cinematch.data import db
from cinematch.data.clients.weather import WeatherNow
from cinematch.data.repositories import users
from cinematch.data.schemas import Weather
from cinematch.overall.contracts import CityVariant

from . import runtime
from .params import USER_SOURCES, invalid, require_number, require_str


def get_user(user_id: str) -> dict[str, object] | None:
    """Пользователь или `None` — data/130 §4.10."""
    with db.translate_db_errors(), db.session_scope() as session:
        user = users.get_user(session, user_id)
        if user is None:
            return None
        return {
            "user_id": user.user_id,
            "source": user.source,
            "consent_at": user.consent_at,
            "city": user.city,
            "latitude": user.latitude,
            "longitude": user.longitude,
            "created_at": user.created_at,
        }


def save_consent(user_id: str, source: str) -> None:
    """Создать пользователя с согласием; повтор не перезаписывает время (§4.11)."""
    if source not in USER_SOURCES:
        raise invalid("source: ожидается web")
    with db.translate_db_errors(), db.session_scope() as session:
        users.save_consent(session, user_id, source)


def resolve_city(name: str) -> list[CityVariant]:
    """Варианты города — data/130 §4.12, §8.1.

    До пяти вариантов из Open-Meteo Geocoding; пустой список — город не найден,
    оркестратор отвечает `CITY_NOT_FOUND` (contracts §6). Отказ сервиса тоже
    даёт пустой список: `resolve_city` не бросает сетевое исключение наружу.
    """
    query = require_str(name, "name", 100)
    return [
        CityVariant(
            name=city.name,
            region=city.region,
            country=city.country,
            latitude=city.latitude,
            longitude=city.longitude,
        )
        for city in runtime.weather_client().search_city(query)
    ]


def save_user_settings(user_id: str, city: str, latitude: float, longitude: float) -> None:
    """Сохранить город и координаты — data/130 §4.13."""
    city = require_str(city, "city", 100)
    latitude = require_number(latitude, "latitude", -90, 90)
    longitude = require_number(longitude, "longitude", -180, 180)
    with db.translate_db_errors(), db.session_scope() as session:
        if not users.save_settings(session, user_id, city, latitude, longitude):
            raise ValueError("пользователь не найден: согласие обязательно (ADR-002)")


def get_weather(user_id: str) -> Weather | None:
    """Погода города пользователя — data/130 §4.3, §8.

    `None`, если города нет или сервис недоступен: погода — подсказка, а не
    условие подбора, поэтому отказа сети наружу не выходит (§4.3).
    """
    with db.translate_db_errors(), db.session_scope() as session:
        user = users.get_user(session, user_id)
        if user is None or not user.city:
            return None
        city = user.city
        latitude = user.latitude
        longitude = user.longitude

    if latitude is None or longitude is None:
        return None
    current: WeatherNow | None = runtime.weather_client().forecast(latitude, longitude)
    if current is None:
        return None
    return Weather(
        city=city,
        condition=current.condition,
        temp_c=current.temp_c,
        is_day=current.is_day,
    )
