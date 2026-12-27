"""Правила запретов жанров — ADR-051, agents/130 §4.4."""

from __future__ import annotations

from cinematch.agents.tools import (
    MAX_EXCLUDE_GENRES,
    PROFILE_BAN_THRESHOLD,
    normalize_genre,
)
from cinematch.overall.contracts import EveningContext, SessionState
from tests.agents.tools_support import _profile, _registry
from tests.fakes.fake_data import DEFAULT_USER_ID, fake_user_with_ratings


def test_normalize_genre_is_case_and_yo_insensitive() -> None:
    """Названия сравниваются без регистра и различия «е»/«ё» (data/130 §4.4)."""
    assert normalize_genre("  Ужасы ") == "ужасы"
    assert normalize_genre("Приключения") == normalize_genre("приключения")
    assert normalize_genre("Фэнтези") == normalize_genre("фэнтези")


def test_find_movies_injects_service_arguments() -> None:
    """`user_id`, `exclude_ids` и `mood` подставляет код, модель их не передаёт."""
    data = fake_user_with_ratings()
    state = SessionState(stage="dialog", shown_ids=[4, 5])

    registry = _registry(
        data,
        state=state,
        profile=None,
    )
    registry.context = EveningContext(mood="tired")

    registry.find_movies(genres=["Драма"])

    call = data.last_call("find_movies").arguments
    assert call["user_id"] == DEFAULT_USER_ID
    assert call["exclude_ids"] == [4, 5]
    assert call["mood"] == "tired"


def test_exclude_genres_merges_user_avoid_and_cannot_be_lifted() -> None:
    """`exclude_genres` модели объединяется с `context.genre_avoid` (130 §4, п. 1)."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(genre_avoid=["Ужасы"])

    registry.find_movies(genres=["Комедия"], exclude_genres=["Триллер"])

    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert "Триллер" in exclude
    assert "Ужасы" in exclude


def test_mood_bans_and_runtime_are_added_by_code() -> None:
    """Запреты и длительность из таблицы настроения — ADR-051, 125 §2."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(mood="tired")
    registry.note_turn_context(EveningContext(mood="tired"))

    registry.find_movies(genres=["Драма"])

    call = data.last_call("find_movies").arguments
    assert set(call["exclude_genres"]) == {"Триллер", "Ужасы"}
    assert call["max_runtime"] == 100


def test_available_minutes_overrides_mood_runtime() -> None:
    """Свободное время жёстко и не ослабляется таблицей настроения (120 §2.1)."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(mood="tired", available_minutes=90)
    registry.note_turn_context(EveningContext(mood="tired"))

    registry.find_movies(max_runtime=150)

    assert data.last_call("find_movies").arguments["max_runtime"] == 90


def test_profile_genres_below_threshold_are_excluded() -> None:
    """Жанры профиля с весом ≤ −0,15 автоматически запрещены (ADR-051)."""
    data = fake_user_with_ratings()
    profile = _profile(Драма=0.352, Ужасы=PROFILE_BAN_THRESHOLD)
    registry = _registry(data, profile=profile)

    registry.find_movies(genres=["Драма"])

    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert "Ужасы" in exclude
    assert "Драма" not in exclude


def test_genre_wishes_exempt_automatic_ban() -> None:
    """Явное пожелание снимает автоматический запрет (ADR-051)."""
    data = fake_user_with_ratings()
    profile = _profile(Ужасы=-0.5)
    registry = _registry(data, profile=profile)
    registry.context = EveningContext(genre_wishes=["Ужасы"])

    registry.find_movies(genres=["Ужасы"])

    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert exclude is None or "Ужасы" not in exclude


def test_exclude_genres_fits_limit_by_dropping_automatic_bans() -> None:
    """При переполнении первыми отбрасываются профильные запреты (ADR-051).

    Пользовательские запреты в пределах лимита не отбрасываются, а запреты,
    которых нет в справочнике жанров, не передаются вовсе: иначе модуль данных
    ответил бы `UNKNOWN_GENRE`.
    """
    data = fake_user_with_ratings()
    profile = _profile(**{"Ужасы": -0.9, "Триллер": -0.8, "Фантастика": -0.4, "Приключения": -0.3})
    registry = _registry(data, profile=profile)
    registry.context = EveningContext(genre_avoid=["Семейный", "Драма"], mood="sad")
    registry.note_turn_context(EveningContext(mood="sad"))

    registry.find_movies()

    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert len(exclude) == MAX_EXCLUDE_GENRES
    assert {"Семейный", "Драма"} <= set(exclude), "запреты пользователя не отбрасываются"
    # Слабее всех профильный запрет «Приключения» — он и уходит первым.
    assert "Приключения" not in exclude
    assert "Ужасы" in exclude


def test_exclude_genres_keeps_all_user_bans_over_model_genres() -> None:
    """4 жанра модели и 3 запрета пользователя — ровно 5 в запросе (data/130 §4.4).

    Приоритет: сначала `context.genre_avoid`, затем жанры модели; автоматических
    запретов здесь нет, поэтому все три слова пользователя попадают в запрос.
    """
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(
        genre_avoid=["Ужасы", "Триллер", "Фантастика"],
    )

    result = registry.find_movies(
        genres=["Драма"], exclude_genres=["Приключения", "Семейный", "Комедия", "Драма"]
    )

    assert not isinstance(result, dict), "INVALID_PARAM быть не должно"
    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert len(exclude) == MAX_EXCLUDE_GENRES
    assert {"Ужасы", "Триллер", "Фантастика"} <= set(exclude)
    # Мест осталось два: влезли первые жанры модели, остальные отброшены.
    assert {"Приключения", "Семейный"} <= set(exclude)


def test_exclude_genres_truncates_user_bans_to_five() -> None:
    """6 запретов пользователя — в запрос идут первые пять, вызов успешен."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    context_bans = ["Ужасы", "Триллер", "Фантастика", "Приключения", "Семейный", "Комедия"]
    registry.context = EveningContext(genre_avoid=context_bans)

    result = registry.find_movies()

    assert not isinstance(result, dict), "INVALID_PARAM быть не должно"
    exclude = data.last_call("find_movies").arguments["exclude_genres"]
    assert exclude == context_bans[:MAX_EXCLUDE_GENRES]
    assert "Комедия" not in exclude
    assert registry.turn_state.excluded_genres == context_bans[:MAX_EXCLUDE_GENRES]


def test_exclude_genres_remembers_the_intersection() -> None:
    """Проверка ответа получает пересечение запретов по вызовам хода.

    Фильм из второй выдачи исключался только её запретами: жанр «Драма» был
    в первом запросе (его добавила модель), но не во втором, поэтому он не
    должен отклонять фильм второй выдачи (120 §5, ADR-051).
    """
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.context = EveningContext(genre_avoid=["Ужасы"])

    registry.find_movies(genres=["Драма"], exclude_genres=["Драма"])
    registry.find_movies(genres=["Драма"])

    assert registry.turn_state.excluded_genres == ["Ужасы"]


def test_calm_excludes_horror() -> None:
    """Спокойное настроение исключает ужасы, боевики и триллеры (125 §2)."""
    data = fake_user_with_ratings()
    registry = _registry(data)
    registry.note_turn_context(EveningContext(mood="calm"))
    registry.find_movies(genres=["Драма"])
    call = data.last_call("find_movies").arguments
    assert set(call["exclude_genres"]) == {"Боевик", "Триллер", "Ужасы"}.intersection(
        data.get_genres()
    )
    assert call["max_runtime"] == 120
