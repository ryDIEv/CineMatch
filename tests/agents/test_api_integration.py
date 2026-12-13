"""Стык API-слоя и модуля агентов: реальный оркестратор, реальная база.

Проверяется то, что нельзя увидеть в тестах на заглушках (`tests/interfaces/
stubs.py`): API-слой вызывает именно `handle_user_turn` и `set_consent`
(agents/130 §1–2), передаёт `on_progress` и складывает события в SSE в порядке
`progress… → response` (ui/130, ui/146 §1), а оркестратор ходит в
`cinematch.data.api`, а не в заглушку.

Модель подменена `FunctionModel`: сеть в этом наборе запрещена
(`tests/agents/conftest.py`). Путь тот же, что в браузере: `/start` → согласие
→ город → свободная фраза.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents import orchestrator as orchestrator_module
from cinematch.agents.llm import LlmModels
from cinematch.agents.orchestrator import Orchestrator
from cinematch.agents.prompt_loader import load_prompts
from cinematch.data import api as data_api
from cinematch.data import db
from cinematch.data.api import runtime
from cinematch.data.clients.weather import WeatherClient
from cinematch.data.db import init_database
from cinematch.data.models import Movie, User
from cinematch.interfaces.api.app import create_app
from cinematch.overall.contracts import MovieCard
from tests.data.conftest import TEST_USER, load_seed
from tests.data.external import WeatherMock, city
from tests.interfaces.conftest import read_sse

PHRASE = "Устал, вечером один, есть полтора часа. Подбери три фильма, только без ужасов."
MESSAGE_URL = "/api/v1/messages"

# Подсказка о нажатии на карточку — отдельная часть системного сообщения
# (agents/130 §1). При наличии истории Pydantic AI переносит все системные
# тексты в `ModelRequest.instructions`, поэтому ищем в двух местах.
CARD_HINT = "Человек нажал карточку фильма"
CARD_ID = re.compile(r"movie_id=(\d+)")


def _fields(info: AgentInfo) -> dict:
    """Схема полей структурированного ответа текущего агента."""
    return info.output_tools[0].parameters_json_schema.get("properties", {})


def _found(messages: list[ModelMessage]) -> list:
    """Карточки из результатов `find_movies` этого хода."""
    cards: list = []
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart) and isinstance(part.content, list):
                cards.extend(item for item in part.content if hasattr(item, "movie_id"))
    return cards


def _saved_choice(messages: list[ModelMessage]) -> bool:
    """Был ли в ходе вызов `save_choice` — ответ на нажатие карточки."""
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart) and part.tool_name == "save_choice":
                return True
    return False


def _card_hint(messages: list[ModelMessage]) -> int | None:
    """`movie_id` из подсказки о нажатии на карточку (agents/130 §1)."""
    chunks: list[str] = []
    for message in messages:
        chunks.append(str(getattr(message, "instructions", "") or ""))
        for part in message.parts:
            content = getattr(part, "content", "")
            if isinstance(content, str):
                chunks.append(content)
    for text in chunks:
        if CARD_HINT in text:
            # Название фильма в подсказке может содержать цифры — берём именно `movie_id`.
            found = CARD_ID.search(text)
            if found:
                return int(found.group(1))
    return None


def _context_response(name: str) -> ModelResponse:
    """Ответ `extract_context`: контекст вечера (125 §5)."""
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name=name,
                args={
                    "mood": "tired",
                    "energy": "low",
                    "available_minutes": 90,
                    "company": "alone",
                    "genre_avoid": ["Ужасы"],
                },
            )
        ]
    )


def _classifier_response(name: str) -> ModelResponse:
    """Ответ классификатора: запрос о кино (125 §3)."""
    return ModelResponse(parts=[ToolCallPart(tool_name=name, args={"response": "cinema"})])


def _choice_response(name: str, hint: int, saved: bool) -> ModelResponse:
    """Нажатие на карточку: `save_choice` или подтверждение выбора."""
    if not saved:
        return ModelResponse(parts=[ToolCallPart(tool_name="save_choice", args={"movie_id": hint})])
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name=name,
                args={
                    "kind": "confirmation",
                    "text": "Хороший выбор на вечер.",
                    "movie_ids": [],
                    "reasons": [],
                },
            )
        ]
    )


def _find_response(name: str) -> ModelResponse:
    """Ответ без карточек: запрос подборки."""
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name="find_movies",
                args={"genres": ["Драма", "Комедия"], "max_runtime": 90},
            )
        ]
    )


def _recommendation_response(name: str, cards: list[MovieCard]) -> ModelResponse:
    """Ответ по найденным карточкам: ровно три фильма."""
    ids = [card.movie_id for card in cards[:3]]
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name=name,
                args={
                    "kind": "recommendations",
                    "text": "Вот три спокойных фильма до полутора часов:",
                    "movie_ids": ids,
                    "reasons": ["Спокойное кино на вечер." for _ in ids],
                },
            )
        ]
    )


def _respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Сценарий модели: контекст → классификация → поиск → выбор → ответ."""
    name = info.output_tools[0].name
    fields = _fields(info)
    if "mood" in fields:
        return _context_response(name)
    if "response" in fields:
        return _classifier_response(name)
    hint = _card_hint(messages)
    if hint is not None:
        return _choice_response(name, hint, saved=_saved_choice(messages))
    cards = _found(messages)
    if not cards:
        return _find_response(name)
    return _recommendation_response(name, cards)


