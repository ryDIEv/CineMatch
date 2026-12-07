"""Этап `consent`: согласие кнопкой и текстом — 146 §4, ADR-043."""

from __future__ import annotations

from cinematch.overall.contracts import AgentResponse, SessionState
from cinematch.overall.logging import write_event

from .texts import CITY_PROMPT, CONSENT_REFUSED_TEXT


class ConsentStage:
    """Согласие: модель до него не вызывается, отказ ничего не сохраняет."""

    async def set_consent(self, user_id: str, accepted: bool) -> AgentResponse:
        """Согласие кнопкой — agents/130 §2, contracts §4.2, ADR-033."""
        return await self._set_consent(user_id, accepted, source="web")

    async def _set_consent(self, user_id: str, accepted: bool, *, source: str) -> AgentResponse:
        """Сохранить согласие и перейти в `onboarding` — 146 §4.

        В базе источник всегда `web` (data/120 §5: `CHECK (source IN ('web'))`);
        `source` различает кнопку и текст только в журнале (140: `web`, `chat`).
        """
        if not accepted:
            # Ничего не сохраняется, этап остаётся `consent` (146 §4).
            return AgentResponse(
                type="consent",
                text=CONSENT_REFUSED_TEXT,
                movies=[],
                trace=[],
                stage="consent",
            )

        await self._call(self.data.save_consent, user_id, "web")
        await self._call(self.data.save_session_state, user_id, SessionState(stage="onboarding"))
        # `source` различает кнопку (`web`) и текст (`chat`) в журнале — 140.
        write_event("ConsentAccepted", user_id=user_id, payload={"source": source})
        return AgentResponse(
            type="question",
            text=CITY_PROMPT,
            movies=[],
            trace=[],
            stage="onboarding",
        )
