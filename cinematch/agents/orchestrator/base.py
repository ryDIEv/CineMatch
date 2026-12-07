"""Общая часть оркестратора: зависимости, ответы об ошибках и журнал хода."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from cinematch.agents.llm import LlmClient, LlmModels, TurnUsage
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.config import DEFAULT_TURN_TIMEOUT_S, Settings, load_settings
from cinematch.overall.contracts import AgentResponse, RequestClass, Stage
from cinematch.overall.errors import USER_MESSAGES, ErrorCode, ServiceError
from cinematch.overall.logging import write_event

from .constants import DATA_CODES, RETRY_CODES
from .helpers import duration_ms

type ProgressFn = Callable[[str, str], None]
type ModelsFactory = Callable[[TurnUsage], LlmModels]


class OrchestratorBase:
    """Зависимости хода и служебные операции, общие для всех этапов (agents/150)."""

    def __init__(
        self,
        *,
        data: Any,
        prompts: PromptLibrary,
        models_factory: ModelsFactory | None = None,
        settings: Settings | None = None,
        turn_timeout_s: float | None = None,
    ) -> None:
        self.data = data
        self.prompts = prompts
        if models_factory is None:
            resolved = settings if settings is not None else load_settings()
            client = LlmClient(resolved)
            models_factory = client.for_turn
            if turn_timeout_s is None:
                turn_timeout_s = resolved.turn_timeout_s
        self.models_factory: ModelsFactory = models_factory
        self.turn_timeout_s = (
            turn_timeout_s if turn_timeout_s is not None else DEFAULT_TURN_TIMEOUT_S
        )

    async def _peek_stage(self, user_id: str) -> Stage:
        """Этап для ответа об ошибке до основного хода; отказ базы — `consent`."""
        try:
            user = await self._call(self.data.get_user, user_id)
            if user is None or not user.get("consent_at"):
                return "consent"
            if not user.get("city"):
                return "onboarding"
            state = await self._call(self.data.get_session_state, user_id)
            if state is not None and state.stage == "confirm_delete":
                return "confirm_delete"
            return "dialog"
        except ServiceError:
            return "consent"

    async def _call(self, function: Callable[..., Any], *args: Any) -> Any:
        """Синхронная функция модуля данных — в пуле потоков (ADR-047)."""
        return await asyncio.to_thread(function, *args)

    def _error(
        self,
        code: ErrorCode,
        stage: Stage,
        started: float,
        *,
        user_id: str | None = None,
        journal: bool = True,
    ) -> AgentResponse:
        """Ответ с ошибкой из общего каталога — contracts §6.

        `layer` в журнале — источник кода: коды модуля данных помечаются
        `data`, остальные — `agents`. `retry` — был ли повтор запроса к модели:
        он есть только у `LLM_UNAVAILABLE` и `LLM_INVALID_OUTPUT` (config §2).
        """
        if journal:
            write_event(
                "error",
                user_id=user_id,
                payload={
                    "code": str(code),
                    "layer": "data" if code in DATA_CODES else "agents",
                    "stage": stage,
                    "duration_ms": duration_ms(started),
                    "retry": code in RETRY_CODES,
                },
            )
        return AgentResponse(
            type="error",
            text=USER_MESSAGES[code],
            movies=[],
            trace=[],
            stage=stage,
            error_code=str(code),
        )

    def _emit(
        self,
        on_progress: ProgressFn | None,
        step: str,
        text: str,
        *,
        user_id: str,
        started: float,
    ) -> None:
        """Событие хода: ошибка обработчика не прерывает ход (contracts §3, п. 2).

        Отправка события пишется в журнал как `ProgressEmitted` (135, 140):
        `step` и время от начала хода — диагностика задержек, NFR-AG-17.
        """
        if on_progress is None:
            return
        write_event(
            "ProgressEmitted",
            user_id=user_id,
            payload={"step": step, "duration_ms": duration_ms(started)},
        )
        try:
            on_progress(step, text)
        except Exception:
            return

    def _progress_sink(
        self, on_progress: ProgressFn | None, *, user_id: str, started: float
    ) -> ProgressFn | None:
        """Безопасная обёртка прогресса для агента и реестра инструментов."""
        if on_progress is None:
            return None
        return lambda step, text: self._emit(
            on_progress, step, text, user_id=user_id, started=started
        )

    def _log_turn(
        self,
        user_id: str,
        stage: Stage,
        request_class: RequestClass | None,
        started: float,
        usage: TurnUsage,
        result: str,
        tool_calls: int,
    ) -> None:
        """Запись `turn` — 146 §10; текста сообщения и промптов в ней нет.

        Поля — `stage` (этап, на котором начался ход), `class`, `tool_calls`,
        `model_calls`, `duration_ms`, `tokens_in`, `tokens_out`, `result`;
        `tool_calls` — число вызовов инструментов агента в этом ходе,
        `model_calls` — вызовов модели (NFR-AG-10).
        """
        write_event(
            "turn",
            user_id=user_id,
            payload={
                "stage": stage,
                "class": str(request_class) if request_class is not None else None,
                "tool_calls": tool_calls,
                "model_calls": usage.model_calls,
                "duration_ms": duration_ms(started),
                "tokens_in": usage.tokens_in,
                "tokens_out": usage.tokens_out,
                "result": result,
            },
        )
