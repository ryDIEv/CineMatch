"""Этап `dialog`: каталог, классификатор, агент — 146 §2, шаги 5–11."""

from __future__ import annotations

from datetime import date
from typing import Any

from cinematch.agents.agent import CineMatchAgent, TurnHints, format_today
from cinematch.agents.classifier import Classifier, DialogState
from cinematch.data.schemas import PendingFeedback
from cinematch.overall.contracts import (
    AgentResponse,
    MovieCard,
    RequestClass,
    SessionState,
)
from cinematch.overall.errors import ErrorCode, ToolError
from cinematch.overall.logging import write_event

from .base import OrchestratorBase, ProgressFn
from .constants import MAX_SHOWN_LAST, PROFILE_STEP
from .helpers import append_shown, glue_movies, last_shown_block, pending_placeholder
from .history import decode_history, history_records
from .state import TurnLog
from .texts import DELETE_PROMPT, OFF_TOPIC_TEXT, UNSAFE_TEXT


class DialogStage(OrchestratorBase):
    """Диалог: проверка каталога, класс запроса и ход агента (146 §2)."""

    async def _dialog(
        self,
        *,
        user_id: str,
        user: dict[str, Any] | None,
        state: SessionState,
        feedback: PendingFeedback | None,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Этап `dialog`: каталог, классификатор, агент — 146 §2, шаги 5–11."""
        size = await self._call(self.data.get_catalog_size)
        if size == 0:
            # Проверка каталога — до классификатора и агента (ADR-046).
            return self._error(ErrorCode.CATALOG_EMPTY, "dialog", started, user_id=user_id)

        classification = await self._classify(classifier, user_id, message, state)
        log.request_class = classification.request_class

        if classification.request_class is RequestClass.DELETE_DATA:
            return await self._begin_delete(user_id, state)

        if classification.request_class in (RequestClass.OFF_TOPIC, RequestClass.UNSAFE):
            # Класс и без текста сообщения — 140: `OffTopicRejected`.
            return self._reject_topic(user_id, classification.request_class)

        return await self._agent_turn(
            user_id=user_id,
            user=user,
            state=state,
            feedback=feedback,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            started=started,
            log=log,
        )

    @staticmethod
    async def _classify(
        classifier: Classifier, user_id: str, message: str, state: SessionState
    ) -> Any:
        """Класс запроса на этапе `dialog` — 120 §4, ADR-053."""
        return await classifier.classify(
            message,
            stage="dialog",
            user_id=user_id,
            # Признак этапа — строкой промпта, без истории диалога (ADR-053).
            dialog=DialogState(
                shown=bool(state.last_shown_ids),
                pending=state.pending is not None,
                asked=state.clarifications_asked > 0,
            ),
        )

    async def _begin_delete(self, user_id: str, state: SessionState) -> AgentResponse:
        """Запрос «удали мои данные»: этап `confirm_delete` — 146 §7."""
        state.stage = "confirm_delete"
        await self._call(self.data.save_session_state, user_id, state)
        return AgentResponse(
            type="confirmation",
            text=DELETE_PROMPT,
            movies=[],
            trace=[],
            stage="confirm_delete",
        )

    def _reject_topic(self, user_id: str, request_class: RequestClass) -> AgentResponse:
        """Отказ по теме или небезопасный запрос — 120 §4, contracts §6."""
        write_event(
            "OffTopicRejected",
            user_id=user_id,
            payload={"class": str(request_class)},
        )
        unsafe = request_class is RequestClass.UNSAFE
        return AgentResponse(
            type="message",
            text=UNSAFE_TEXT if unsafe else OFF_TOPIC_TEXT,
            movies=[],
            trace=[],
            stage="dialog",
        )

    async def _agent_turn(
        self,
        *,
        user_id: str,
        user: dict[str, Any] | None,
        state: SessionState,
        feedback: PendingFeedback | None,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        started: float,
        log: TurnLog,
    ) -> AgentResponse:
        """Профиль, агент, склейка карточек, сохранение — 146 §6, ADR-048."""
        # Профиль считает код и подставляет в {profile}; шаг «Оценки» идёт
        # первым в трассе (contracts §2.7, ADR-048).
        profile = await self._call(self.data.get_user_profile, user_id)
        history = decode_history(state.messages)
        city = str(user.get("city") or "") if user is not None else ""
        last_shown = await self._last_shown(state.last_shown_ids)
        movie_title = await self._movie_title(movie_id) if movie_id is not None else None

        turn = await agent.run(
            user_id=user_id,
            message=message,
            state=state,
            profile=profile,
            history=history,
            today=format_today(date.today()),
            city=city,
            hints=self._hints(feedback, movie_id, movie_title, last_shown),
            on_progress=self._progress_sink(on_progress, user_id=user_id, started=started),
        )

        movies = glue_movies(turn.output.movie_ids, turn.output.reasons, turn.movies)
        log.tool_calls = turn.tool_calls
        self._apply_turn_state(state, turn)
        await self._call(self.data.save_session_state, user_id, state)

        return AgentResponse(
            type=turn.output.kind,
            text=turn.output.text,
            movies=movies,
            trace=[PROFILE_STEP, *turn.trace],
            stage="dialog",
        )

    @staticmethod
    def _hints(
        feedback: PendingFeedback | None,
        movie_id: int | None,
        movie_title: str | None,
        last_shown: str | None,
    ) -> TurnHints:
        """Подсказки хода одним объектом — 146 §6, п. 1."""
        return TurnHints(
            pending_feedback=pending_placeholder(feedback),
            movie_id=movie_id,
            movie_title=movie_title,
            last_shown=last_shown,
        )

    async def _movie_title(self, movie_id: int) -> str | None:
        """Название фильма для подсказки о нажатой карточке — 130 §1."""
        try:
            card = await self._call(self.data.get_movie_with_credits, movie_id)
        except ToolError:
            return None
        return card.title

    async def _last_shown(self, movie_ids: list[int]) -> str | None:
        """Блок прошлой подборки для промпта — 146 §6, п. 1.

        В сессии лежат только `movie_id`, текстов прошлой подборки модели не
        хватает: без блока «второй» и «этот фильм» не разрешались. Карточки
        читаются заново, удалённый фильм пропускается.
        """
        cards: list[MovieCard] = []
        for movie_id in movie_ids[:MAX_SHOWN_LAST]:
            try:
                cards.append(await self._call(self.data.get_movie_with_credits, movie_id))
            except ToolError:
                continue
        return last_shown_block(cards) if cards else None

    @staticmethod
    def _apply_turn_state(state: SessionState, turn: Any) -> None:
        """Перенести результат хода в сессию — 120 §3, п. 4."""
        state.context = turn.context
        state.messages = history_records(turn.messages)
        state.pending = turn.pending
        if turn.output.kind == "recommendations" and turn.output.movie_ids:
            # Новая подборка: последняя показанная тройка и вытеснение старых.
            # Подтверждение и вопрос об оценке могут нести карточку прошлого
            # выбора, но последней подборкой они не становятся (120 §3, п. 4).
            state.last_shown_ids = list(turn.output.movie_ids[:MAX_SHOWN_LAST])
            state.shown_ids = append_shown(state.shown_ids, turn.output.movie_ids)
        if turn.output.kind == "question":
            state.clarifications_asked += 1
        elif turn.output.kind == "recommendations":
            state.clarifications_asked = 0
        state.stage = "dialog"