def _model() -> FunctionModel:
    """Сценарий модели для интеграционного теста API."""
    return FunctionModel(_respond)


@pytest.fixture
def database(tmp_path: Path) -> Iterator[None]:
    """Временная база: схема из миграции и каталог, без пользователя.

    `load_seed` создаёт пользователя с согласием и городом
    (tests/data/conftest.py); путь начинается с согласия, поэтому пользователь
    удаляется, а каталог остаётся.
    """
    path = tmp_path / "cinematch.db"
    init_database(path)
    engine = db.get_engine()
    factory = db.get_session_factory()
    session = factory()
    try:
        load_seed(session)
        session.query(User).delete()
        session.commit()
    finally:
        session.close()
    try:
        yield
    finally:
        db._engine = None
        db._session_factory = None
        db._configured_path = None
        engine.dispose()


@pytest.fixture
def weather(monkeypatch: pytest.MonkeyPatch) -> WeatherMock:
    """Погода и геокодирование без сети: транспорт `httpx.MockTransport`."""
    mock = WeatherMock()
    mock.geocoding["москва"] = [city("Москва")]
    client = WeatherClient(transport=mock.transport())
    monkeypatch.setattr(runtime, "_weather_client", client)
    return mock


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, database: None, weather: WeatherMock) -> FastAPI:
    """Приложение с настоящим оркестратором на месте зависимости API-слоя.

    `get_orchestrator()` возвращает модуль `cinematch.agents.orchestrator`; его
    `default_orchestrator()` строит оркестратор на `cinematch.data.api`. Модель
    подменяется здесь же: ключей и сети в наборе нет.
    """
    real = Orchestrator(
        data=data_api,
        prompts=load_prompts(),
        models_factory=lambda _usage: LlmModels(agent=_model(), classifier=_model()),
        turn_timeout_s=45,
    )
    monkeypatch.setattr(orchestrator_module, "_default", real)

    application = create_app()
    # Настройки старта: `AGENT_TIMEOUT_S` и `user_id` (config.md §1).
    application.state.settings = SimpleNamespace(agent_timeout_s=60, user_id=TEST_USER)
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Клиент без `with`: вход в контекст запускал бы lifespan и читал `.env`."""
    yield TestClient(app)


def _events(client: TestClient, text: str, movie_id: int | None = None) -> list:
    """Отправить сообщение и разобрать поток в порядке отправки."""
    body: dict[str, object] = {"text": text}
    if movie_id is not None:
        body["movie_id"] = movie_id
    response = client.post(MESSAGE_URL, json=body)
    assert response.status_code == 200, response.text
    return read_sse(response.text)


def test_full_path_through_api(client: TestClient) -> None:
    """`/start` → согласие → город → подбор тремя карточками из базы."""
    start = _events(client, "/start")
    assert start[-1].event == "response"
    assert start[-1].data["type"] == "consent"
    assert start[-1].data["stage"] == "consent"

    accepted = client.post("/api/v1/consent", json={"accepted": True})
    assert accepted.status_code == 200
    assert accepted.json()["stage"] == "onboarding"
    assert accepted.json()["type"] == "question"

    city_saved = _events(client, "Москва")
    assert city_saved[-1].data["stage"] == "dialog"
    assert data_api.get_user(TEST_USER)["city"] == "Москва"

    events = _events(client, PHRASE)

    # Порядок потока: `progress` до `response` (ui/146 §1, ui/130).
    names = [event.event for event in events]
    assert names[-1] == "response"
    assert set(names[:-1]) == {"progress"}
    assert events[0].step == "classify"
    assert {event.step for event in events[:-1]} <= {"classify", "tool", "check"}

    payload = events[-1].data
    assert payload["type"] == "recommendations", payload["text"]
    assert payload["error_code"] is None
    assert len(payload["movies"]) == 3

    # Карточки — из каталога базы, а не выдуманные (contracts §5).
    with db.session_scope() as session:
        catalog = {movie.id for movie in session.query(Movie).all()}
    for movie in payload["movies"]:
        assert movie["movie_id"] in catalog
        assert movie["reason"].strip()
        assert "Ужасы" not in movie["genres"]

    # Трасса: шаг профиля первым, затем поиск с параметрами хода.
    steps = [step["step"] for step in payload["trace"]]
    assert steps[0] == "Оценки"
    assert "Поиск" in steps


def test_choice_creates_pending_feedback(client: TestClient) -> None:
    """Выбор карточкой сохраняется: следующий `/start` спрашивает об оценке."""
    client.post("/api/v1/consent", json={"accepted": True})
    _events(client, "Москва")
    movies = _events(client, PHRASE)[-1].data["movies"]
    chosen = movies[0]

    # Нажатие на карточку приходит как `movie_id` (ui/130).
    reply = _events(client, chosen["title"], movie_id=chosen["movie_id"])[-1].data
    assert reply["type"] != "error", reply["text"]

    session_info = client.get("/api/v1/session").json()
    assert session_info["has_pending_feedback"] is True

    greeting = _events(client, "/start")[-1].data
    assert greeting["type"] == "feedback_question"
    assert chosen["title"] in greeting["text"]
