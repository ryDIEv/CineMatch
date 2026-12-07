"""Сквозной подбор на настоящей модели и реальной базе — build.md §4, 160 §7.

Один путь демонстрации из
[замечаний проверки № 2](../../docs/reviews/2026-11-23-review-2.md):
согласие → город → свободная фраза, набранная рукой → три карточки из
загруженного каталога с трассой вызовов инструментов. Модель — RouterAI из
`.env`, каталог — фикстура `tests/fixtures/seed_movies.json` (ADR-042), база —
временная SQLite с миграцией `0001_initial` (data/120 §9).

Сеть ограничена двумя адресами: модель (`LLM_BASE_URL`) и Open-Meteo через
`httpx.MockTransport`, как в `tests/data/conftest.py`. Остальной набор тестов
модель подменяет (`tests/agents/conftest.py`), поэтому метка `llm` и
`addopts = "-q -m 'not llm'"`: прогон — `uv run pytest -m llm` при ключах
в `.env`.

Проверяется то, что нельзя проверить на заглушке: модель действительно
пользуется инструментами, фильмы приходят из базы, а журнал не содержит
секретов и текста сообщения. От `test_orchestrator_llm.py` отличается базой:
там модели подменён модуль данных (`FakeDataModule`), а здесь путь идёт через
`cinematch.data.api` — SQLite, `find_movies`, погоду с мок-транспортом.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic_ai.models import override_allow_model_requests
from sqlalchemy.orm import sessionmaker

from cinematch.agents.orchestrator import PROFILE_STEP, Orchestrator
from cinematch.agents.prompt_loader import PromptLibrary, load_prompts
from cinematch.data import api as data_api
from cinematch.data import db
from cinematch.data.api import runtime
from cinematch.data.clients.weather import WeatherClient
from cinematch.data.db import init_database
from cinematch.data.models import Movie, User
from cinematch.overall.config import ConfigError, Settings, load_settings
from cinematch.overall.contracts import AgentResponse
from cinematch.overall.logging import ENVELOPE_FIELDS
from tests.data.conftest import TEST_USER, load_seed
from tests.data.external import WeatherMock, city

pytestmark = pytest.mark.llm

# Свободная фраза, а не подготовленная реплика: контекст вечера, запрет жанра
# и явная просьба о подборке — так модель не задаёт уточняющий вопрос.
FREE_PHRASE = (
    "Устал после работы, вечером буду один, есть полтора часа. "
    "Подбери три фильма, только без ужасов."
)

# Если модель всё же решила уточнить, второй ход закрывает вопрос. Больше
# попыток не делаем: неответ модели — это дефект, а не повод переспрашивать.
FOLLOW_UP = "Да, всё верно — подбери три фильма, пожалуйста."

# Запрещённый пользователем жанр: он не должен попасть ни в одну карточку
# (contracts §5, п. 7) — реестр инструментов добавляет запрет сам (ADR-051).
FORBIDDEN_GENRE = "Ужасы"


@pytest.fixture(scope="module")
def live_settings() -> Settings:
    """Настройки с ключом RouterAI; без ключа набор пропускается.

    Фикстура модульная намеренно: `tests/conftest.py` подменяет `.env` только
    на время теста, а модульная фикстура создаётся раньше — поэтому читается
    настоящий файл разработчика, и без ключей набор честно пропускается.
    """
    try:
        return load_settings()
    except ConfigError as error:
        pytest.skip(f"нужен ключ RouterAI в .env: {error}")


@pytest.fixture
def database(tmp_path: Path) -> Iterator[None]:
    """Временная база со схемой из миграции, каталогом и чистым `users`.

    `load_seed` вставляет каталог и пользователя с согласием и городом
    (tests/data/conftest.py); для пути демонстрации визит начинается с
    согласия, поэтому пользователь удаляется — каталог остаётся.

    Движок после теста освобождается: модуль данных держит его в глобальной
    переменной (`cinematch.data.db`), и следующий тест должен получить свой.
    """
    path = tmp_path / "cinematch.db"
    init_database(path)
    engine = db.get_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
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
def open_meteo(monkeypatch: pytest.MonkeyPatch) -> WeatherMock:
    """Погода и геокодирование без сети: `httpx.MockTransport` (ts-db).

    Погода — подсказка тона, а не фильтр (ADR-036), поэтому достаточно
    дождливого прогноза по умолчанию на координаты Москвы из фикстуры.
    """
    mock = WeatherMock()
    mock.geocoding["москва"] = [city("Москва")]
    client = WeatherClient(transport=mock.transport())
    monkeypatch.setattr(runtime, "_weather_client", client)
    return mock


@pytest.fixture(scope="module")
def prompts() -> PromptLibrary:
    """Все промпты, прочитанные из `cinematch/agents/prompts/` (build.md §3)."""
    return load_prompts()


def _orchestrator(settings: Settings, prompts: PromptLibrary) -> Orchestrator:
    """Оркестратор с настоящей моделью и тайм-аутом хода из конфигурации."""
    return Orchestrator(
        data=data_api,
        prompts=prompts,
        settings=settings,
        turn_timeout_s=settings.turn_timeout_s,
    )


def _journal(out: str) -> list[dict]:
    """Записи журнала из перехваченного вывода: одна строка JSON на событие."""
    records: list[dict] = []
    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def _catalog_ids() -> set[int]:
    """Идентификаторы фильмов, фактически лежащих в базе (data/130 §4.4)."""
    with db.session_scope() as session:
        return {movie.id for movie in session.query(Movie).all()}


def _check_cards(response: AgentResponse) -> None:
    """Три карточки из каталога с объяснениями — contracts §5."""
    assert response.type == "recommendations", response.text
    assert response.error_code is None
    assert response.stage == "dialog"
    assert response.contract_version == "0.4.0"
    assert len(response.movies) == 3, [movie.title for movie in response.movies]
    assert len({movie.movie_id for movie in response.movies}) == 3
    catalog = _catalog_ids()
    for movie in response.movies:
        assert movie.movie_id in catalog, movie.title
        assert movie.title.strip()
        assert movie.reason.strip()
        assert len(movie.reason) <= 240


def _check_trace(response: AgentResponse) -> None:
    """Профиль подставляет код, поиск — вызов инструмента."""
    assert response.trace[0].step == PROFILE_STEP.step
    search = [step for step in response.trace if step.step == "Поиск"]
    assert search, [(step.step, step.action) for step in response.trace]
    assert any(step.action.startswith("find_movies(") for step in search)
    assert all(step.summary.startswith("найдено ") for step in search)
    if any("ужас" in step.summary.lower() for step in response.trace):
        assert all(FORBIDDEN_GENRE not in movie.genres for movie in response.movies)


def _check_progress(events: list[tuple[str, str]]) -> None:
    """События хода: `classify` первым, затем инструменты, затем проверка."""
    assert events, "событий progress нет"
    assert events[0][0] == "classify"
    assert all(step in {"classify", "tool", "check"} for step, _text in events)


def _check_journal(out: str, settings: Settings) -> None:
    """Журнал: конверт, расход модели, отсутствие секретов и текста сообщения."""
    records = _journal(out)
    assert records, "журнал пуст"
    for record in records:
        for field in ENVELOPE_FIELDS:
            assert field in record, f"в записи {record.get('event')} нет поля {field}"
        assert record["schema_version"] == 1
    turns = [record for record in records if record["event"] == "turn"]
    assert turns, "запись turn не сделана"
    payload = turns[-1]["payload"]
    assert payload["model_calls"] > 0
    assert payload["tokens_in"] > 0
    assert payload["tokens_out"] > 0
    assert payload["result"] == "recommendations"
    assert settings.llm_api_key and settings.llm_api_key not in out
    assert settings.tmdb_api_key and settings.tmdb_api_key not in out
    assert FREE_PHRASE not in out


async def test_full_selection_on_live_model(
    live_settings: Settings,
    prompts: PromptLibrary,
    database: None,
    open_meteo: WeatherMock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Согласие → город → свободная фраза дают три фильма из каталога.

    Трасса содержит вызовы инструментов, в журнале есть `turn` с расходом
    модели и нет ни ключей, ни текста сообщения (NFR-AG-08, NFR-AG-13).
    """
    capsys.readouterr()
    orchestrator = _orchestrator(live_settings, prompts)
    events: list[tuple[str, str]] = []

    def on_progress(step: str, text: str) -> None:
        events.append((step, text))

    with override_allow_model_requests(True):
        # Согласие кнопкой: модель на этом этапе не вызывается (ADR-033).
        greeting = await orchestrator.handle_user_turn(TEST_USER, "/start")
        assert greeting.type == "consent", greeting.text
        accepted = await orchestrator.set_consent(TEST_USER, True)
        assert accepted.type == "question"
        assert accepted.stage == "onboarding"
        # Город: `resolve_city` идёт в мок Open-Meteo, модель не участвует.
        saved = await orchestrator.handle_user_turn(TEST_USER, "Москва")
        assert saved.stage == "dialog", saved.text

        response: AgentResponse | None = None
        for message in (FREE_PHRASE, FOLLOW_UP):
            response = await orchestrator.handle_user_turn(
                TEST_USER, message, on_progress=on_progress
            )
            if response.type == "recommendations":
                break

    assert response is not None
    _check_cards(response)
    _check_trace(response)
    _check_progress(events)
    _check_journal(capsys.readouterr().out, live_settings)
