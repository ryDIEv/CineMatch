"""Проверка ответа и один повтор — agents/120 §5, ADR-040."""

from __future__ import annotations

import pytest

from cinematch.agents.guardrails import (
    MAX_REASON_LENGTH,
    MAX_TEXT_LENGTH,
    validate_output,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    AgentOutput,
    EveningContext,
    MovieCard,
    SessionState,
)
from cinematch.overall.errors import ErrorCode, ServiceError
from tests.agents.agent_support import (
    Script,
    _agent,
    _answer,
)
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


async def test_invalid_output_is_retried_once_with_retry_prompt(
    prompts: PromptLibrary,
) -> None:
    """Невалидный ответ — один повтор с `retry_invalid_output.md` (130 §4, п. 8)."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            ("invalid", "это не JSON", None),
            ("answer", _answer("Вот что можно посмотреть?", kind="question"), None),
        ]
    )
    agent = _agent(script, data, prompts)

    turn = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="привет",
        state=SessionState(stage="dialog"),
    )

    assert turn.output.text == "Вот что можно посмотреть?"
    assert script.calls == 2
    # Второй запрос несёт инструкцию повтора с причиной.
    retry_instructions = [
        getattr(message, "instructions", None)
        for message in script.seen[-1]
        if getattr(message, "instructions", None)
    ]
    assert retry_instructions
    # Основной промпт теперь идёт `instructions`, поэтому причина повтора —
    # отдельная запись среди них, а не единственная.
    assert any("не прошёл проверку" in text for text in retry_instructions)


async def test_second_invalid_output_raises_llm_invalid_output(
    prompts: PromptLibrary,
) -> None:
    """Второй невалидный ответ пользователю не показывается — `LLM_INVALID_OUTPUT`."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            ("invalid", "первый мусор", None),
            ("invalid", "второй мусор", None),
        ]
    )
    agent = _agent(script, data, prompts)

    with pytest.raises(ServiceError) as error:
        await agent.run(
            user_id=DEFAULT_USER_ID,
            message="привет",
            state=SessionState(stage="dialog"),
        )

    assert error.value.code is ErrorCode.LLM_INVALID_OUTPUT
    assert script.calls == 2


async def test_movie_outside_search_is_rejected_and_retried(
    prompts: PromptLibrary,
) -> None:
    """Фильм вне `find_movies` — ошибка проверки, один повтор (contracts §5, п. 5)."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            ("tool", "find_movies", {"genres": ["Драма"]}),
            (
                "answer",
                _answer(
                    "Вот:",
                    kind="recommendations",
                    movie_ids=[999],
                    reasons=["Выдуманный фильм."],
                ),
                None,
            ),
            (
                "answer",
                _answer(
                    "Вот:",
                    kind="recommendations",
                    movie_ids=[999],
                    reasons=["Выдуманный фильм."],
                ),
                None,
            ),
        ]
    )
    agent = _agent(script, data, prompts)

    with pytest.raises(ServiceError) as error:
        await agent.run(
            user_id=DEFAULT_USER_ID,
            message="что-нибудь",
            state=SessionState(stage="dialog"),
        )

    assert error.value.code is ErrorCode.LLM_INVALID_OUTPUT
    # Причина повтора называет именно отсутствие фильма в выдаче.
    retry = [
        getattr(message, "instructions", None)
        for message in script.seen[-1]
        if getattr(message, "instructions", None)
    ]
    assert retry and any("movie_ids" in text for text in retry)


def test_validate_output_rejects_too_long_reason() -> None:
    """Объяснение длиннее 240 символов — ошибка проверки (contracts §8)."""
    card = MovieCard(
        movie_id=1,
        tmdb_id=1,
        title="Фильм",
        vote_count=10,
        genres=["Драма"],
    )
    output = AgentOutput(
        kind="recommendations",
        text="Вот фильм:",
        movie_ids=[1],
        reasons=["я" * (MAX_REASON_LENGTH + 1)],
    )

    errors = validate_output(output, found=[card])

    assert any("reasons" in error for error in errors)


def test_validate_output_accepts_fewer_movies_when_search_is_short() -> None:
    """Меньше трёх допустимо, если поиск вернул меньше (contracts §5, п. 2)."""
    cards = [
        MovieCard(movie_id=index, tmdb_id=index, title="Фильм", vote_count=1, genres=["Драма"])
        for index in (1, 2)
    ]
    output = AgentOutput(
        kind="recommendations",
        text="Подошли два фильма.",
        movie_ids=[1, 2],
        reasons=["Раз.", "Два."],
    )

    assert validate_output(output, found=cards, available=2) == []


def test_validate_output_requires_three_movies_from_full_search() -> None:
    """Если поиск вернул три и больше, в ответе ровно три (contracts §5, п. 1)."""
    cards = [
        MovieCard(movie_id=index, tmdb_id=index, title="Фильм", vote_count=1, genres=["Драма"])
        for index in (1, 2, 3)
    ]
    output = AgentOutput(kind="recommendations", text="Вот один.", movie_ids=[1], reasons=["Раз."])

    errors = validate_output(output, found=cards, available=3)

    assert any("ровно 3" in error for error in errors)


def test_validate_output_rejects_text_over_limit() -> None:
    """Текст ответа не длиннее 1200 символов (contracts §8)."""
    output = AgentOutput(kind="message", text="я" * (MAX_TEXT_LENGTH + 1), movie_ids=[], reasons=[])

    errors = validate_output(output, found=[])

    assert any("text" in error for error in errors)


def test_validate_output_uses_genres_actually_sent_to_search() -> None:
    """Проверка запретов идёт по фактическому `exclude_genres` хода (ADR-051).

    Шестой запрет в запрос не уходит (data/130 §4.4), поэтому фильм с таким
    жанром законен. Без `excluded_genres` (поиска не было) проверка по-прежнему
    смотрит на полный `context.genre_avoid`.
    """
    bans = ["Ужасы", "Триллер", "Фантастика", "Приключения", "Семейный", "Комедия"]
    card = MovieCard(
        movie_id=1, tmdb_id=1, title="Фильм", vote_count=10, genres=["Комедия", "Драма"]
    )
    output = AgentOutput(kind="recommendations", text="Вот фильм:", movie_ids=[1], reasons=["Раз."])
    context = EveningContext(genre_avoid=bans)

    assert validate_output(output, found=[card], context=context, excluded_genres=bans[:5]) == []
    errors = validate_output(output, found=[card], context=context)
    assert any("запрещённый жанр" in error for error in errors)
