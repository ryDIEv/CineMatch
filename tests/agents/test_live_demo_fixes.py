"""Сценарии живого показа: подтверждение, поиск по названию, жанры и настроение.

Каждый сценарий повторяет то, что делала настоящая модель на демонстрации:
нажатие на карточку, вопрос «а X есть?», синоним жанра и перенос настроения
из прошлого хода. Модель — `FunctionModel`, которая ведёт себя как настоящая:
вызывает инструменты и возвращает `AgentOutput` (ADR-026, tests/agents).
"""

from __future__ import annotations

from cinematch.agents.guardrails import validate_output
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.agents.tools import normalize_genre
from cinematch.overall.contracts import (
    AgentOutput,
    SessionState,
)
from tests.agents.agent_support import _agent
from tests.agents.orchestrator_support import (
    Script,
    _answer,
    _dialog_user,
    _orchestrator,
)
from tests.agents.tools_support import _registry
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule, fake_user_with_ratings


def test_confirmation_accepts_card_from_last_selection() -> None:
    """Карточка прошлой подборки проходит проверку без `reason` — 120 §5, п. 2."""
    output = AgentOutput(
        kind="confirmation",
        text="Записал: «Двое и собака» (2016).",
        movie_ids=[2],
        reasons=[],
    )

    assert validate_output(output, found=[], allowed_ids=[1, 2, 3]) == []


def test_confirmation_rejects_card_outside_last_selection() -> None:
    """Чужой фильм в подтверждении по-прежнему ошибка проверки — 120 §5, п. 2."""
    output = AgentOutput(
        kind="confirmation",
        text="Записал выбор.",
        movie_ids=[99],
        reasons=[],
    )

    errors = validate_output(output, found=[], allowed_ids=[1, 2, 3])

    assert any("последней подборке" in error for error in errors)


async def test_extra_question_mark_is_trimmed_without_retry(
    prompts: PromptLibrary,
) -> None:
    """Лишний «?» — косметика: текст обрезается до первого вопроса, без повтора."""
    data = fake_user_with_ratings()
    script = Script(
        steps=[
            (
                "answer",
                _answer("Что смотрим? И какое настроение?", kind="question"),
            )
        ]
    )

    turn = await _agent(script, data, prompts).run(
        user_id=DEFAULT_USER_ID,
        message="что-нибудь на вечер",
        state=SessionState(stage="dialog"),
    )

    assert turn.output.text == "Что смотрим?"
    assert script.agent_calls == 1, "повтор не понадобился"


async def test_card_click_confirmation_with_attached_movie(
    prompts: PromptLibrary,
) -> None:
    """Нажатие на карточку: `save_choice`, затем `confirmation` с карточкой.

    Модель прикладывает фильм, которого нет в выдаче текущего хода: проверка
    смотрит на `last_shown_ids`, а не на `find_movies`, и не уходит в повтор.
    """
    data = _dialog_user(FakeDataModule())
    data.save_session_state(
        DEFAULT_USER_ID,
        SessionState(stage="dialog", last_shown_ids=[1, 2, 3], shown_ids=[1, 2, 3]),
    )
    data.clear_calls()
    script = Script(
        steps=[
            ("tool", "save_choice", {"movie_id": 2}),
            (
                "answer",
                _answer(
                    "Записал: «Двое и собака» (2016). Приятного просмотра!",
                    kind="confirmation",
                    movie_ids=[2],
                ),
            ),
        ]
    )

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "беру этот", movie_id=2
    )

    assert response.type == "confirmation"
    assert data.calls_of("save_choice"), "выбор сохранён"
    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.pending is not None
    # Подтверждение не подменяет последнюю подборку карточкой выбора.
    assert state.last_shown_ids == [1, 2, 3]
    assert script.agent_calls == 2, "без повтора после проверки"


