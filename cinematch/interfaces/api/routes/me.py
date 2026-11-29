"""`DELETE /api/v1/me` — удалить данные пользователя (ui/130, data/130 §4.17).

Счётчики удаления возвращает модуль данных; API-слой не меняет набор ключей
`{user_ratings, user_choices, sessions, users}`. Событие `UserDataDeleted`
издаёт модуль данных, а не API-слой (ui/135, ui/140).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from ..current_user import CurrentUser, get_current_user
from ..dependencies import DataPort, get_data

router = APIRouter()


class DeletedCounts(BaseModel):
    """Счётчики удалённого — data/130 §4.17."""

    model_config = ConfigDict(extra="forbid")

    user_ratings: int
    user_choices: int
    sessions: int
    users: int


class DeleteResponse(BaseModel):
    """Ответ `DELETE /api/v1/me` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    deleted_counts: DeletedCounts


@router.delete("/me")
def delete_me(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    data: Annotated[DataPort, Depends(get_data)],
) -> DeleteResponse:
    """Удалить строку пользователя каскадом — идемпотентно (data/130 §4.17)."""
    result = data.delete_user_data(user.user_id)
    return DeleteResponse.model_validate(result)
