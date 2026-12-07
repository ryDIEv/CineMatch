"""Этап `onboarding`: город, варианты, сохранение — 146 §5."""

from __future__ import annotations

from cinematch.overall.contracts import AgentResponse, CityVariant, SessionState
from cinematch.overall.errors import ErrorCode
from cinematch.overall.logging import write_event

from .helpers import city_label, city_option_label, match_city_option
from .texts import CITY_OPTIONS_TEMPLATE, CITY_SAVED_TEMPLATE


class OnboardingStage:
    """Город: модель не вызывается, ответы строит код (146 §5)."""

    async def _onboarding(
        self, user_id: str, state: SessionState, message: str, started: float
    ) -> AgentResponse:
        """Город: варианты, сохранение, ошибка — 146 §5. Модель не вызывается."""
        if state.city_options:
            chosen = match_city_option(message, state.city_options)
            if chosen is not None:
                return await self._save_city(user_id, state, chosen)

        query = message.strip()
        if not query or len(query) > 100:
            return self._error(ErrorCode.CITY_NOT_FOUND, "onboarding", started, user_id=user_id)

        variants = await self._call(self.data.resolve_city, query)
        if not variants:
            return self._error(ErrorCode.CITY_NOT_FOUND, "onboarding", started, user_id=user_id)

        if len(variants) == 1:
            return await self._save_city(user_id, state, variants[0])

        state.city_options = variants
        await self._call(self.data.save_session_state, user_id, state)
        options = ", ".join(city_option_label(item) for item in variants)
        return AgentResponse(
            type="question",
            text=CITY_OPTIONS_TEMPLATE.format(options=options),
            movies=[],
            trace=[],
            stage="onboarding",
        )

    async def _save_city(
        self, user_id: str, state: SessionState, variant: CityVariant
    ) -> AgentResponse:
        """Сохранить город и перейти в диалог — 146 §5, п. 3."""
        await self._call(
            self.data.save_user_settings,
            user_id,
            variant.name,
            variant.latitude,
            variant.longitude,
        )
        state.city_options = []
        state.stage = "dialog"
        await self._call(self.data.save_session_state, user_id, state)
        # Схема `CitySaved` — `city`, `region`, `country` (140).
        write_event(
            "CitySaved",
            user_id=user_id,
            payload={
                "city": variant.name,
                "region": variant.region,
                "country": variant.country,
            },
        )
        return AgentResponse(
            type="message",
            text=CITY_SAVED_TEMPLATE.format(city=city_label(variant)),
            movies=[],
            trace=[],
            stage="dialog",
        )
