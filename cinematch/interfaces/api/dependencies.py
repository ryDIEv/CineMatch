"""Зависимости API-слоя: модуль данных, оркестратор, тайм-аут хода.

Порты описывают ровно те функции, которые API-слой вызывает по документам:

* `DataPort` — data/130 §4.10–4.17 и §4.20;
* `OrchestratorPort` — agents/130 §1–2 и `is_turn_active` (ui/130: «API-слой
  не создаёт свой lock: он спрашивает у оркестратора, занят ли пользователь»).

Зависимости подменяются в тестах через `app.dependency_overrides`
(tests/interfaces/stubs.py) и на стенде tests/interfaces/run_stub_server.py.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from fastapi import Request

from cinematch.data.schemas import HistoryItem, PendingFeedback
from cinematch.overall.config import DEFAULT_AGENT_TIMEOUT_S
from cinematch.overall.contracts import AgentResponse, CityVariant

type ProgressFn = Callable[[str, str], None]


class DataPort(Protocol):
    """Функции модуля данных, которые нужны API-слою — data/130 §4.10–4.17, §4.20."""

    def get_user(self, user_id: str) -> dict[str, object] | None: ...

    def get_pending_feedback(self, user_id: str) -> PendingFeedback | None: ...

    def get_history(self, user_id: str, limit: int = 50) -> list[HistoryItem]: ...

    def resolve_city(self, name: str) -> list[CityVariant]: ...

    def save_user_settings(
        self, user_id: str, city: str, latitude: float, longitude: float
    ) -> None: ...

    def delete_user_data(self, user_id: str) -> dict[str, dict[str, int]]: ...

    def get_catalog_size(self) -> int: ...


class OrchestratorPort(Protocol):
    """Функции модуля агентов, которые нужны API-слою — agents/130 §1–2."""

    async def handle_user_turn(
        self,
        user_id: str,
        message: str,
        movie_id: int | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AgentResponse: ...

    async def set_consent(self, user_id: str, accepted: bool) -> AgentResponse: ...

    def is_turn_active(self, user_id: str) -> bool: ...


def get_data() -> DataPort:
    """Модуль данных процесса — `cinematch.data.api` (data/130 §1)."""
    from cinematch.data import api

    return api


def get_orchestrator() -> OrchestratorPort:
    """Модуль агентов процесса — `cinematch.agents.orchestrator`.

    Импорт намеренно ленивый: модуль агентов тянет модуль данных. Ошибка
    импорта не подменяется заглушкой — сервер падает при старте, потому что
    без оркестратора `/messages` и `/consent` работать не могут, а молча
    возвращать `RuntimeError` на каждый ход хуже честного падения (ADR-046).
    """
    from cinematch.agents import orchestrator

    return orchestrator


def get_agent_timeout_s(request: Request) -> int:
    """`AGENT_TIMEOUT_S` из настроек старта, иначе значение config.md §1."""
    settings = getattr(request.app.state, "settings", None)
    value = getattr(settings, "agent_timeout_s", None)
    return value if value is not None else DEFAULT_AGENT_TIMEOUT_S
