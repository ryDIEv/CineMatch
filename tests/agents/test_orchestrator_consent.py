"""Согласие и город: этапы `consent` и `onboarding` — agents/146 §4–5, TS-AG-01."""

from __future__ import annotations

from cinematch.agents.orchestrator import (
    CITY_PROMPT,
    CONSENT_REFUSED_TEXT,
    CONSENT_TEXT,
    match_city_option,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    CityVariant,
)
from cinematch.overall.errors import USER_MESSAGES, ErrorCode
from tests.agents.orchestrator_support import (
    CITY_HINTS,
    Script,
    _orchestrator,
)
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


async def test_ts_ag_01_start_before_consent_shows_rules(
    prompts: PromptLibrary,
) -> None:
    """`/start` на первом визите — `consent` без модели (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )

    assert response.type == "consent"
    assert response.text == CONSENT_TEXT
    assert response.stage == "consent"
    assert response.movies == [] and response.trace == []
    assert script.seen == []
    assert data.calls_of("save_consent") == []
    assert data.get_user(DEFAULT_USER_ID) is None


async def test_ts_ag_01_button_consent_then_city(prompts: PromptLibrary) -> None:
    """Кнопка согласия → вопрос о городе, город → `dialog` (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)

    accepted = await orchestrator.set_consent(DEFAULT_USER_ID, True)

    assert accepted.type == "question"
    assert accepted.text == CITY_PROMPT
    assert accepted.stage == "onboarding"
    assert data.get_user(DEFAULT_USER_ID)["consent_at"]
    assert script.seen == []

    saved = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Москва")

    assert saved.type == "message"
    assert saved.text == ("Записал: Москва. Что за вечер — устали, есть время? " + CITY_HINTS)
    assert saved.stage == "dialog"
    assert data.get_user(DEFAULT_USER_ID)["city"] == "Москва"
    assert script.seen == [], "модель на онбординге не вызывается"


async def test_ts_ag_01_text_consent_does_not_call_model(
    prompts: PromptLibrary,
) -> None:
    """Текст «принимаю» разбирает `parse_consent`, модель не вызывается (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "принимаю"
    )

    assert response.type == "question"
    assert response.text == CITY_PROMPT
    assert data.get_user(DEFAULT_USER_ID)["consent_at"]
    assert script.seen == []


async def test_ts_ag_01_refusal_saves_nothing(prompts: PromptLibrary) -> None:
    """Отказ показывает правила снова и не сохраняет данные (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    assert response.type == "consent"
    assert response.text == CONSENT_REFUSED_TEXT
    assert response.stage == "consent"
    assert data.get_user(DEFAULT_USER_ID) is None
    assert script.seen == []


async def test_ts_ag_01_city_variants_are_offered(
    prompts: PromptLibrary,
) -> None:
    """Несколько городов — список «название (регион)», выбор следующим ответом."""
    data = FakeDataModule(with_user=False)
    data.cities = [
        CityVariant(
            name="Казань", region="Татарстан", country="Россия", latitude=55.79, longitude=49.12
        ),
        CityVariant(
            name="Казань",
            region="Кемеровская область",
            country="Россия",
            latitude=55.0,
            longitude=86.0,
        ),
    ]
    orchestrator = _orchestrator(data, prompts, Script())
    await orchestrator.set_consent(DEFAULT_USER_ID, True)

    offered = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Казань")

    assert offered.type == "question"
    assert "Казань (Татарстан), Казань (Кемеровская область)" in offered.text
    assert data.get_session_state(DEFAULT_USER_ID).city_options

    chosen = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "первый")

    assert chosen.text == (
        "Записал: Казань, Татарстан. Что за вечер — устали, есть время? " + CITY_HINTS
    )
    assert data.get_user(DEFAULT_USER_ID)["city"] == "Казань"
    assert data.get_session_state(DEFAULT_USER_ID).city_options == []


async def test_ts_ag_01_unknown_city_is_error_without_model(
    prompts: PromptLibrary,
) -> None:
    """Ноль вариантов — `CITY_NOT_FOUND`, этап и варианты не меняются (TS-AG-01)."""
    data = FakeDataModule(with_user=False)
    data.cities = []
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)
    await orchestrator.set_consent(DEFAULT_USER_ID, True)

    response = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "Атлантида")

    assert response.type == "error"
    assert response.error_code == str(ErrorCode.CITY_NOT_FOUND)
    assert response.text == USER_MESSAGES[ErrorCode.CITY_NOT_FOUND]
    assert response.stage == "onboarding"
    assert data.get_user(DEFAULT_USER_ID)["city"] is None
    assert script.seen == []


def test_ts_ag_01_city_option_matching() -> None:
    """Ответ сопоставляется по номеру, названию и «название, регион» — 146 §5."""
    options = [
        CityVariant(name="Казань", region="Татарстан", country="Россия", latitude=1, longitude=1),
        CityVariant(
            name="Казань", region="Кемеровская область", country="Россия", latitude=2, longitude=2
        ),
    ]

    assert match_city_option("первый", options) is options[0]
    assert match_city_option("2", options) is options[1]
    assert match_city_option("Казань, Кемеровская область", options) is options[1]
    assert match_city_option("Казань", options) is None
    assert match_city_option("Псков", options) is None
