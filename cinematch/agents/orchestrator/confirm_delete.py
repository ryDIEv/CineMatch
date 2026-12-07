"""Этап `confirm_delete`: подтверждение и удаление данных — 146 §7."""

from __future__ import annotations

from cinematch.agents.classifier import Classifier, ClassifierError
from cinematch.overall.contracts import AgentResponse, RequestClass, SessionState
from cinematch.overall.logging import write_event

from .base import OrchestratorBase
from .helpers import looks_like_question
from .state import TurnLog
from .texts import DELETE_CANCELLED, DELETE_DONE, DELETE_HELP


class ConfirmDeleteStage(OrchestratorBase):
    """Подтверждение удаления; данные удаляет только код, инструмента нет."""

    async def _confirm_delete(
        self,
        user_id: str,
        state: SessionState,
        message: str,
        classifier: Classifier,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Подтверждение удаления — 146 §7; данные удаляет только код."""
        if looks_like_question(message):
            # Вопрос о том, что удалится: классификатор не вызывается, этап цел.
            return AgentResponse(
                type="confirmation",
                text=DELETE_HELP,
                movies=[],
                trace=[],
                stage="confirm_delete",
            )

        try:
            classification = await classifier.classify(
                message, stage="confirm_delete", user_id=user_id
            )
        except ClassifierError:
            write_event("GuardrailTriggered", user_id=user_id, payload={"rule": "limit"})
            return await self._cancel_delete(user_id, state)

        log.request_class = classification.request_class
        if classification.request_class is not RequestClass.YES:
            return await self._cancel_delete(user_id, state)

        deleted = await self._call(self.data.delete_user_data, user_id)
        await self._call(self.data.clear_session_state, user_id)
        write_event("UserDataDeleted", user_id=user_id, payload=deleted)
        return AgentResponse(
            type="message",
            text=DELETE_DONE,
            movies=[],
            trace=[],
            stage="consent",
        )

    async def _cancel_delete(self, user_id: str, state: SessionState) -> AgentResponse:
        """Отказ или нераспознанный ответ: этап возвращается в `dialog` — 146 §7."""
        state.stage = "dialog"
        await self._call(self.data.save_session_state, user_id, state)
        return AgentResponse(
            type="message",
            text=DELETE_CANCELLED,
            movies=[],
            trace=[],
            stage="dialog",
        )
