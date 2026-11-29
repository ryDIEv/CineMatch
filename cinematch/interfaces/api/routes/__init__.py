"""Маршруты `/api/v1` — ui/130.

`health` остаётся в `app.py` (проверка работы — часть сборки приложения), здесь
остальные семь эндпоинтов контракта.
"""

from __future__ import annotations

from fastapi import APIRouter

from .cities import router as cities_router
from .consent import router as consent_router
from .history import router as history_router
from .me import router as me_router
from .messages import router as messages_router
from .session import router as session_router
from .settings import router as settings_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(session_router, tags=["session"])
api_router.include_router(consent_router, tags=["consent"])
api_router.include_router(messages_router, tags=["messages"])
api_router.include_router(history_router, tags=["history"])
api_router.include_router(cities_router, tags=["cities"])
api_router.include_router(settings_router, tags=["settings"])
api_router.include_router(me_router, tags=["me"])

__all__ = ["api_router"]