async def test_title_question_shows_card_and_then_choice_succeeds(
    prompts: PromptLibrary,
) -> None:
    """«А X есть?» → карточка X → «да» → `save_choice` успешен.

    Поиск по названию вернул один фильм, поэтому правило «ровно три» не
    применяется, а последняя подборка обновляется как при обычной рекомендации.
    """
    data = _dialog_user(FakeDataModule())
    script = Script(
        steps=[
            ("tool", "search_movie", {"title": "Двое и собака"}),
            (
                "answer",
                _answer(
                    "Да, «Двое и собака» есть в каталоге.",
                    kind="recommendations",
                    movie_ids=[2],
                    reasons=["Есть в каталоге, можно выбрать."],
                ),
            ),
            ("tool", "save_choice", {"movie_id": 2}),
            (
                "answer",
                _answer("Записал: «Двое и собака» (2016).", kind="confirmation"),
            ),
        ]
    )
    orchestrator = _orchestrator(data, prompts, script)

    first = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "а «Двое и собака» есть?")

    assert first.type == "recommendations"
    assert [movie.movie_id for movie in first.movies] == [2]
    assert data.get_session_state(DEFAULT_USER_ID).last_shown_ids == [2]

    second = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "да")

    assert second.type == "confirmation"
    assert data.calls_of("save_choice")
    assert data.get_pending_feedback(DEFAULT_USER_ID) is not None


def test_sci_fi_synonym_reaches_data_as_canonical_genre() -> None:
    """`genres=["sci-fi"]` уходит в `find_movies` как «фантастика» — 125 §2."""
    data = FakeDataModule(with_user=False)
    data.save_consent(DEFAULT_USER_ID, "web")
    data.save_user_settings(DEFAULT_USER_ID, "Москва", 55.75, 37.62)
    registry = _registry(data)

    result = registry.find_movies(genres=["sci-fi"])

    assert not isinstance(result, dict), "UNKNOWN_GENRE быть не должно"
    call = data.last_call("find_movies").arguments
    assert [normalize_genre(name) for name in call["genres"]] == ["фантастика"]


async def test_mood_from_previous_turn_does_not_limit_next_turn(
    prompts: PromptLibrary,
) -> None:
    """«Устал» в прошлом ходе не навязывает 100 минут в следующем — ADR-051."""
    data = _dialog_user(FakeDataModule())
    script = Script(
        contexts=[{"mood": "tired"}],
        steps=[
            ("tool", "extract_context", {"message": "устал"}),
            ("answer", _answer("Что хотите посмотреть?", kind="question")),
            ("tool", "find_movies", {}),
            ("answer", _answer("Вот что нашлось.", kind="message")),
        ],
    )
    orchestrator = _orchestrator(data, prompts, script)

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "устал")
    state = data.get_session_state(DEFAULT_USER_ID)
    assert state.context is not None and state.context.mood == "tired"

    await orchestrator.handle_user_turn(DEFAULT_USER_ID, "что-нибудь на вечер")

    call = data.last_call("find_movies").arguments
    assert call["max_runtime"] is None, "настроение прошлого хода не задаёт ограничение"
    assert not call["exclude_genres"], "автоматических запретов настроения нет"


def test_prompt_forbids_mood_limits_from_previous_turns() -> None:
    """Промпт требует применять таблицу настроения только к текущему ходу."""
    from cinematch.agents.prompt_loader import load_prompts

    text = load_prompts().get("system_agent.md").text

    assert "только если настроение названо или выведено из сообщения текущего хода" in text
    assert "назови источник" in text


def test_agent_prompt_lists_genres_and_title_lookup() -> None:
    """Промпт перечисляет жанры справочника и правило карточки по названию."""
    from cinematch.agents.prompt_loader import load_prompts

    library = load_prompts()
    text = library.get("system_agent.md").text

    assert "{genres}" in text
    assert "search_movie" in text
    assert "movie_ids и reasons пустые" in text


async def test_agent_passes_fresh_mood_to_registry(prompts: PromptLibrary) -> None:
    """`extract_context` текущего хода включает автоматические запреты — ADR-051."""
    data = FakeDataModule(with_user=False)
    data.save_consent(DEFAULT_USER_ID, "web")
    data.save_user_settings(DEFAULT_USER_ID, "Москва", 55.75, 37.62)
    data.clear_calls()
    script = Script(
        contexts=[{"mood": "tired"}],
        steps=[
            ("tool", "extract_context", {"message": "устал"}),
            ("tool", "find_movies", {}),
            ("answer", _answer("Вот что нашлось.", kind="message")),
        ],
    )

    await _agent(script, data, prompts).run(
        user_id=DEFAULT_USER_ID,
        message="устал",
        state=SessionState(stage="dialog"),
    )

    call = data.last_call("find_movies").arguments
    assert call["max_runtime"] == 100
    assert set(call["exclude_genres"]) == {"Триллер", "Ужасы"}
