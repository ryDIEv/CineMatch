"""Подбор, профиль, запреты и ослабление — agents/120 §2, ADR-051, ADR-054."""

from __future__ import annotations

from cinematch.agents.agent import (
    AgentTurn,
    TurnHints,
)
from cinematch.agents.llm import TurnUsage
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.agents.tools import MAX_EXCLUDE_GENRES
from cinematch.overall.contracts import (
    EveningContext,
    PendingChoice,
    SessionState,
)
from tests.agents.agent_support import (
    Script,
    _agent,
    _answer,
)
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule, fake_user_with_ratings


def _selection_setup() -> tuple[FakeDataModule, Script, list[int]]:
    """Данные и сценарий полного подбора для TS-AG-02."""
    data = fake_user_with_ratings()
    script = Script(
        contexts=[{"mood": "tired", "available_minutes": 90, "company": "alone"}],
        steps=[
            ("tool", "extract_context", {"message": "устал после пар, есть полтора часа"}),
            ("tool", "get_weather", {}),
            ("tool", "find_movies", {"genres": ["Драма", "Комедия"], "max_runtime": 90}),
            ("answer", None, None),
        ],
    )
    # Последний ответ собирается из фактической выдачи, как это делает модель.
    found_ids = [
        card.movie_id for card in data.find_movies(user_id=DEFAULT_USER_ID, max_runtime=90)[:3]
    ]
    data.clear_calls()
    script.steps[-1] = (
        "answer",
        _answer(
            "Вот три спокойных фильма до полутора часов:",
            kind="recommendations",
            movie_ids=found_ids,
            reasons=["Подходит под вечер."] * 3,
        ),
        None,
    )
    return data, script, found_ids


async def test_full_selection_returns_three_movies_from_search(
    prompts: PromptLibrary,
) -> None:
    """Подбор: контекст → погода → поиск → ответ ровно тремя фильмами (TS-AG-02)."""
    data, script, found_ids = _selection_setup()
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="устал после пар, есть полтора часа",
        state=SessionState(stage="dialog"),
        city="Москва",
        today="28 ноября 2026",
    )

    assert isinstance(turn, AgentTurn)
    assert turn.output.kind == "recommendations"
    assert turn.output.movie_ids == found_ids
    assert set(found_ids) <= {card.movie_id for card in turn.movies}
    assert turn.context.mood == "tired"
    assert turn.context.available_minutes == 90

    call = data.last_call("find_movies").arguments
    assert call["user_id"] == DEFAULT_USER_ID
    assert call["max_runtime"] == 90
    assert {"Триллер", "Ужасы"} <= set(call["exclude_genres"])
    assert call["mood"] == "tired"

    steps = [entry.step for entry in turn.trace]
    assert steps[:3] == ["Контекст", "Погода", "Поиск"]


