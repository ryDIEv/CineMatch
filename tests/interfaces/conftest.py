"""Приспособления для тестов API-слоя — ui/130, ui/140.

`app` собирается `create_app()` без запуска lifespan: тесты не должны требовать
ключей и миграций. Настройки (`AGENT_TIMEOUT_S`) кладутся в `app.state`, данные
и оркестратор подменяются через `app.dependency_overrides` — ровно так же
поступает стенд `run_stub_server.py`.

`read_sse` разбирает тело `text/event-stream` на пары `event`/`data`, чтобы
проверять порядок `progress… → response`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cinematch.interfaces.api.app import create_app
from cinematch.interfaces.api.dependencies import get_agent_timeout_s, get_data, get_orchestrator

from .stubs import StubData, StubOrchestrator


@dataclass
class SseEvent:
    """Событие потока: имя и разобранный `data`."""

    event: str
    data: dict

    @property
    def step(self) -> str | None:
        return self.data.get("step")

    @property
    def code(self) -> str | None:
        return self.data.get("code")


def read_sse(body: str) -> list[SseEvent]:
    """Разобрать `text/event-stream` на события в порядке отправки."""
    events: list[SseEvent] = []
    name: str | None = None
    data: list[str] = []
    for raw in body.replace("\r\n", "\n").split("\n"):
        if raw.startswith("event:"):
            name = raw.removeprefix("event:").strip()
        elif raw.startswith("data:"):
            data.append(raw.removeprefix("data:").strip())
        elif not raw.strip() and name is not None:
            events.append(SseEvent(event=name, data=json.loads("\n".join(data)) if data else {}))
            name, data = None, []
    if name is not None:
        events.append(SseEvent(event=name, data=json.loads("\n".join(data)) if data else {}))
    return events


@pytest.fixture
def stub_data() -> StubData:
    """Заглушка модуля данных — `DataPort`."""
    return StubData()


@pytest.fixture
def stub_orchestrator() -> StubOrchestrator:
    """Заглушка модуля агентов — `OrchestratorPort`."""
    return StubOrchestrator()


@pytest.fixture
def api_app(stub_data: StubData, stub_orchestrator: StubOrchestrator) -> FastAPI:
    """Приложение с подменёнными зависимостями, без запуска lifespan."""
    application = create_app()
    # `AGENT_TIMEOUT_S` берётся из настроек старта (config.md §1); в тестах —
    # без чтения `.env` и без проверки соседних тайм-аутов.
    application.state.settings = SimpleNamespace(agent_timeout_s=60, user_id="web:local")
    application.dependency_overrides[get_data] = lambda: stub_data
    application.dependency_overrides[get_orchestrator] = lambda: stub_orchestrator
    application.dependency_overrides[get_agent_timeout_s] = lambda: 60
    return application


@pytest.fixture
def client(api_app: FastAPI) -> Iterator[TestClient]:
    """Клиент без `with`: вход в контекст запускает lifespan (см. test_lifespan)."""
    yield TestClient(api_app)
