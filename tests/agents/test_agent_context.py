"""Слияние контекста вечера — agents/120 §2.0, ADR-044."""

from __future__ import annotations

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    EveningContext,
    SessionState,
)
from tests.agents.agent_support import (
    Script,
    _agent,
    _answer,
)
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


async def test_context_is_merged_with_session_state(prompts: PromptLibrary) -> None:
    """`extract_context` дополняет накопленный контекст, а не затирает его."""
    data = fake_user_with_ratings()
    state = SessionState(
        stage="dialog",
        context=EveningContext(mood="tired", available_minutes=90, genre_avoid=["Ужасы"]),
    )
    script = Script(
        contexts=[{"available_minutes": 120}],
        steps=[
            ("tool", "extract_context", {"message": "нет, два часа"}),
            ("answer", _answer("Хорошо, два часа. Что предпочитаете?", kind="question"), None),
        ],
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="нет, два часа",
        state=state,
    )

    assert turn.context.mood == "tired"
    assert turn.context.available_minutes == 120
    assert turn.context.genre_avoid == ["Ужасы"]
    # Контекст из сессии передан агенту отдельным блоком.
    assert any("устал" in text for text in script.system_texts())


async def test_new_context_is_used_by_find_movies_in_same_turn(
    prompts: PromptLibrary,
) -> None:
    """Запреты настроения действуют уже в этом ходе (ADR-051, 146 §6, п. 3)."""
    data = fake_user_with_ratings()
    script = Script(
        contexts=[{"mood": "tired"}],
        steps=[
            ("tool", "extract_context", {"message": "устал"}),
            ("tool", "find_movies", {"genres": ["Драма"]}),
            ("answer", _answer("Вот что нашлось:", kind="message"), None),
        ],
    )
    agent = _agent(script, data, prompts)

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="устал",
        state=SessionState(stage="dialog"),
    )

    call = data.last_call("find_movies").arguments
    assert call["mood"] == "tired"
    assert {"Триллер", "Ужасы"} <= set(call["exclude_genres"])
    assert call["max_runtime"] == 100


async def test_search_without_results_allows_empty_answer(prompts: PromptLibrary) -> None:
    """Ноль результатов — ответ без карточек, а не выдуманные фильмы (120 §2.1)."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            ("tool", "find_movies", {"year_from": 2027, "max_runtime": 40}),
            (
                "answer",
                _answer(
                    "По этим критериям ничего не нашлось. Можно убрать год или добавить времени.",
                    kind="message",
                ),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="комедия ужасов 2027 года на 40 минут",
        state=SessionState(stage="dialog"),
    )

    assert turn.movies == []
    assert turn.output.movie_ids == []