async def test_profile_is_not_requested_by_tool_during_selection(
    prompts: PromptLibrary,
) -> None:
    """Для подборки профиль подставлен кодом; `get_user_profile` не вызывается."""
    data = fake_user_with_ratings(scenario="ts-ag-13")
    profile = data.get_user_profile(DEFAULT_USER_ID)
    data.clear_calls()
    script = Script(
        steps=[
            ("tool", "find_movies", {"genres": ["Драма"]}),
            ("answer", _answer("Вот что нашлось:", kind="message"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="что-нибудь на вечер",
        state=SessionState(stage="dialog"),
        profile=profile,
    )

    assert data.calls_of("get_user_profile") == []
    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert "Ужасы" in exclude


async def test_question_about_taste_calls_profile_and_answers_it(
    prompts: PromptLibrary,
) -> None:
    """TS-AG-16: «что я люблю?» → `get_user_profile`, ответ по положительным весам."""
    data = fake_user_with_ratings(scenario="ts-ag-13")
    profile = data.get_user_profile(DEFAULT_USER_ID)
    positive = [name for name, weight in profile.genre_weights.items() if weight > 0]
    data.clear_calls()
    script = Script(
        steps=[
            ("tool", "get_user_profile", {}),
            (
                "answer",
                _answer(
                    "Вы любите " + ", ".join(name.lower() for name in positive) + ".",
                    kind="message",
                ),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="Что я люблю?",
        state=SessionState(stage="dialog"),
        profile=profile,
    )

    assert len(data.calls_of("get_user_profile")) == 1
    returned = script.tool_results()[0]
    assert set(returned.genre_weights) == set(profile.genre_weights)
    assert positive, "сценарий TS-AG-13 даёт положительный вес драме"
    for name in positive:
        assert name.lower() in turn.output.text.lower()
    assert "Ужасы" not in turn.output.text


async def test_empty_profile_question_gets_honest_answer(prompts: PromptLibrary) -> None:
    """Пустой профиль — «оценок ещё нет», а не выдуманный вкус (TS-AG-16)."""
    data = fake_user_with_ratings()
    profile = data.get_user_profile(DEFAULT_USER_ID)
    data.clear_calls()
    script = Script(
        steps=[
            ("tool", "get_user_profile", {}),
            (
                "answer",
                _answer("Оценок пока нет, вкус ещё не из чего построить.", kind="message"),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="Что я люблю?",
        state=SessionState(stage="dialog"),
        profile=profile,
    )

    returned = script.tool_results()[0]
    assert returned.genre_weights == {}
    assert returned.ratings_count == 0
    assert "оценок" in turn.output.text.lower()


async def test_sixth_user_ban_does_not_fail_answer_check(prompts: PromptLibrary) -> None:
    """Шестой запрет в контексте не передаётся, значит, и не отклоняет фильм (ADR-051).

    Предел `exclude_genres` — 5 (data/130 §4.4), поэтому жанр сверх пятого в
    запрос не уходит. Проверка ответа сверяется с фактическим списком хода:
    иначе законная выдача давала бы повтор и `LLM_INVALID_OUTPUT`.
    """
    data = fake_user_with_ratings()
    bans = ["Ужасы", "Триллер", "Фантастика", "Приключения", "Семейный", "Комедия"]
    state = SessionState(stage="dialog", context=EveningContext(genre_avoid=bans))
    # Фильм 1 — «Драма, Комедия»: его комедийный жанр — шестой в запретах.
    script = Script(
        steps=[
            ("tool", "find_movies", {}),
            (
                "answer",
                _answer(
                    "Вот три фильма на вечер:",
                    kind="recommendations",
                    movie_ids=[21, 17, 1],
                    reasons=["Спокойная драма.", "Проверенное кино.", "Тёплая история."],
                ),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="ничего из перечисленного, но вечер свободен",
        state=state,
    )

    call = data.last_call("find_movies").arguments
    assert call["exclude_genres"] == bans[:MAX_EXCLUDE_GENRES]
    assert 1 in turn.output.movie_ids
    assert script.calls == 2, "один вызов find_movies и один ответ, без повтора"


async def test_weakening_keeps_runtime_and_bans(prompts: PromptLibrary) -> None:
    """Ослабление критериев не трогает время и запреты (120 §2.1)."""
    data = fake_user_with_ratings()
    state = SessionState(
        stage="dialog",
        context=EveningContext(available_minutes=95, genre_avoid=["Ужасы"]),
    )
    script = Script(
        steps=[
            ("tool", "find_movies", {"genres": ["Драма"], "year_from": 2020, "min_rating": 8}),
            ("tool", "find_movies", {"genres": ["Драма"], "year_from": 2020}),
            ("tool", "find_movies", {"genres": ["Драма"]}),
            (
                "answer",
                _answer("Подошёл только один фильм. Ослабить критерии?", kind="question"),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="драма после 2020 года, на полтора часа",
        state=state,
    )

    calls = data.calls_of("find_movies")
    assert len(calls) == 3
    for call in calls:
        assert call.arguments["max_runtime"] == 95
        assert "Ужасы" in call.arguments["exclude_genres"]
    # Ослабление снимает годы и рейтинг, а не жанр и не время.
    assert calls[1].arguments["min_rating"] is None
    assert calls[2].arguments["year_from"] is None


async def test_model_calls_are_counted_per_turn(prompts: PromptLibrary) -> None:
    """Расход считается клиентом модели, включая `extract_context` (NFR-AG-10)."""
    data = fake_user_with_ratings()
    usage = TurnUsage()
    script = Script(
        contexts=[{"mood": "calm"}],
        steps=[
            ("tool", "extract_context", {"message": "спокойный вечер"}),
            ("tool", "find_movies", {}),
            ("answer", _answer("Вот что нашлось:", kind="message"), None),
        ],
    )
    agent = _agent(script, data, prompts, usage=usage)

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="спокойный вечер",
        state=SessionState(stage="dialog"),
    )

    assert usage.model_calls == 4  # три вызова агента и один extract_context
    assert usage.model_calls <= 8


async def test_pending_choice_is_returned_to_orchestrator(prompts: PromptLibrary) -> None:
    """`save_choice` обновляет кэш выбора для оркестратора (120 §3)."""
    data = fake_user_with_ratings()
    data.set_last_shown(DEFAULT_USER_ID, [1, 2, 3])
    state = SessionState(stage="dialog", last_shown_ids=[1, 2, 3])
    script = Script(
        steps=[
            ("tool", "save_choice", {"movie_id": 2}),
            ("answer", _answer("Хороший выбор. Приятного просмотра!", kind="message"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="Беру второй",
        state=state,
        hints=TurnHints(movie_id=2),
    )

    assert turn.pending == PendingChoice(choice_id=1, movie_id=2)
    assert data.last_call("save_choice").arguments["movie_id"] == 2
