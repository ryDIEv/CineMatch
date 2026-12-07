"""Подтверждение удаления данных — agents/146 §7, TS-AG-06."""

from __future__ import annotations

from cinematch.agents.orchestrator import (
    DELETE_CANCELLED,
    DELETE_DONE,
    DELETE_HELP,
    DELETE_PROMPT,
    looks_like_question,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    SessionState,
)
from tests.agents.orchestrator_support import (
    Script,
    _answer,
    _dialog_user,
    _orchestrator,
    _with_pending,
)
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


async def test_ts_ag_06_request_shows_confirmation(
    prompts: PromptLibrary,
) -> None:
    """Просьба удалить — `confirmation`, этап `confirm_delete` (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    script = Script(classifications=["delete_data"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "удали мои данные"
    )

    assert response.type == "confirmation"
    assert response.text == DELETE_PROMPT
    assert response.stage == "confirm_delete"
    assert data.get_session_state(DEFAULT_USER_ID).stage == "confirm_delete"
    assert data.get_user(DEFAULT_USER_ID) is not None


async def test_ts_ag_06_confirmation_deletes_data(
    prompts: PromptLibrary,
) -> None:
    """«да» удаляет данные кодом, следующий визит — с согласия (TS-AG-06)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script(classifications=["yes"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "да")

    assert response.type == "message"
    assert response.text == DELETE_DONE
    assert response.stage == "consent"
    assert data.get_user(DEFAULT_USER_ID) is None
    assert data.get_session_state(DEFAULT_USER_ID) is None
    assert data.calls_of("delete_user_data")

    again = await _orchestrator(data, prompts, Script()).handle_user_turn(DEFAULT_USER_ID, "/start")
    assert again.type == "consent"


async def test_ts_ag_06_refusal_keeps_data(prompts: PromptLibrary) -> None:
    """«нет» оставляет данные и возвращает в диалог (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script(classifications=["no"])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    assert response.type == "message"
    assert response.text == DELETE_CANCELLED
    assert response.stage == "dialog"
    assert data.get_user(DEFAULT_USER_ID) is not None
    assert data.calls_of("delete_user_data") == []


async def test_ts_ag_06_question_about_deletion_keeps_stage(
    prompts: PromptLibrary,
) -> None:
    """Вопрос «а что удалится?» не зовёт классификатор и не меняет этап (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="confirm_delete"))
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "а что удалится?"
    )

    assert response.type == "confirmation"
    assert response.text == DELETE_HELP
    assert response.stage == "confirm_delete"
    assert script.seen == []
    assert data.get_session_state(DEFAULT_USER_ID).stage == "confirm_delete"


async def test_ts_ag_06_expired_session_does_not_delete(
    prompts: PromptLibrary,
) -> None:
    """Сессия истекла на этапе подтверждения — удаления нет, обычный диалог (TS-AG-06)."""
    data = _dialog_user(FakeDataModule())
    assert data.get_session_state(DEFAULT_USER_ID) is not None
    data.clear_session_state(DEFAULT_USER_ID)
    script = Script(classifications=["cinema"], steps=[("answer", _answer())])

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "да")

    assert response.stage == "dialog"
    assert data.calls_of("delete_user_data") == []
    assert data.get_user(DEFAULT_USER_ID) is not None


def test_ts_ag_06_question_detection() -> None:
    """Вопрос об удалении — «?» или слова «что», «какие», «как» — 146 §7."""
    assert looks_like_question("а что удалится?")
    assert looks_like_question("какие данные")
    assert looks_like_question("как это работает")
    assert not looks_like_question("да")
    assert not looks_like_question("нет, не надо")
