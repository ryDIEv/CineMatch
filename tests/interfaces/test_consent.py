"""`POST /api/v1/consent` — ui/130, agents/130 §2."""

from __future__ import annotations

from fastapi.testclient import TestClient

from .stubs import StubOrchestrator


def test_consent_true_is_passed_to_orchestrator(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    response = client.post("/api/v1/consent", json={"accepted": True})

    assert response.status_code == 200
    body = response.json()
    assert body["contract_version"] == "0.4.0"
    assert body["type"] == "question"
    assert stub_orchestrator.consent_calls == [("web:local", True)]


def test_consent_false_shows_rules_again(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    response = client.post("/api/v1/consent", json={"accepted": False})

    assert response.status_code == 200
    assert stub_orchestrator.consent_calls == [("web:local", False)]


def test_consent_requires_accepted_field(client: TestClient) -> None:
    assert client.post("/api/v1/consent", json={}).status_code == 422
