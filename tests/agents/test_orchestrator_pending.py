"""Ожидающий выбор и оценка — agents/146 §6, TS-AG-04, 05."""

from __future__ import annotations

import json

import pytest

from cinematch.agents.agent import PENDING_NONE
from cinematch.agents.prompt_loader import PromptLibrary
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


async def test_ts_ag_04_start_with_pending_asks_for_rating(
    prompts: PromptLibrary,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`/start` с неоценённым выбором — `feedback_question` с названием (TS-AG-04).

    Время записей заглушки считается от запуска (PR #35), поэтому подменять
    `BASE_TIME` не нужно: выбор сделан минуту назад в любом прогоне.
    """
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]

    assert response.type == "feedback_question"
    assert "«Двое и собака» (2016)" in response.text
    assert response.stage == "dialog"
    assert script.seen == []
    # Событие `RatingRequested` — `choice_id` и `days_since` (agents/140 §1).
    requested = [record for record in records if record["event"] == "RatingRequested"]
    assert len(requested) == 1
    assert requested[0]["payload"]["choice_id"] > 0
    assert requested[0]["payload"]["days_since"] == 0, "выбор сделан только что"


async def test_ts_ag_04_pending_reaches_agent_prompt(
    prompts: PromptLibrary,
) -> None:
    """Неоценённый выбор подставлен в `{pending_feedback}` — 125 §2."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "привет")

    prompt = "\n".join(script.system_texts())
    assert "неоценённый выбор (Двое и собака (2016), выбрана вчера)" in prompt
    assert f"неоценённый выбор ({PENDING_NONE})" not in prompt


async def test_ts_ag_04_rating_saves_and_closes_pending(
    prompts: PromptLibrary,
) -> None:
    """Ответ оценкой — `save_rating` с `source=after_choice`, `pending` снят (TS-AG-04)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(
        steps=[
            ("tool", "save_rating", {"movie_id": 2, "rating": 8, "mood_match": "yes"}),
            ("answer", _answer("Записал: «Двое и собака» (2016) — 8 из 10.", kind="message")),
        ]
    )

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "8")

    assert response.type == "message"
    arguments = data.last_call("save_rating").arguments
    assert arguments["movie_id"] == 2
    assert arguments["rating"] == 8
    assert arguments["source"] == "after_choice", "источник подставляет реестр инструментов"
    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.pending is None
    assert data.get_pending_feedback(DEFAULT_USER_ID) is None


async def test_ts_ag_04_not_watched_closes_choice(
    prompts: PromptLibrary,
) -> None:
    """«Не смотрел» — `close_choice`, вопрос об оценке больше не задаётся (TS-AG-04)."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    script = Script(
        steps=[
            ("tool", "close_choice", {}),
            ("answer", _answer("Понял, убрал из вопросов. Что посмотрим сегодня?", kind="message")),
        ]
    )
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "не смотрел")

    assert data.calls_of("close_choice")
    assert data.get_pending_feedback(DEFAULT_USER_ID) is None

    again = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "/start")

    assert again.type == "message", "после закрытия выбора приветствие без вопроса об оценке"


# --- TS-AG-05: отметка просмотренного --------------------------------------


async def test_ts_ag_05_watched_movie_is_rated_manually(
    prompts: PromptLibrary,
) -> None:
    """«посмотрел Северный свет, на 7» — `save_rating` с `source=manual` (TS-AG-05)."""
    data = _dialog_user(FakeDataModule())
    script = Script(
        steps=[
            ("tool", "search_movie", {"title": "Северный свет"}),
            ("tool", "save_rating", {"movie_id": 3, "rating": 7}),
            ("answer", _answer("Записал: «Северный свет» (2011) — 7 из 10.", kind="message")),
        ]
    )

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "вчера посмотрел Северный свет, на 7"
    )

    assert response.type == "message"
    arguments = data.last_call("save_rating").arguments
    assert arguments["movie_id"] == 3
    assert arguments["source"] == "manual", "без ожидающего выбора источник — manual"
    assert data.ratings[DEFAULT_USER_ID][3].rating == 7
