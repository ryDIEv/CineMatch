"""Заглушки модулей для тестов API-слоя — ui/130.

Заглушки живут в тестах и не попадают в `cinematch/agents` и `cinematch/data`:
подменяются через `app.dependency_overrides` (tests/interfaces/conftest.py) и
повторяют только те функции, которые API-слой вызывает по документам.

* `StubData` — `DataPort` (data/130 §4.10–4.17, §4.20), данные в памяти;
* `StubOrchestrator` — `OrchestratorPort` (agents/130 §1–2): отдаёт
  `AgentResponse` из примера ui/130 и вызывает `on_progress` по шагам
  `classify → tool → check` (agents/110 §4, contracts §3).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from cinematch.data.schemas import HistoryItem, PendingFeedback
from cinematch.overall.contracts import AgentResponse, CityVariant

# Фразы хода работы — agents/110 §4, дословно.
PROGRESS_STEPS: tuple[tuple[str, str], ...] = (
    ("classify", "Определяю, что вы написали…"),
    ("tool", "Ищу фильмы…"),
    ("check", "Проверяю подборку…"),
)

CONFIRMATION_TEXT = "Хороший выбор на вечер. Приятного просмотра!"


def confirmation_response() -> AgentResponse:
    """`AgentResponse` из примера ui/130 (`type="confirmation"`, пустые списки)."""
    return AgentResponse(
        type="confirmation",
        text=CONFIRMATION_TEXT,
        movies=[],
        trace=[],
        stage="dialog",
        error_code=None,
    )


def error_response_model(code: str) -> AgentResponse:
    """`AgentResponse(type="error")` — как его возвращает оркестратор."""
    from cinematch.overall.errors import USER_MESSAGES, ErrorCode

    resolved = ErrorCode(code)
    return AgentResponse(
        type="error",
        text=USER_MESSAGES[resolved],
        movies=[],
        trace=[],
        stage="dialog",
        error_code=str(resolved),
    )


class StubData:
    """`DataPort` в памяти: пользователь, история, города, счётчики удаления."""

    def __init__(
        self,
        *,
        catalog_size: int = 8421,
        user: dict[str, object] | None = None,
        pending: PendingFeedback | None = None,
        history: list[HistoryItem] | None = None,
        cities: list[CityVariant] | None = None,
        deleted_counts: dict[str, int] | None = None,
    ) -> None:
        self.catalog_size = catalog_size
        self.user = (
            user
            if user is not None
            else {
                "user_id": "web:local",
                "source": "web",
                "consent_at": "2026-11-28T18:00:00Z",
                "city": "Москва",
                "latitude": 55.75,
                "longitude": 37.62,
                "created_at": "2026-11-28T18:00:00Z",
            }
        )
        self.pending = pending
        self.history = list(history or [])
        self.cities = list(cities or [])
        self.deleted_counts = deleted_counts or {
            "user_ratings": 12,
            "user_choices": 3,
            "sessions": 1,
            "users": 1,
        }
        self.saved_settings: list[tuple[str, str, float, float]] = []
        self.history_limits: list[int] = []
        self.calls: list[str] = []

    def get_user(self, user_id: str) -> dict[str, object] | None:
        self.calls.append("get_user")
        return dict(self.user) if self.user is not None else None

    def get_pending_feedback(self, user_id: str) -> PendingFeedback | None:
        self.calls.append("get_pending_feedback")
        return self.pending

    def get_history(self, user_id: str, limit: int = 50) -> list[HistoryItem]:
        self.calls.append("get_history")
        self.history_limits.append(limit)
        return self.history[:limit]

    def resolve_city(self, name: str) -> list[CityVariant]:
        self.calls.append("resolve_city")
        query = " ".join(name.lower().replace("ё", "е").split())
        return [
            city
            for city in self.cities
            if query in " ".join(city.name.lower().replace("ё", "е").split())
        ]

    def save_user_settings(
        self, user_id: str, city: str, latitude: float, longitude: float
    ) -> None:
        self.calls.append("save_user_settings")
        self.saved_settings.append((user_id, city, latitude, longitude))
        if self.user is not None:
            self.user = {**self.user, "city": city, "latitude": latitude, "longitude": longitude}

    def delete_user_data(self, user_id: str) -> dict[str, dict[str, int]]:
        self.calls.append("delete_user_data")
        return {"deleted_counts": dict(self.deleted_counts)}

    def get_catalog_size(self) -> int:
        self.calls.append("get_catalog_size")
        return self.catalog_size


class StubOrchestrator:
    """`OrchestratorPort`: ответ, шаги `progress`, занятость и тайм-аут.

    * `response` — `AgentResponse` хода (по умолчанию пример ui/130);
    * `steps` — события `progress`, по умолчанию `classify → tool → check`;
    * `busy` — ответ `is_turn_active` до хода; во время хода занятость
      возвращается по флагу `_active` (для проверки `409` во время потока);
    * `gate` — `asyncio.Event`, который ход ждёт после `progress`;
    * `delay` — пауза перед ответом (проверка тайм-аута).
    """

    def __init__(
        self,
        *,
        response: AgentResponse | None = None,
        steps: tuple[tuple[str, str], ...] | None = None,
        busy: bool = False,
        delay: float = 0.0,
        gate: asyncio.Event | None = None,
        consent_response: AgentResponse | None = None,
        fail_with: BaseException | None = None,
    ) -> None:
        self.response = response or confirmation_response()
        self.steps = PROGRESS_STEPS if steps is None else steps
        self.busy = busy
        self.delay = delay
        self.gate = gate
        self.consent_response = consent_response or AgentResponse(
            type="question",
            text="Спасибо. В каком городе вы смотрите кино?",
            movies=[],
            trace=[],
            stage="onboarding",
            error_code=None,
        )
        self.fail_with = fail_with
        self.turns: list[dict[str, Any]] = []
        self.consent_calls: list[tuple[str, bool]] = []
        self.started = asyncio.Event()
        self._active = False

    async def handle_user_turn(
        self,
        user_id: str,
        message: str,
        movie_id: int | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> AgentResponse:
        self._active = True
        self.started.set()
        self.turns.append({"user_id": user_id, "message": message, "movie_id": movie_id})
        try:
            for step, text in self.steps:
                if on_progress is not None:
                    on_progress(step, text)
                await asyncio.sleep(0)
            if self.gate is not None:
                await self.gate.wait()
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail_with is not None:
                raise self.fail_with
            return self.response
        finally:
            self._active = False

    async def set_consent(self, user_id: str, accepted: bool) -> AgentResponse:
        self.consent_calls.append((user_id, accepted))
        return self.consent_response

    def is_turn_active(self, user_id: str) -> bool:
        return self.busy or self._active


def city(
    name: str,
    region: str | None = None,
    country: str = "Россия",
    latitude: float = 55.79,
    longitude: float = 49.12,
) -> CityVariant:
    """Вариант города для `resolve_city` (data/130 §4.12)."""
    return CityVariant(
        name=name,
        region=region,
        country=country,
        latitude=latitude,
        longitude=longitude,
    )
