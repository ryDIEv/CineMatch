"""Профиль и контекст вечера в подборке — agents/120 §2, TS-AG-13, 14."""

from __future__ import annotations

from pydantic_ai.messages import (
    SystemPromptPart,
)

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    EveningContext,
    SessionState,
)
from tests.agents.orchestrator_support import (
    Script,
    _answer,
    _dialog_user,
    _found_ids,
    _orchestrator,
    _with_pending,
)
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


async def test_ts_ag_13_profile_and_bans_change_the_pick(
    prompts: PromptLibrary,
) -> None:
    """Профиль в `{profile}`, «ужасы» в `exclude_genres`, шаг «Оценки» (TS-AG-13)."""
    cold = _dialog_user(FakeDataModule())
    cold_script = Script(
        steps=[
            ("tool", "extract_context", {"message": "устал, полтора часа, один"}),
            ("tool", "find_movies", {"max_runtime": 90}),
            ("answer", _answer()),
        ]
    )
    await _orchestrator(cold, prompts, cold_script).handle_user_turn(
        DEFAULT_USER_ID, "устал, полтора часа, один"
    )
    cold_prompt = "\n".join(cold_script.system_texts())
    cold_call = cold.last_call("find_movies").arguments

    warm = _dialog_user(FakeDataModule(), scenario="ts-ag-13")
    warm_script = Script(
        steps=[
            ("tool", "extract_context", {"message": "устал, полтора часа, один"}),
            ("tool", "find_movies", {"max_runtime": 90}),
            ("answer", _answer()),
        ]
    )
    response = await _orchestrator(warm, prompts, warm_script).handle_user_turn(
        DEFAULT_USER_ID, "устал, полтора часа, один"
    )
    warm_prompt = "\n".join(warm_script.system_texts())
    warm_call = warm.last_call("find_movies").arguments

    assert "Профиль вкуса уже в этом сообщении: пусто" in cold_prompt
    assert "пусто" not in warm_prompt
    assert "Ужасы −" in warm_prompt

    assert "ужасы" not in " ".join(cold_call.get("exclude_genres") or []).lower()
    assert "ужасы" in " ".join(warm_call.get("exclude_genres") or []).lower()

    assert response.trace[0].step == "Оценки"
    assert response.trace[0].action == "профиль из оценок"
    # `get_user_profile` вызывает код, а не модель: вызов ровно один — оркестратора.
    assert len(warm.calls_of("get_user_profile")) == 1


# --- TS-AG-14: настроение из контекста -------------------------------------


async def test_ts_ag_14_context_mood_reaches_tools(
    prompts: PromptLibrary,
) -> None:
    """Настроение из прошлого хода доходит до `find_movies` и `save_choice` (TS-AG-14)."""
    data = _dialog_user(FakeDataModule())
    first = Script(
        contexts=[{"mood": "calm"}],
        steps=[
            ("tool", "extract_context", {"message": "хочу спокойное"}),
            ("answer", _answer()),
        ],
    )
    orchestrator = _orchestrator(data, prompts, first)
    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "хочу спокойное")
    assert data.get_session_state(DEFAULT_USER_ID).context.mood == "calm"

    found = _found_ids(data, max_runtime=120)
    second = Script(
        steps=[
            ("tool", "find_movies", {"max_runtime": 120}),
            (
                "answer",
                _answer(
                    "Вот варианты:",
                    kind="recommendations",
                    movie_ids=found,
                    reasons=["Подходит."] * 3,
                ),
            ),
        ]
    )
    await _orchestrator(data, prompts, second).handle_user_turn(DEFAULT_USER_ID, "тогда подбери")
    assert data.last_call("find_movies").arguments["mood"] == "calm"

    third = Script(
        steps=[
            ("tool", "save_choice", {"movie_id": found[0]}),
            ("answer", _answer("Записал.", kind="confirmation")),
        ]
    )
    await _orchestrator(data, prompts, third).handle_user_turn(DEFAULT_USER_ID, "беру первый")
    assert data.last_call("save_choice").arguments["mood"] == "calm"


async def test_ts_ag_14_context_merge_keeps_previous_values(
    prompts: PromptLibrary,
) -> None:
    """`[]` снимает запрет, `null` оставляет прежнее — 120 §2.0."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID,
        SessionState(
            stage="dialog",
            context=EveningContext(mood="tired", genre_avoid=["Ужасы"]),
        ),
    )
    script = Script(
        contexts=[{"genre_avoid": []}],
        steps=[
            ("tool", "extract_context", {"message": "ладно, ужасы можно"}),
            ("answer", _answer()),
        ],
    )

    await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "ладно, ужасы можно"
    )

    context = data.get_session_state(DEFAULT_USER_ID).context
    assert context.genre_avoid == []
    assert context.mood == "tired"


async def test_classifier_gets_dialog_state_from_session(prompts: PromptLibrary) -> None:
    """Признак этапа берётся из сессии: подборка и ожидающий выбор — ADR-053."""
    data = _with_pending(_dialog_user(FakeDataModule()))
    data.save_session_state(
        DEFAULT_USER_ID, SessionState(stage="dialog", last_shown_ids=[2], shown_ids=[2])
    )
    script = Script(steps=[("answer", _answer("Хорошо, поищу другие."))])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "не то")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "подборка уже показана, ожидает оценки фильм" in classifier_prompt


async def test_classifier_sees_no_selection_before_first_recommendation(
    prompts: PromptLibrary,
) -> None:
    """До первой подборки признак этапа — «подборки ещё не было» (ADR-053)."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "ещё")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "подборки ещё не было, ожидающего выбора нет" in classifier_prompt


async def test_classifier_gets_asked_flag_from_session(prompts: PromptLibrary) -> None:
    """Уточняющий вопрос агента виден классификатору: «нет» — не off_topic (ADR-053)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog", clarifications_asked=1))
    script = Script(steps=[("answer", _answer())])

    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "нет")

    classifier_prompt = next(
        part.content
        for messages in script.seen
        for message in messages
        for part in message.parts
        if isinstance(part, SystemPromptPart) and "Состояние диалога" in part.content
    )
    assert "агент задал уточняющий вопрос" in classifier_prompt


async def test_start_resets_evening_context_and_preserves_shown_movies(
    prompts: PromptLibrary,
) -> None:
    """Новый визит очищает контекст и уточнения, но сохраняет подборку (ADR-044)."""
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID,
        SessionState(
            stage="dialog",
            context=EveningContext(mood="tired", available_minutes=90),
            clarifications_asked=1,
            shown_ids=[1, 2, 3],
            last_shown_ids=[1, 2, 3],
        ),
    )
    script = Script()
    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "/start")
    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.context is None
    assert state.clarifications_asked == 0
    assert state.last_shown_ids == state.shown_ids == [1, 2, 3]
    assert not script.seen
    await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, "хочу фантастику")
    system = "\n".join(script.system_texts())
    assert "Что уже известно о вечере:" not in system
    assert "при 90 минутах" not in system
