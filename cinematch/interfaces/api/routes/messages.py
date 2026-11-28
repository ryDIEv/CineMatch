"""`POST /api/v1/messages` — сообщение агенту, ответ потоком SSE (ui/130, ui/146 §1).

Проверки до открытия потока — дословно из ui/130 и contracts §6:

1. пустой текст → `400 INVALID_INPUT`;
2. длиннее 1000 символов → `400 INPUT_TOO_LONG`;
3. пользователь занят (`OrchestratorPort.is_turn_active`) → `409 SESSION_BUSY`;
4. каталог пуст (`get_catalog_size() == 0`) → `503 CATALOG_EMPTY`.

Все четыре — JSON `{"code", "message"}`, а не поток. Своего lock API-слой не
создаёт: занятость сообщает оркестратор (ui/130 «Блокировка»).
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sse_starlette.sse import EventSourceResponse

from cinematch.overall.errors import ErrorCode

from ..current_user import CurrentUser, get_current_user
from ..dependencies import (
    DataPort,
    OrchestratorPort,
    get_agent_timeout_s,
    get_data,
    get_orchestrator,
)
from ..errors import error_response
from ..sse import stream_turn

router = APIRouter()

# Предел входного сообщения — contracts §8 («Входное сообщение — 1000 символов»).
MAX_INPUT_LENGTH = 1000


class MessageRequest(BaseModel):
    """Тело `POST /api/v1/messages` — ui/130."""

    model_config = ConfigDict(extra="forbid")

    text: str
    movie_id: int | None = None


@router.post("/messages", response_model=None)
async def send_message(
    body: MessageRequest,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    data: Annotated[DataPort, Depends(get_data)],
    orchestrator: Annotated[OrchestratorPort, Depends(get_orchestrator)],
    timeout_s: Annotated[int, Depends(get_agent_timeout_s)],
) -> EventSourceResponse | object:
    """Проверить вход и отдать ход потоком событий — ui/146 §1."""
    text = body.text
    if not text.strip():
        return error_response(ErrorCode.INVALID_INPUT)
    if len(text) > MAX_INPUT_LENGTH:
        return error_response(ErrorCode.INPUT_TOO_LONG)
    if orchestrator.is_turn_active(user.user_id):
        return error_response(ErrorCode.SESSION_BUSY)
    # Функции модуля данных синхронные (ADR-047): в async-маршруте — в пуле.
    if await asyncio.to_thread(data.get_catalog_size) == 0:
        return error_response(ErrorCode.CATALOG_EMPTY)
    return EventSourceResponse(
        stream_turn(orchestrator, user.user_id, text, body.movie_id, timeout_s)
    )
