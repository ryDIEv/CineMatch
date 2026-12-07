"""Исправления по второму живому прогону: фильм, жанр, mood, текст и кэш."""

from __future__ import annotations

import pytest

from cinematch.agents.prompt_loader import load_prompts
from cinematch.agents.tools import normalize_genre
from cinematch.overall.contracts import EveningContext, SessionState
from tests.agents.agent_support import Script as AgentScript
from tests.agents.agent_support import _agent
from tests.agents.agent_support import _answer as agent_answer
from tests.agents.tools_support import _registry
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


def test_classifier_knows_specific_film_and_genre_requests() -> None:
    """Вопрос о фильме, название и «скай фай» — cinema; примеры в промпте (125 §3)."""
    text = load_prompts().get("classifier.md").text

    for phrase in ("Закулисье реальности", "The Backrooms", "скай фай", "скай-фай"):
        assert phrase in text
    assert "Вопрос о наличии или о конкретном фильме" in text
    assert "относится к cinema" in text


def test_extract_prompt_takes_mood_only_from_explicit_state() -> None:
    """Mood — только явное состояние; просьба о жанре настроением не является."""
    text = load_prompts().get("extract_context.md").text

    assert "только если человек прямо назвал состояние" in text
    assert "Просьба о жанре" in text and "mood = null" in text
    assert "«что-нибудь лёгкое» без жанра" in text


def test_system_prompt_forbids_markdown_and_card_lists() -> None:
    """В text нет markdown, фильмы не перечисляются — они уже карточки (125 §2)."""
    text = load_prompts().get("system_agent.md").text

    assert "обычный текст без markdown" in text
    assert "не перечисляй их в text" in text
    assert "**" in text and "#" in text


def test_system_prompt_forbids_mentioning_lifted_mood_ban() -> None:
    """Если жанр есть в genre_wishes, запрет настроения не упоминается в тексте."""
    text = load_prompts().get("system_agent.md").text

    assert "отменено явным пожеланием жанра" in text
    assert "не говори «без ужасов»" in text


@pytest.mark.parametrize("name", ["скай фай", "скай-фай"])
def test_sky_fi_synonym_reaches_data_as_fantasy(name: str) -> None:
    """«скай фай» и «скай-фай» приводятся к «фантастике» — 125 §2."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    result = registry.find_movies(genres=[name])

    assert isinstance(result, list), "UNKNOWN_GENRE быть не должно"
    call = data.last_call("find_movies").arguments
    assert [normalize_genre(item) for item in call["genres"]] == ["фантастика"]


def test_genre_wish_cancels_mood_genre_ban() -> None:
    """«Ужасы» в genre_wishes снимает запрет ужасов из настроения — ADR-051."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(mood="tired", genre_wishes=["Ужасы"])
    registry.note_turn_context(EveningContext(mood="tired"))

    registry.find_movies()

    call = data.last_call("find_movies").arguments
    assert "Ужасы" not in call["exclude_genres"]
    assert "Триллер" in call["exclude_genres"], "второй запрет настроения остаётся"
    # Явное пожелание жанра не отменяет ограничение длительности.
    assert call["max_runtime"] == 100


def test_repeated_search_uses_turn_cache_without_data_call() -> None:
    """Повтор `find_movies` с теми же аргументами — прежний результат и пометка."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    first = registry.find_movies(genres=["Драма"])
    second = registry.find_movies(genres=["Драма"])

    assert isinstance(first, list)
    assert isinstance(second, dict)
    assert "Уже искали с этими критериями, результат тот же." in second["note"]
    assert second["movies"] == [card.model_dump(mode="json") for card in first], "карточки те же"
    assert len(data.calls_of("find_movies")) == 1, "модуль данных не вызывался повторно"
    searches = [entry for entry in registry.trace if entry.step == "Поиск"]
    assert len(searches) == 1, "нового шага трассы нет"


def test_different_args_bypass_turn_cache() -> None:
    """Изменённые критерии — новый запрос к модулю данных."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    registry.find_movies(genres=["Драма"])
    registry.find_movies(genres=["Комедия"])

    assert len(data.calls_of("find_movies")) == 2


def test_repeated_search_with_note_keeps_both_notes() -> None:
    """Повтор неизвестного жанра добавляет пометку к прежней, не теряя её."""
    data = fake_user_with_ratings()
    registry = _registry(data)

    first = registry.find_movies(genres=["несуществующий жанр"])
    second = registry.find_movies(genres=["несуществующий жанр"])

    assert isinstance(first, dict) and "не найден в справочнике" in first["note"]
    assert isinstance(second, dict)
    assert "не найден в справочнике" in second["note"]
    assert "Уже искали" in second["note"]
    assert data.calls_of("find_movies") == []


def test_checks_module_is_separate_from_core() -> None:
    """Проверка ответа и ремонт живут в `agent/checks.py`, а не в `core.py`."""
    from cinematch.agents.agent import checks

    assert callable(checks.checked)
    assert callable(checks.output_errors)
    assert callable(checks.repair_question)


async def test_repeated_extract_context_uses_cache() -> None:
    """Повтор `extract_context` с тем же сообщением не вызывает модель дважды."""
    script = AgentScript(
        contexts=[{"genre_wishes": ["фантастика"]}],
        steps=[
            ("tool", "extract_context", {"message": "Давай скай фай"}),
            ("tool", "extract_context", {"message": "Давай скай фай"}),
            ("answer", None, None),
        ],
    )
    script.steps[-1] = ("answer", agent_answer("Готово.", kind="message"), None)

    await _agent(script, fake_user_with_ratings(), load_prompts()).run(
        user_id=DEFAULT_USER_ID,
        message="Давай скай фай",
        state=SessionState(stage="dialog"),
    )

    assert script.extract_calls == 1, "повторный extract взят из кэша хода"
