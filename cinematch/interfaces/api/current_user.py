"""Определение пользователя API-слоя — ui/130, ADR-022.

`CurrentUser` — единственное место, где вычисляется `user_id`: в MVP это
`CINEMATCH_USER_ID` (по умолчанию `web:local`, config.md §1), заголовка
авторизации нет. Все эндпоинты и вызовы модулей получают `user_id` только
отсюда, поэтому вход в будущем добавляется заменой этой зависимости.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from fastapi import Request

from cinematch.overall.config import DEFAULT_USER_ID


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """Пользователь запроса: только `user_id` (ui/130)."""

    user_id: str


def get_current_user(request: Request) -> CurrentUser:
    """`user_id` из настроек старта, затем `CINEMATCH_USER_ID`, затем умолчание.

    Настройки (`app.state.settings`) читает lifespan по config.md §1, поэтому
    окружение процесса уже учтено; прямой разбор переменной нужен стенду
    `tests/interfaces/run_stub_server.py`, который стартует без lifespan.
    """
    settings = getattr(request.app.state, "settings", None)
    user_id = getattr(settings, "user_id", None)
    if not user_id:
        user_id = os.environ.get("CINEMATCH_USER_ID", "").strip() or DEFAULT_USER_ID
    return CurrentUser(user_id=user_id)
