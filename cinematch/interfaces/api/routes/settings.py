"""`PUT /api/v1/settings` — сохранить город пользователя (ui/130, data/130 §4.13).

Тело `{city, latitude, longitude}` приходит из варианта `GET /api/v1/cities`.
Город проверяется по `resolve_city`: если он не совпал ни с одним вариантом,
ответ — `404 CITY_NOT_FOUND` с текстом contracts §6 (ui/130 «Город»).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from cinematch.overall.contracts import CityVariant
from cinematch.overall.errors import ErrorCode

from ..current_user import CurrentUser, get_current_user
from ..dependencies import DataPort, get_data
from ..errors import error_response

router = APIRouter()


class SettingsRequest(BaseModel):
    """Тело `PUT /api/v1/settings` — ui/130, data/130 §4.13."""

    model_config = ConfigDict(extra="forbid")

    city: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SettingsResponse(BaseModel):
    """Ответ `PUT /api/v1/settings` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    city: str
    latitude: float
    longitude: float


def _normalize(name: str) -> str:
    """Нормализация названия для сравнения — data/130 §4.4 (lower, ё → е, пробелы)."""
    return " ".join(name.lower().replace("ё", "е").split())


def _label(variant: CityVariant) -> str:
    """Подпись варианта так, как её показывает интерфейс — «Казань, Татарстан»."""
    return f"{variant.name}, {variant.region}" if variant.region else variant.name


def _distance(variant: CityVariant, latitude: float, longitude: float) -> float:
    """Квадрат расстояния по координатам: различает одноимённые города."""
    return (variant.latitude - latitude) ** 2 + (variant.longitude - longitude) ** 2


def _match(
    variants: list[CityVariant], city: str, latitude: float, longitude: float
) -> CityVariant | None:
    """Вариант по названию или подписи «город, регион».

    Интерфейс подписывает вариант «Казань, Татарстан» (ui/130), поэтому в теле
    может прийти как название, так и подпись. При нескольких одноимённых
    городах выбирается ближайший к присланным координатам.
    """
    wanted = _normalize(city)
    named = [
        variant
        for variant in variants
        if wanted in {_normalize(variant.name), _normalize(_label(variant))}
    ]
    if not named:
        return None
    if len(named) == 1:
        return named[0]
    return min(named, key=lambda variant: _distance(variant, latitude, longitude))


@router.put("/settings", response_model=None)
def save_settings(
    body: SettingsRequest,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    data: Annotated[DataPort, Depends(get_data)],
) -> SettingsResponse | object:
    """Сохранить город и координаты — data/130 §4.13."""
    # Поиск идёт по названию: подпись «Казань, Татарстан» — это название и регион.
    query = body.city.split(",", 1)[0].strip() or body.city
    variant = _match(data.resolve_city(query), body.city, body.latitude, body.longitude)
    if variant is None:
        return error_response(ErrorCode.CITY_NOT_FOUND)
    data.save_user_settings(user.user_id, variant.name, variant.latitude, variant.longitude)
    return SettingsResponse(
        city=variant.name, latitude=variant.latitude, longitude=variant.longitude
    )
