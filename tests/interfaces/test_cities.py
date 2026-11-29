"""`GET /api/v1/cities` — ui/130, data/130 §4.12."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cinematch.overall.errors import USER_MESSAGES, ErrorCode

from .stubs import StubData, city


def test_cities_returns_variants(client: TestClient, stub_data: StubData) -> None:
    stub_data.cities = [city("Казань", "Татарстан")]

    response = client.get("/api/v1/cities", params={"query": "каз"})

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "name": "Казань",
                "region": "Татарстан",
                "country": "Россия",
                "latitude": 55.79,
                "longitude": 49.12,
            }
        ]
    }


def test_cities_unknown_city_is_empty_list(client: TestClient, stub_data: StubData) -> None:
    stub_data.cities = [city("Казань", "Татарстан")]

    response = client.get("/api/v1/cities", params={"query": "Атлантида"})

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_cities_empty_query_skips_lookup(client: TestClient, stub_data: StubData) -> None:
    """Пустой ввод — пустой список и подсказка, без `resolve_city` (ui/130)."""
    response = client.get("/api/v1/cities", params={"query": "   "})

    assert response.status_code == 200
    assert response.json() == {"items": []}
    assert "resolve_city" not in stub_data.calls


def test_cities_without_query_is_empty_list(client: TestClient, stub_data: StubData) -> None:
    response = client.get("/api/v1/cities")

    assert response.status_code == 200
    assert response.json() == {"items": []}
    assert "resolve_city" not in stub_data.calls


def test_cities_too_long_query_is_not_shown_as_city_error(client: TestClient) -> None:
    """Предел `100` символов — data/130 §4.12; `CITY_NOT_FOUND` здесь не используется."""
    response = client.get("/api/v1/cities", params={"query": "я" * 101})

    assert response.status_code == 422
    assert response.json().get("code") != str(ErrorCode.CITY_NOT_FOUND)
    assert USER_MESSAGES[ErrorCode.CITY_NOT_FOUND] not in response.text
