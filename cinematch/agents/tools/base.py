"""Основа реестра инструментов: состояние хода, прогресс и трасса.

Функции модуля данных синхронные (ADR-047); Pydantic AI выполняет их в пуле
потоков, поэтому методы реестра синхронные.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import (
    AgentTrace,
    EveningContext,
    MovieCard,
    PendingChoice,
    SessionState,
)
from cinematch.overall.errors import ToolError

type ProgressFn = Callable[[str, str], None]


def normalize_genre(name: str) -> str:
    """Нормализация названия жанра: `lower`, `ё → е`, сжатие пробелов."""
    return " ".join(name.lower().replace("ё", "е").split())


# Фраза шага `check` — 110 §4.
CHECK_PROGRESS = "Проверяю подборку…"

# Фразы событий `progress` для инструментов — 110 §4. Набор закрытый.
TOOL_PROGRESS: dict[str, str] = {
    "extract_context": "Разбираю, что вы описали…",
    "get_user_ratings": "Смотрю ваши оценки…",
    "get_user_profile": "Смотрю ваши оценки…",
    "get_weather": "Проверяю погоду…",
    "find_movies": "Ищу фильмы…",
    "get_movie_with_credits": "Уточняю детали…",
    "search_movie": "Уточняю детали…",
    "save_choice": "Сохраняю…",
    "save_rating": "Сохраняю…",
    "close_choice": "Сохраняю…",
}


@dataclass(slots=True)
class TurnState:
    """Состояние поиска одного хода — 120 §2.1, §5.

    `found` — карточки всех поисков хода: ответ проверяется только по ним
    (contracts.md §5, п. 5). `best_found` — размер лучшей выдачи: по нему
    проверка решает, нужно ли ровно три фильма (120 §5, п. 4). `excluded_genres`
    — пересечение жанров, фактически ушедших в `find_movies`; `None` — поиска
    не было. `turn_mood` — настроение, названное в текущем сообщении (ADR-051).
    `title_found` — размер выдачи поиска по названию (120 §5, п. 4).
    """

    found: dict[int, MovieCard] = field(default_factory=dict)
    best_found: int = 0
    excluded_genres: list[str] | None = None
    turn_mood: str | None = None
    title_found: int = 0


class ToolRegistryBase:
    """Инструменты агента для одного хода поверх модуля данных.

    Состояние хода: пользователь, сессия (`last_shown_ids`, `shown_ids`,
    `pending`) и накопленный контекст. `context` реестр обновляет сам после
    `extract_context`, чтобы запреты настроения и профиля действовали уже в
    этом ходе; в сессию контекст записывает оркестратор (120 §2.0).
    """

    def __init__(
        self,
        data: Any,
        *,
        user_id: str,
        state: SessionState,
        profile: PreferenceProfile | None = None,
        on_progress: ProgressFn | None = None,
    ) -> None:
        self.data = data
        self.user_id = user_id
        self.state = state
        self.profile = profile or PreferenceProfile(
            genre_weights={}, actor_weights={}, ratings_count=0
        )
        self.on_progress = on_progress

        self.context: EveningContext = state.context or EveningContext()
        self.pending: PendingChoice | None = state.pending
        # Число вызовов инструментов за ход — поле `tool_calls` журнала (146 §10).
        self.tool_calls = 0
        self.trace: list[AgentTrace] = []
        # Состояние поиска хода: карточки, размеры выдач и запреты.
        self.turn_state = TurnState()
        # Кэш повторных вызовов инструментов с теми же аргументами в ходе.
        self.cache: dict[tuple[str, tuple[Any, ...]], Any] = {}
        # Параллельные вызовы `find_movies` с одинаковыми аргументами не должны
        # оба уйти в модуль данных: второй ждёт первого и читает кэш.
        self._search_lock = threading.Lock()

        # Справочник жанров: автоматические запреты добавляются только
        # названиями из него, иначе модуль данных ответил бы `UNKNOWN_GENRE`.
        self._genres: list[str] = list(self.data.get_genres())
        self._canonical = {normalize_genre(name): name for name in self._genres}

    def note_turn_context(self, update: EveningContext) -> None:
        """Запомнить настроение, названное в текущем сообщении — ADR-051.

        Настроение из прошлых ходов остаётся в `context.mood`, но автоматические
        ограничения по нему не действуют: их включает только значение, пришедшее
        из `extract_context` этого хода.
        """
        if update.mood is not None:
            self.turn_state.turn_mood = update.mood

    def cached_result(self, tool: str, args: tuple[Any, ...]) -> Any | None:
        """Прежний результат инструмента с теми же аргументами в этом ходе."""
        return self.cache.get((tool, args))

    def remember_result(self, tool: str, args: tuple[Any, ...], result: Any) -> None:
        """Запомнить результат инструмента для повтора без нового вызова."""
        self.cache[(tool, args)] = result

    def notify(self, tool: str) -> None:
        """Событие `progress(tool, <фраза>)` перед вызовом инструмента — 110 §4.

        Здесь же считается `tool_calls` хода для журнала: счётчик не зависит
        от того, передан ли обработчик прогресса (146 §10).
        """
        self.tool_calls += 1
        if self.on_progress is not None:
            self.on_progress("tool", TOOL_PROGRESS[tool])

    def notify_check(self) -> None:
        """Событие `progress(check, <фраза>)` после ответа модели — 110 §4."""
        if self.on_progress is not None:
            self.on_progress("check", CHECK_PROGRESS)

    def record(self, entry: AgentTrace | None) -> None:
        """Добавить шаг трассы, если документ задаёт шаг для этого действия."""
        if entry is not None:
            self.trace.append(entry)

    def found_cards(self) -> list[MovieCard]:
        """Карточки, из которых модель могла выбирать фильмы в этом ходе."""
        return list(self.turn_state.found.values())

    @staticmethod
    def _error(error: ToolError) -> dict[str, dict[str, str]]:
        """Результат инструмента для модели при её ошибке — contracts.md §6, п. 1."""
        return error.to_result()

    def tools(self) -> list[Callable[..., Any]]:
        """Список инструментов агента в порядке описания 130 §4."""
        return [
            self.get_user_ratings,
            self.get_user_profile,
            self.get_weather,
            self.find_movies,
            self.get_movie_with_credits,
            self.search_movie,
            self.save_choice,
            self.save_rating,
            self.close_choice,
        ]
