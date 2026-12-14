"""Промпт и плейсхолдеры — 125 §2, ADR-048."""

from __future__ import annotations

from datetime import date

import pytest

from cinematch.agents.agent import (
    MINUTES_UNKNOWN,
    PENDING_NONE,
    PROFILE_EMPTY,
    TurnHints,
    format_profile,
    format_today,
    merge_context,
)
from cinematch.agents.orchestrator import decode_history, history_records
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import (
    EveningContext,
    SessionState,
)
from cinematch.overall.errors import ErrorCode, ToolError
from tests.agents.agent_support import (
    Script,
    _agent,
    _answer,
    _prompt_texts,
)
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


async def test_prompt_placeholders_are_filled(prompts: PromptLibrary) -> None:
    """Плейсхолдеры `{today}`, `{city}`, `{profile}` и времени — по 125 §2."""
    data = fake_user_with_ratings()
    script = Script(steps=[("answer", _answer(), None)])
    agent = _agent(script, data, prompts)
    profile = PreferenceProfile(
        genre_weights={"Драма": 0.352, "Ужасы": -0.222}, actor_weights={}, ratings_count=4
    )

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="привет",
        state=SessionState(stage="dialog"),
        profile=profile,
        city="Казань",
        today="8 ноября 2026",
    )

    prompt = script.system_texts()[0]
    assert "Сегодня: 8 ноября 2026." in prompt
    assert "Город пользователя: Казань." in prompt
    assert "Драма +0,352; Ужасы −0,222" in prompt
    assert "{today}" not in prompt
    assert "{profile}" not in prompt


async def test_second_turn_with_history_keeps_system_prompt(prompts: PromptLibrary) -> None:
    """На повторном ходе промпт доходит до модели: история хранится без него.

    `SessionState.messages` не содержит системных текстов (contracts §2.5), а
    Pydantic AI с переданной историей не подставляет `system_prompt` заново —
    поэтому промпт идёт `instructions` и пересылается в каждом ходе. Проверка
    ловит регресс: без неё правила, профиль, контекст и подсказка о нажатии на
    карточку пропадали со второго сообщения.
    """
    data = fake_user_with_ratings()
    script = Script(steps=[("answer", _answer(), None)])
    agent = _agent(script, data, prompts)

    first = await agent.run(
        user_id=DEFAULT_USER_ID,
        message="привет",
        state=SessionState(stage="dialog"),
        city="Москва",
        today="28 ноября 2026",
    )
    # История сохраняется так же, как в сессии: без системных текстов.
    history = decode_history(history_records(first.messages))
    assert all(not record.get("instructions") for record in history_records(first.messages))
    script.seen.clear()

    await agent.run(
        user_id=DEFAULT_USER_ID,
        message="беру второй",
        state=SessionState(stage="dialog", last_shown_ids=[2]),
        city="Москва",
        today="28 ноября 2026",
        history=history,
        hints=TurnHints(movie_id=2),
    )

    prompt = "\n".join(_prompt_texts(script.seen[-1]))
    assert "Ты — CineMatch" in prompt
    assert "Город пользователя: Москва." in prompt
    assert "Человек нажал карточку фильма с movie_id=2." in prompt


def test_merge_context_scalars_keep_previous_values() -> None:
    """Пример 1 из 120 §2.0: «нет, два часа» меняет только время."""
    current = EveningContext(mood="tired", available_minutes=90, genre_avoid=["Ужасы"])

    merged = merge_context(current, EveningContext(available_minutes=120))

    assert merged.mood == "tired"
    assert merged.available_minutes == 120
    assert merged.genre_avoid == ["Ужасы"]


def test_merge_context_empty_list_lifts_previous_ban() -> None:
    """Пример 2 из 120 §2.0: «ладно, ужасы можно» очищает запрет."""
    current = EveningContext(genre_avoid=["Ужасы"], mood="calm")

    merged = merge_context(current, EveningContext(genre_avoid=[]))

    assert merged.genre_avoid == []
    assert merged.mood == "calm"


def test_merge_context_empty_list_clears_wishes() -> None:
    """Пример 3 из 120 §2.0: «давай любой жанр» очищает пожелания."""
    merged = merge_context(EveningContext(genre_wishes=["Драма"]), EveningContext(genre_wishes=[]))

    assert merged.genre_wishes == []


def test_merge_context_non_empty_list_replaces_previous() -> None:
    """Непустой список заменяет прежний, а не дополняет его."""
    merged = merge_context(
        EveningContext(genre_wishes=["Драма", "Комедия"]),
        EveningContext(genre_wishes=["Ужасы"]),
    )

    assert merged.genre_wishes == ["Ужасы"]


def test_format_profile_matches_placeholder_table() -> None:
    """`{profile}` — «Драма +0,352; Ужасы −0,222» или «пусто» (125 §2)."""
    assert format_profile(None) == PROFILE_EMPTY
    assert (
        format_profile(PreferenceProfile(genre_weights={}, actor_weights={}, ratings_count=0))
        == PROFILE_EMPTY
    )
    assert (
        format_profile(
            PreferenceProfile(
                genre_weights={"Драма": 0.352, "Ужасы": -0.222},
                actor_weights={},
                ratings_count=4,
            )
        )
        == "Драма +0,352; Ужасы −0,222"
    )


def test_format_today_is_russian_date() -> None:
    """`{today}` — «8 ноября 2026» (125 §2)."""
    assert format_today(date(2026, 11, 8)) == "8 ноября 2026"


def test_placeholder_defaults_match_documents() -> None:
    """Значения по умолчанию плейсхолдеров — 125 §2."""
    assert MINUTES_UNKNOWN == "не указано"
    assert PENDING_NONE == "нет"


def test_tool_error_for_model_codes_only() -> None:
    """`ToolError` принимает только коды для модели (contracts §6)."""
    with pytest.raises(ValueError):
        ToolError(ErrorCode.DATA_UNAVAILABLE, "не для модели")
