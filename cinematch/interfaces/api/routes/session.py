"""`GET /api/v1/session` — состояние при открытии приложения (ui/130).

Ответ `{"consent", "city", "has_pending_feedback"}` собирается из функций
модуля данных: `get_user` и `get_pending_feedback` (data/130 §4.10, §4.15).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from ..current_user import CurrentUser, get_current_user
from ..dependencies import DataPort, get_data

router = APIRouter()


class SessionInfo(BaseModel):
    """Ответ `GET /api/v1/session` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    consent: bool
    city: str | None
    has_pending_feedback: bool


@router.get("/session")
def read_session(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    data: Annotated[DataPort, Depends(get_data)],
) -> SessionInfo:
    """Согласие, город и ожидающая оценка — ui/130."""
    record = data.get_user(user.user_id)
    return SessionInfo(
        consent=bool(record and record.get("consent_at")),
        city=(record.get("city") if record else None) or None,
        has_pending_feedback=data.get_pending_feedback(user.user_id) is not None,
    )
