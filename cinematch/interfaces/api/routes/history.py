"""`GET /api/v1/history?limit=50` — история оценок и выборов (ui/130).

Элементы — `HistoryItem` из data/130 §4.16; API-слой не добавляет полей.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from cinematch.data.schemas import HistoryItem

from ..current_user import CurrentUser, get_current_user
from ..dependencies import DataPort, get_data

router = APIRouter()


class HistoryResponse(BaseModel):
    """Ответ `GET /api/v1/history` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    items: list[HistoryItem]


@router.get("/history")
def read_history(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    data: Annotated[DataPort, Depends(get_data)],
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
) -> HistoryResponse:
    """Оценки и выборы по убыванию времени — data/130 §4.16."""
    return HistoryResponse(items=data.get_history(user.user_id, limit))
