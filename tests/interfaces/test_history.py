"""`GET /api/v1/history` — ui/130, data/130 §4.16."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cinematch.data.schemas import HistoryItem
from cinematch.overall.contracts import MovieCard

from .stubs import StubData

MOVIE = MovieCard(
    movie_id=205,
    tmdb_id=1,
    title="Двое и собака",
    year=2016,
    runtime=96,
    rating=7.4,
    vote_count=1200,
    age_rating="12+",
    genres=["Драма"],
    poster_url=None,
)


def test_history_returns_items(client: TestClient, stub_data: StubData) -> None:
    stub_data.history = [
        HistoryItem(kind="rating", movie=MOVIE, rating=9, at="2026-11-28T18:00:00Z")
    ]

    response = client.get("/api/v1/history")

    assert response.status_code == 200
    body = response.json()
    assert [item["kind"] for item in body["items"]] == ["rating"]
    assert body["items"][0]["movie"]["movie_id"] == 205


def test_history_empty_list(client: TestClient) -> None:
    assert client.get("/api/v1/history").json() == {"items": []}


def test_history_passes_limit(client: TestClient, stub_data: StubData) -> None:
    client.get("/api/v1/history?limit=5")

    assert stub_data.history_limits == [5]


def test_history_rejects_out_of_range_limit(client: TestClient) -> None:
    """Предел `1…50` — data/130 §4.16; за его границей — 422, без новых кодов."""
    assert client.get("/api/v1/history?limit=0").status_code == 422
    assert client.get("/api/v1/history?limit=51").status_code == 422
