"""`POST /api/v1/messages` — проверки до потока и порядок событий SSE (ui/130).

Проверки входа идут до открытия потока и отвечают JSON `{"code", "message"}`
с текстом contracts §6. Поток всегда идёт `progress…` → `response`/`error`
(ui/146 §1, ui/140).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cinematch.interfaces.api.dependencies import get_agent_timeout_s
from cinematch.overall.errors import USER_MESSAGES, ErrorCode

from .conftest import read_sse
from .stubs import CONFIRMATION_TEXT, StubData, StubOrchestrator, error_response_model

MESSAGE_URL = "/api/v1/messages"


def _post(client: TestClient, **body: object) -> httpx.Response:
    return client.post(MESSAGE_URL, json=body)


# --- Проверки до потока ----------------------------------------------------


def test_empty_text_is_400(client: TestClient) -> None:
    response = _post(client, text="   ")

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "code": "INVALID_INPUT",
        "message": USER_MESSAGES[ErrorCode.INVALID_INPUT],
    }


def test_too_long_text_is_400(client: TestClient) -> None:
    response = _post(client, text="я" * 1001)

    assert response.status_code == 400
    assert response.json() == {
        "code": "INPUT_TOO_LONG",
        "message": USER_MESSAGES[ErrorCode.INPUT_TOO_LONG],
    }


def test_exactly_1000_characters_is_allowed(client: TestClient) -> None:
    assert _post(client, text="я" * 1000).status_code == 200


def test_busy_turn_is_409(client: TestClient, stub_orchestrator: StubOrchestrator) -> None:
    stub_orchestrator.busy = True

    response = _post(client, text="привет")

    assert response.status_code == 409
    assert response.json() == {
        "code": "SESSION_BUSY",
        "message": USER_MESSAGES[ErrorCode.SESSION_BUSY],
    }


def test_busy_check_precedes_catalog_check(
    client: TestClient, stub_data: StubData, stub_orchestrator: StubOrchestrator
) -> None:
    """Порядок 146 §1: занятость проверяется раньше каталога."""
    stub_orchestrator.busy = True
    stub_data.catalog_size = 0

    assert _post(client, text="привет").json()["code"] == "SESSION_BUSY"


def test_empty_catalog_is_503(client: TestClient, stub_data: StubData) -> None:
    stub_data.catalog_size = 0

    response = _post(client, text="привет")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "code": "CATALOG_EMPTY",
        "message": USER_MESSAGES[ErrorCode.CATALOG_EMPTY],
    }


def test_movie_id_is_passed_to_orchestrator(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    _post(client, text="Выбираю «Двое и собака»", movie_id=205)

    assert stub_orchestrator.turns == [
        {"user_id": "web:local", "message": "Выбираю «Двое и собака»", "movie_id": 205}
    ]


# --- Поток SSE -------------------------------------------------------------


def test_stream_order_progress_then_response(client: TestClient) -> None:
    response = _post(client, text="устал, хочу на полтора часа")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = read_sse(response.text)
    assert [event.event for event in events] == [
        "progress",
        "progress",
        "progress",
        "response",
    ]
    assert [(event.step, event.data["text"]) for event in events[:3]] == [
        ("classify", "Определяю, что вы написали…"),
        ("tool", "Ищу фильмы…"),
        ("check", "Проверяю подборку…"),
    ]


def test_response_event_carries_agent_response(client: TestClient) -> None:
    events = read_sse(_post(client, text="привет").text)
    payload = events[-1].data

    assert payload["contract_version"] == "0.4.0"
    assert payload["type"] == "confirmation"
    assert payload["text"] == CONFIRMATION_TEXT
    assert payload["movies"] == []
    assert payload["trace"] == []
    assert payload["stage"] == "dialog"
    assert payload["error_code"] is None


def test_agent_error_becomes_error_event(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    """`AgentResponse(type="error")` — событие `error`, второй формат не вводится."""
    stub_orchestrator.response = error_response_model("CATALOG_EMPTY")

    events = read_sse(_post(client, text="привет").text)

    assert [event.event for event in events] == ["progress", "progress", "progress", "error"]
    assert events[-1].data == {
        "code": "CATALOG_EMPTY",
        "message": USER_MESSAGES[ErrorCode.CATALOG_EMPTY],
    }


def test_llm_error_text_is_verbatim(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    stub_orchestrator.response = error_response_model("LLM_UNAVAILABLE")

    error = read_sse(_post(client, text="привет").text)[-1]

    assert error.data["code"] == "LLM_UNAVAILABLE"
    assert error.data["message"] == (
        "Сервис подбора временно недоступен. Попробуйте через минуту."
    )


def test_session_busy_race_inside_stream_is_error_event(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    """Гонка `is_turn_active` → старт потока: занятость сообщает оркестратор.

    API-слой своего lock не создаёт (ui/130 «Блокировка»), поэтому настоящий
    `SESSION_BUSY` может прийти уже внутри потока — это `error`-событие.
    """
    stub_orchestrator.response = error_response_model("SESSION_BUSY")

    error = read_sse(_post(client, text="привет").text)[-1]

    assert error.event == "error"
    assert error.data == {
        "code": "SESSION_BUSY",
        "message": USER_MESSAGES[ErrorCode.SESSION_BUSY],
    }


def test_service_error_from_orchestrator_is_error_event(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    """`ServiceError(DATA_UNAVAILABLE)` из хода — тоже событие, а не обрыв потока."""
    from cinematch.overall.errors import ServiceError

    stub_orchestrator.fail_with = ServiceError(ErrorCode.DATA_UNAVAILABLE)

    error = read_sse(_post(client, text="привет").text)[-1]

    assert error.event == "error"
    assert error.data == {
        "code": "DATA_UNAVAILABLE",
        "message": USER_MESSAGES[ErrorCode.DATA_UNAVAILABLE],
    }


def test_timeout_becomes_agent_timeout(
    client: TestClient, stub_orchestrator: StubOrchestrator
) -> None:
    """`AGENT_TIMEOUT_S` — config.md §1; по истечении — `AGENT_TIMEOUT` в потоке."""
    stub_orchestrator.delay = 5.0
    client.app.dependency_overrides[get_agent_timeout_s] = lambda: 0.05  # type: ignore[attr-defined]

    events = read_sse(_post(client, text="привет").text)

    assert events[-1].event == "error"
    assert events[-1].data == {
        "code": "AGENT_TIMEOUT",
        "message": USER_MESSAGES[ErrorCode.AGENT_TIMEOUT],
    }


# --- Занятость во время хода ----------------------------------------------


@pytest.mark.asyncio
async def test_second_message_during_turn_is_409(
    api_app: FastAPI, stub_orchestrator: StubOrchestrator
) -> None:
    """Второй запрос во время идущего хода получает 409 (ui/130 «Блокировка»).

    Первый ход держится на `asyncio.Event`: пока он не завершён, второй запрос
    обязан получить `409` до открытия потока.
    """
    stub_orchestrator.gate = asyncio.Event()
    transport = httpx.ASGITransport(app=api_app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        first_turn = asyncio.create_task(http.post(MESSAGE_URL, json={"text": "первое"}))
        await asyncio.wait_for(stub_orchestrator.started.wait(), timeout=5)

        second = await http.post(MESSAGE_URL, json={"text": "второе"})
        assert second.status_code == 409
        assert second.json() == {
            "code": "SESSION_BUSY",
            "message": USER_MESSAGES[ErrorCode.SESSION_BUSY],
        }

        stub_orchestrator.gate.set()
        first = await asyncio.wait_for(first_turn, timeout=5)

    events = read_sse(first.text)
    assert events[-1].event == "response"
