"""`DELETE /api/v1/me` — ui/130, data/130 §4.17."""

from __future__ import annotations

from fastapi.testclient import TestClient

from .stubs import StubData


def test_delete_me_returns_deleted_counts(client: TestClient, stub_data: StubData) -> None:
    response = client.delete("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == {
        "deleted_counts": {
            "user_ratings": 12,
            "user_choices": 3,
            "sessions": 1,
            "users": 1,
        }
    }
    assert stub_data.calls[-1] == "delete_user_data"


def test_delete_me_is_idempotent(client: TestClient, stub_data: StubData) -> None:
    stub_data.deleted_counts = {
        "user_ratings": 0,
        "user_choices": 0,
        "sessions": 0,
        "users": 0,
    }

    response = client.delete("/api/v1/me")

    assert response.status_code == 200
    assert set(response.json()["deleted_counts"]) == {
        "user_ratings",
        "user_choices",
        "sessions",
        "users",
    }
