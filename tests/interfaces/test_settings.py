"""`PUT /api/v1/settings` — ui/130, data/130 §4.13."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cinematch.overall.errors import USER_MESSAGES, ErrorCode

from .stubs import StubData, city


def test_settings_saves_resolved_city(client: TestClient, stub_data: StubData) -> None:
    stub_data.cities = [city("Казань", "Татарстан")]

    response = client.put(
        "/api/v1/settings",
        json={"city": "Казань", "latitude": 55.79, "longitude": 49.12},
    )

    assert response.status_code == 200
    assert response.json() == {"city": "Казань", "latitude": 55.79, "longitude": 49.12}
    assert stub_data.saved_settings == [("web:local", "Казань", 55.79, 49.12)]


def test_settings_unknown_city_is_404(client: TestClient, stub_data: StubData) -> None:
    stub_data.cities = [city("Казань", "Татарстан")]

    response = client.put(
        "/api/v1/settings",
        json={"city": "Атлантида", "latitude": 0.0, "longitude": 0.0},
    )

    assert response.status_code == 404
    assert response.json() == {
        "code": "CITY_NOT_FOUND",
        "message": USER_MESSAGES[ErrorCode.CITY_NOT_FOUND],
    }
    assert stub_data.saved_settings == []


def test_settings_accepts_interface_label(client: TestClient, stub_data: StubData) -> None:
    """Интерфейс подписывает вариант «Казань, Татарстан» (ui/130) — подпись принимается."""
    stub_data.cities = [city("Казань", "Татарстан")]

    response = client.put(
        "/api/v1/settings",
        json={"city": "Казань, Татарстан", "latitude": 55.79, "longitude": 49.12},
    )

    assert response.status_code == 200
    assert response.json()["city"] == "Казань"


def test_settings_separates_same_name_cities(client: TestClient, stub_data: StubData) -> None:
    """Одноимённые города различаются координатами — ближайший вариант побеждает."""
    north = city("Кировск", "Мурманская область", latitude=67.61, longitude=33.67)
    south = city("Кировск", "Ленинградская область", latitude=59.87, longitude=30.99)
    stub_data.cities = [north, south]

    response = client.put(
        "/api/v1/settings",
        json={"city": "Кировск", "latitude": 59.87, "longitude": 30.99},
    )

    assert response.status_code == 200
    assert response.json()["latitude"] == 59.87
    assert stub_data.saved_settings == [("web:local", "Кировск", 59.87, 30.99)]


def test_settings_unknown_city_text_is_verbatim() -> None:
    assert USER_MESSAGES[ErrorCode.CITY_NOT_FOUND] == (
        "Не нашёл такой город. Напишите название ещё раз."
    )
