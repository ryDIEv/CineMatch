"""`GET /api/v1/cities?query=…` — варианты города для «Моих данных» (ui/130).

Пустой или пробельный `query` — пустой список `{"items": []}` без обращения к
`resolve_city`: интерфейс в этом случае показывает подсказку, а не ошибку
(ui/130 «Город», documents/ui/prototype/index.html). Пустой ответ самого
`resolve_city` тоже превращается в пустой список — `CITY_NOT_FOUND` отдаёт
только `PUT /api/v1/settings`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from cinematch.overall.contracts import CityVariant

from ..dependencies import DataPort, get_data

router = APIRouter()

# Предел названия города — data/130 §4.12 (`name` — строка 1…100 символов).
MAX_QUERY_LENGTH = 100


class CitiesResponse(BaseModel):
    """Ответ `GET /api/v1/cities` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    items: list[CityVariant]


@router.get("/cities")
def read_cities(
    data: Annotated[DataPort, Depends(get_data)],
    query: Annotated[str, Query(max_length=MAX_QUERY_LENGTH)] = "",
) -> CitiesResponse:
    """До пяти вариантов города; пусто — вариантов нет (ui/130)."""
    name = query.strip()
    if not name:
        return CitiesResponse(items=[])
    return CitiesResponse(items=data.resolve_city(name))
