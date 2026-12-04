"""Сборка приложения: маршруты `/api/v1` и служебные пути — ui/130."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cinematch.interfaces.api.app import create_app
from cinematch.interfaces.api.dependencies import get_data, get_orchestrator
from cinematch.interfaces.api.routes import api_router
from cinematch.overall.errors import USER_MESSAGES, ErrorCode, ServiceError

from .stubs import StubData, StubOrchestrator

EXPECTED_PATHS = {
    "/api/v1/health",
    "/api/v1/session",
    "/api/v1/consent",
    "/api/v1/messages",
    "/api/v1/history",
    "/api/v1/cities",
    "/api/v1/settings",
    "/api/v1/me",
}


def test_all_ui_130_paths_are_registered(client: TestClient) -> None:
    schema = client.get("/api/openapi.json").json()

    assert set(schema["paths"]) == EXPECTED_PATHS


def test_orchestrator_dependency_returns_agents_module() -> None:
    """`get_orchestrator()` отдаёт модуль агентов, а не заглушку."""
    from cinematch.agents import orchestrator

    assert get_orchestrator() is orchestrator


def test_missing_orchestrator_stub_is_removed() -> None:
    """Заглушки на время стыка нет: ошибка импорта роняет старт, а не ход."""
    from cinematch.interfaces.api import dependencies

    assert not hasattr(dependencies, "_MissingOrchestrator")


def test_router_has_api_prefix() -> None:
    assert api_router.prefix == "/api/v1"


def test_docs_are_served_under_api(client: TestClient) -> None:
    assert client.get("/api/docs").status_code == 200


def test_health_uses_data_dependency(client: TestClient, stub_data: StubData) -> None:
    stub_data.catalog_size = 8421

    assert client.get("/api/v1/health").json() == {"status": "ok", "catalog_size": 8421}


def test_unknown_path_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/unknown").status_code == 404


def test_orchestrator_dependency_is_used(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    """Согласие идёт через `OrchestratorPort`, а не напрямую в модуль агентов."""
    client.post("/api/v1/consent", json={"accepted": True})

    assert stub_orchestrator.consent_calls


class UnavailableData(StubData):
    """Модуль данных, у которого база недоступна (data/130 §6)."""

    def get_user(self, user_id: str) -> dict[str, object] | None:
        raise ServiceError(ErrorCode.DATA_UNAVAILABLE)


def test_data_unavailable_is_503_with_contract_text() -> None:
    """`ServiceError(DATA_UNAVAILABLE)` без потока — 503, код и текст contracts §6."""
    application = create_app()
    broken = UnavailableData()
    application.dependency_overrides[get_data] = lambda: broken
    client = TestClient(application)

    response = client.get("/api/v1/session")

    assert response.status_code == 503
    assert response.json() == {
        "code": "DATA_UNAVAILABLE",
        "message": USER_MESSAGES[ErrorCode.DATA_UNAVAILABLE],
    }
