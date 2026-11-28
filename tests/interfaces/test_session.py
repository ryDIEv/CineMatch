"""`GET /api/v1/session` — ui/130."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cinematch.data.schemas import PendingFeedback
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


def test_session_returns_consent_city_and_pending(client: TestClient) -> None:
    response = client.get("/api/v1/session")

    assert response.status_code == 200
    assert response.json() == {
        "consent": True,
        "city": "Москва",
        "has_pending_feedback": False,
    }


def test_session_without_user_is_empty(client: TestClient, stub_data: StubData) -> None:
    stub_data.user = None

    body = client.get("/api/v1/session").json()

    assert body == {"consent": False, "city": None, "has_pending_feedback": False}


def test_session_reports_pending_feedback(client: TestClient, stub_data: StubData) -> None:
    stub_data.pending = PendingFeedback(
        choice_id=3, movie=MOVIE, chosen_at="2026-11-28T18:00:00Z"
    )

    assert client.get("/api/v1/session").json()["has_pending_feedback"] is True
