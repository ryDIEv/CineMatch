"""Прошлая подборка в промпте агента — 146 §6, п. 1.

Без этого блока модель не знает, что было на экране: в истории сессии лежат
только тексты, а `movie_ids` прошлой подборки не сохраняются.
"""

from __future__ import annotations

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import SessionState
from tests.agents.orchestrator_support import Script, _answer, _dialog_user, _orchestrator
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule


async def test_last_shown_cards_go_to_the_prompt_in_order(prompts: PromptLibrary) -> None:
    """Порядок карточек и `movie_id` попадают в промпт — «второй» разрешается."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", last_shown_ids=[1, 3, 5])
    )
    script = Script(steps=[("answer", _answer("Беру второй.", kind="confirmation"), None)])
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "беру второй")

    text = " ".join(script.system_texts())
    assert "Последняя подборка" in text
    assert "1) Тихий дом у моря (2014), movie_id=1" in text
    assert "2) Северный свет (2011), movie_id=3" in text
    assert "3) Дюна (2021), movie_id=5" in text


async def test_without_last_shown_there_is_no_block(prompts: PromptLibrary) -> None:
    """Пустая сессия — блока прошлой подборки в промпте нет."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer(), None)])
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "посоветуй что-нибудь")

    assert "Последняя подборка" not in " ".join(script.system_texts())


async def test_removed_movie_is_skipped(prompts: PromptLibrary) -> None:
    """Удалённый из каталога фильм не ломает блок: остальные карточки на месте."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", last_shown_ids=[999, 5])
    )
    script = Script(steps=[("answer", _answer(), None)])
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "а что было до этого?")

    text = " ".join(script.system_texts())
    assert "Дюна (2021), movie_id=5" in text
    assert "999" not in text
