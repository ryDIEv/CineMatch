"""Поток SSE для `POST /api/v1/messages` — ui/130, ui/140, contracts §3.

События потока: `progress` (`step`, `text`), `response` (`AgentResponse`),
`error` (`code`, `message`). Порядок гарантирован: все события кладутся в
очередь через `loop.call_soon_threadsafe`, поэтому `progress…` идут раньше
итогового `response`/`error` (FIFO запланированных колбэков), даже если
инструменты агента работают в пуле потоков (ADR-047).

Своих текстов и кодов API-слой не придумывает: тексты ошибок берутся из
contracts §6 (`cinematch/overall/errors.py`), `progress` формирует
оркестратор (agents/110 §4).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import Any

from sse_starlette.sse import ServerSentEvent

from cinematch.overall.errors import USER_MESSAGES, ErrorCode, ServiceError

from .dependencies import OrchestratorPort

# Маркер конца очереди: оркестратор вернул ответ или упал.
_END = object()

type StreamEvent = tuple[str, dict[str, Any]]


def error_event(code: ErrorCode, message: str | None = None) -> StreamEvent:
    """Событие `error` с дословным текстом contracts §6."""
    return (
        "error",
        {"code": str(code), "message": message if message is not None else USER_MESSAGES[code]},
    )


async def stream_turn(
    orchestrator: OrchestratorPort,
    user_id: str,
    text: str,
    movie_id: int | None,
    timeout_s: float,
) -> AsyncIterator[ServerSentEvent]:
    """Поток одного хода: `progress…` → `response`/`error` — ui/146 §1.

    Ожидание ограничено `AGENT_TIMEOUT_S`: по тайм-ауту уходит событие
    `AGENT_TIMEOUT`, задача хода отменяется. Ошибка самого оркестратора,
    которая не стала `AgentResponse`, прерывает поток после `error`-события
    (новых кодов API-слой не заводит).
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    failure: list[BaseException] = []

    def push(item: Any) -> None:
        """Положить событие в очередь из любого потока (ADR-047)."""
        # Цикл мог закрыться, пока событие летело из пула потоков: клиент ушёл,
        # событие никому не нужно.
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(queue.put_nowait, item)

    producer = asyncio.create_task(
        _produce(orchestrator, user_id, text, movie_id, timeout_s, push, failure)
    )
    try:
        async for event in _drain(queue):
            yield event
    finally:
        producer.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await producer

    if failure:
        raise failure[0]


async def _produce(
    orchestrator: OrchestratorPort,
    user_id: str,
    text: str,
    movie_id: int | None,
    timeout_s: float,
    push: Callable[[Any], None],
    failure: list[BaseException],
) -> None:
    """Выполнить ход и положить итоговое событие в очередь — ui/146 §1."""
    try:
        async with asyncio.timeout(timeout_s):
            response = await orchestrator.handle_user_turn(user_id, text, movie_id, _progress(push))
    except TimeoutError:
        push(error_event(ErrorCode.AGENT_TIMEOUT))
    except ServiceError as error:
        push(error_event(error.code, error.message))
    except Exception as error:
        failure.append(error)
    else:
        if response.type == "error":
            # `error_code` заполнен, когда `type = "error"` (contracts §6, п. 4);
            # API-слой код не подставляет, а передаёт как есть.
            push(("error", {"code": response.error_code, "message": response.text}))
        else:
            push(("response", response.model_dump(mode="json")))
    finally:
        push(_END)


def _progress(push: Callable[[Any], None]) -> Callable[[str, str], None]:
    """Обработчик прогресса хода: событие `progress` с шагом и текстом."""

    def on_progress(step: str, text: str) -> None:
        push(("progress", {"step": step, "text": text}))

    return on_progress


async def _drain(queue: asyncio.Queue[Any]) -> AsyncIterator[ServerSentEvent]:
    """Отдавать события очереди, пока не придёт маркер конца."""
    while True:
        item = await queue.get()
        if item is _END:
            return
        event, payload = item
        yield ServerSentEvent(event=event, data=json.dumps(payload, ensure_ascii=False))
