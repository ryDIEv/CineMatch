"""Ход диалога: проверки, блокировка, этапы и переходы — 146 §1–3."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from cinematch.agents.agent import CineMatchAgent
from cinematch.agents.classifier import Classifier, ClassifierError, parse_consent
from cinematch.overall.contracts import (
    AgentResponse,
    PendingChoice,
    RequestClass,
    SessionState,
)
from cinematch.overall.errors import ErrorCode, ServiceError
from cinematch.overall.logging import write_event

from .base import OrchestratorBase, ProgressFn
from .constants import CLASSIFY_PROGRESS, MAX_INPUT_LENGTH, START_COMMAND
from .helpers import city_option_label, days_since, pending_greeting
from .locks import release_turn, try_acquire_turn
from .state import Resolved, TurnLog
from .texts import (
    CITY_OPTIONS_TEMPLATE,
    CITY_PROMPT,
    CONSENT_REFUSED_TEXT,
    CONSENT_TEXT,
    DELETE_PROMPT,
    OFF_TOPIC_TEXT,
    START_GREETING,
)


class TurnStage(OrchestratorBase):
    """Точка входа хода и общий диспетчер этапов сессии (146 §1–3)."""

    async def handle_user_turn(
        self,
        user_id: str,
        message: str,
        movie_id: int | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AgentResponse:
        """Обработать одно сообщение — agents/130 §1, 146 §1–2."""
        started = time.monotonic()

        rejection = await self._reject_invalid(user_id, message, started)
        if rejection is not None:
            return rejection

        lock = await self._acquire_turn(user_id, started)
        if isinstance(lock, AgentResponse):
            return lock

        log = TurnLog()
        try:
            return await self._run_turn(
                user_id=user_id,
                message=message,
                movie_id=movie_id,
                on_progress=on_progress,
                started=started,
                log=log,
            )
        finally:
            release_turn(user_id, lock)
            self._log_turn(
                user_id,
                log.stage,
                log.request_class,
                started,
                log.usage,
                log.result,
                log.tool_calls,
            )

    async def _reject_invalid(
        self, user_id: str, message: str, started: float
    ) -> AgentResponse | None:
        """Пустое и слишком длинное сообщение — до блокировки и модели (146 §1)."""
        if not message.strip():
            stage = await self._peek_stage(user_id)
            return self._error(ErrorCode.INVALID_INPUT, stage, started, user_id=user_id)
        if len(message) > MAX_INPUT_LENGTH:
            stage = await self._peek_stage(user_id)
            return self._error(ErrorCode.INPUT_TOO_LONG, stage, started, user_id=user_id)
        return None

    async def _acquire_turn(self, user_id: str, started: float) -> asyncio.Lock | AgentResponse:
        """Один активный ход: занятость видна журналу как `SessionBusy` (146 §9)."""
        lock = await try_acquire_turn(user_id)
        if lock is not None:
            return lock
        stage = await self._peek_stage(user_id)
        # Схема `SessionBusy` — `active_stage`, `waited_ms` (140).
        write_event(
            "SessionBusy",
            user_id=user_id,
            payload={"active_stage": stage, "waited_ms": 0},
        )
        return self._error(ErrorCode.SESSION_BUSY, stage, started, user_id=user_id, journal=False)

    async def _run_turn(
        self,
        *,
        user_id: str,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Модели, тайм-аут и отказы одного хода — 146 §1, шаги 2–11."""
        try:
            models = self.models_factory(log.usage)
            agent = CineMatchAgent(models, self.prompts, self.data)
            classifier = Classifier(models.classifier, self.prompts)
            async with asyncio.timeout(self.turn_timeout_s):
                response = await self._turn(
                    user_id=user_id,
                    message=message,
                    movie_id=movie_id,
                    on_progress=on_progress,
                    agent=agent,
                    classifier=classifier,
                    started=started,
                    log=log,
                )
            log.result = response.type if response.type != "error" else str(response.error_code)
            return response
        except TimeoutError:
            log.result = str(ErrorCode.LIMIT_EXCEEDED)
            return self._error(ErrorCode.LIMIT_EXCEEDED, log.stage, started, user_id=user_id)
        except ClassifierError:
            # Два невалидных ответа классификатора: агент не вызывается,
            # пользователь получает отказ по теме (120 §4, ADR-005).
            write_event(
                "GuardrailTriggered",
                user_id=user_id,
                payload={"rule": "limit", "retried": True},
            )
            log.result = "message"
            return AgentResponse(
                type="message",
                text=OFF_TOPIC_TEXT,
                movies=[],
                trace=[],
                stage="dialog",
            )
        except ServiceError as error:
            log.result = str(error.code)
            return self._error(error.code, log.stage, started, user_id=user_id)

    async def _turn(
        self,
        *,
        user_id: str,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Шаги 2–11 таблицы 146 §1 после проверки длины сообщения.

        Этап и класс запроса пишутся в `log`: они нужны журналу хода даже
        тогда, когда дальше случилась ошибка.
        """
        user = await self._call(self.data.get_user, user_id)
        resolved = await self._resolve(user_id, user)
        log.stage = resolved.stage

        # Порядок как в псевдокоде 146 §2: событие `classify` — сразу после
        # загрузки сессии, до проверки `/start` и до классификатора.
        self._emit(on_progress, "classify", CLASSIFY_PROGRESS, user_id=user_id, started=started)

        if message == START_COMMAND:
            # Новый визит начинает новый контекст вечера (ADR-044).
            if resolved.stage == "dialog" and resolved.state is not None:
                state = resolved.state
                state.context = None
                state.clarifications_asked = 0
                await self._call(self.data.save_session_state, user_id, state)
            return self._start(resolved, user_id)

        return await self._dispatch(
            resolved=resolved,
            user=user,
            user_id=user_id,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            classifier=classifier,
            started=started,
            log=log,
        )

    async def _dispatch(
        self,
        *,
        resolved: Resolved,
        user: dict[str, Any] | None,
        user_id: str,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Выбрать этап по состоянию сессии — 146 §2, шаги 4–11."""
        if resolved.stage == "consent":
            return await self._consent_stage(user_id, message, log)

        if resolved.stage == "onboarding":
            assert resolved.state is not None
            return await self._onboarding(user_id, resolved.state, message, started)

        if resolved.stage == "confirm_delete":
            assert resolved.state is not None
            return await self._confirm_delete(
                user_id,
                resolved.state,
                message,
                classifier,
                started,
                log,
            )

        assert resolved.state is not None
        return await self._dialog_stage(
            resolved=resolved,
            user=user,
            user_id=user_id,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            classifier=classifier,
            started=started,
            log=log,
        )

    async def _dialog_stage(
        self,
        *,
        resolved: Resolved,
        user: dict[str, Any] | None,
        user_id: str,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Этап `dialog` с разобранным состоянием сессии — 146 §2, шаги 5–11."""
        assert resolved.state is not None
        return await self._dialog(
            user_id=user_id,
            user=user,
            state=resolved.state,
            feedback=resolved.feedback,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            classifier=classifier,
            started=started,
            log=log,
        )

    async def _consent_stage(self, user_id: str, message: str, log: TurnLog) -> AgentResponse:
        """Согласие текстом на этапе `consent` — 146 §4, ADR-043."""
        log.request_class = parse_consent(message)
        if log.request_class is RequestClass.YES:
            return await self._set_consent(user_id, True, source="chat")
        return AgentResponse(
            type="consent",
            text=CONSENT_REFUSED_TEXT,
            movies=[],
            trace=[],
            stage="consent",
        )

    async def _resolve(self, user_id: str, user: dict[str, Any] | None) -> Resolved:
        """Этап и состояние сессии — 120 §3, 146 §1, шаг 2."""
        if user is None or not user.get("consent_at"):
            # До согласия сессия не читается и не создаётся (120 §3).
            return Resolved(stage="consent", state=None, feedback=None)

        state = await self._call(self.data.get_session_state, user_id)

        if not user.get("city"):
            if state is None:
                state = SessionState(stage="onboarding")
            state.stage = "onboarding"
            return Resolved(stage="onboarding", state=state, feedback=None)

        if state is None:
            # Этап `confirm_delete` не восстанавливается: без сессии — диалог.
            state = SessionState(stage="dialog")

        if state.stage == "confirm_delete":
            return Resolved(stage="confirm_delete", state=state, feedback=None)

        # Побеждает база: `pending` — кэш, источник истины — таблица выборов.
        feedback = await self._call(self.data.get_pending_feedback, user_id)
        state.pending = (
            PendingChoice(choice_id=feedback.choice_id, movie_id=feedback.movie.movie_id)
            if feedback is not None
            else None
        )
        state.stage = "dialog"
        return Resolved(stage="dialog", state=state, feedback=feedback)

    def _start(self, resolved: Resolved, user_id: str) -> AgentResponse:
        """Приветствие этапа — 146 §3. Модель и классификатор не вызываются."""
        if resolved.stage == "consent":
            return AgentResponse(
                type="consent",
                text=CONSENT_TEXT,
                movies=[],
                trace=[],
                stage="consent",
            )

        state = resolved.state
        assert state is not None

        if resolved.stage == "onboarding":
            return self._start_onboarding(state)

        if resolved.stage == "confirm_delete":
            return AgentResponse(
                type="confirmation",
                text=DELETE_PROMPT,
                movies=[],
                trace=[],
                stage="confirm_delete",
            )

        return self._start_dialog(resolved, user_id)

    @staticmethod
    def _start_onboarding(state: SessionState) -> AgentResponse:
        """`/start` в онбординге: варианты города или просьба назвать город."""
        if state.city_options:
            options = ", ".join(city_option_label(item) for item in state.city_options)
            text = CITY_OPTIONS_TEMPLATE.format(options=options)
        else:
            text = CITY_PROMPT
        return AgentResponse(type="question", text=text, movies=[], trace=[], stage="onboarding")

    @staticmethod
    def _start_dialog(resolved: Resolved, user_id: str) -> AgentResponse:
        """`/start` в диалоге: вопрос об оценке или приветствие (115 §5)."""
        if resolved.feedback is not None:
            # Вопрос об оценке — событие `RatingRequested` (135, 140 §1).
            write_event(
                "RatingRequested",
                user_id=user_id,
                payload={
                    "choice_id": resolved.feedback.choice_id,
                    "days_since": days_since(resolved.feedback.chosen_at),
                },
            )
            return AgentResponse(
                type="feedback_question",
                text=pending_greeting(resolved.feedback),
                movies=[],
                trace=[],
                stage="dialog",
            )
        return AgentResponse(
            type="message",
            text=START_GREETING,
            movies=[],
            trace=[],
            stage="dialog",
        )
