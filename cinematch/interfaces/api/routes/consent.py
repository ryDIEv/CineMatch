"""`POST /api/v1/consent` — согласие кнопкой (ui/130, agents/130 §2).

Ответ — `AgentResponse` без потока: правила принимает оркестратор
(`set_consent`), API-слой только передаёт `user_id` и `accepted`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from cinematch.overall.contracts import AgentResponse

from ..current_user import CurrentUser, get_current_user
from ..dependencies import OrchestratorPort, get_orchestrator

router = APIRouter()


class ConsentRequest(BaseModel):
    """Тело `POST /api/v1/consent` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    accepted: bool


@router.post("/consent")
async def accept_consent(
    body: ConsentRequest,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    orchestrator: Annotated[OrchestratorPort, Depends(get_orchestrator)],
) -> AgentResponse:
    """Передать согласие оркестратору — `set_consent(user_id, accepted)`.

    `accepted=false` не сохраняет данные: оркестратор возвращает
    `type="consent"` и правила показываются снова (agents/130 §2).
    """
    return await orchestrator.set_consent(user.user_id, body.accepted)
