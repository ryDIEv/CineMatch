"""HTTP-ошибки API-слоя — contracts.md §6, ui/130.

Единственный источник кодов и текстов — `cinematch/overall/errors.py`, который
повторяет таблицу contracts.md §6 дословно. API-слой не заводит своих кодов и
формулировок: тело ошибки всегда `{"code", "message"}` с текстом из таблицы.
"""

from __future__ import annotations

from fastapi.responses import JSONResponse

from cinematch.overall.errors import USER_MESSAGES, ErrorCode

# Статус HTTP по коду ошибки — contracts.md §6, колонка «Транспорт» и ui/130.
# `DATA_UNAVAILABLE` в таблице описан только как `AgentResponse.error`; для
# эндпоинтов без потока он отдаётся статусом 503, как недоступность сервиса.
STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.INPUT_TOO_LONG: 400,
    ErrorCode.CITY_NOT_FOUND: 404,
    ErrorCode.SESSION_BUSY: 409,
    ErrorCode.CATALOG_EMPTY: 503,
    ErrorCode.DATA_UNAVAILABLE: 503,
}


def error_response(
    code: ErrorCode | str,
    *,
    status_code: int | None = None,
    message: str | None = None,
) -> JSONResponse:
    """Тело ошибки `{"code", "message"}` со статусом из таблицы contracts §6."""
    resolved = ErrorCode(code)
    status = status_code if status_code is not None else STATUS_BY_CODE.get(resolved, 500)
    return JSONResponse(
        status_code=status,
        content={
            "code": str(resolved),
            "message": message if message is not None else USER_MESSAGES[resolved],
        },
    )
