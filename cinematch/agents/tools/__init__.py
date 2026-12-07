"""Реестр инструментов агента: подстановка служебных аргументов и проверки.

Границы — [070](../documents/agents/070.role-matrix.md) и
[130 §4](../documents/agents/130.api-contracts.md#4-инструменты-агента):
модель передаёт только содержательные параметры, а `user_id`, `exclude_ids`,
`mood`, `choice_id` и `source` подставляет код (ADR-008, ADR-050); трассу
строит код (contracts.md §2.7); ошибки модели возвращаются результатом
`{"error": {"code", "message"}}`, а не исключением наружу (contracts.md §6).

Пакет разбит по группам инструментов: `profile_tools.py` — чтение оценок и
погоды, `search.py` — подбор и ослабление критериев, `detail_tools.py` —
карточка и поиск по названию, `choice_tools.py` — запись выбора и оценки,
`genres.py` — правила запретов жанров (ADR-051). Имя `ToolRegistry` и сигнатуры
инструментов сохранены.
"""

from __future__ import annotations

from .base import CHECK_PROGRESS, TOOL_PROGRESS, normalize_genre
from .choice_tools import ChoiceTools
from .detail_tools import DetailTools
from .genres import (
    MAX_EXCLUDE_GENRES,
    MOOD_CRITERIA,
    PROFILE_BAN_THRESHOLD,
    GenreRules,
)
from .profile_tools import ProfileTools
from .search import SearchTools

__all__ = [
    "CHECK_PROGRESS",
    "MAX_EXCLUDE_GENRES",
    "MOOD_CRITERIA",
    "PROFILE_BAN_THRESHOLD",
    "TOOL_PROGRESS",
    "GenreRules",
    "ToolRegistry",
    "normalize_genre",
]


class ToolRegistry(SearchTools, ProfileTools, DetailTools, ChoiceTools):
    """Инструменты агента для одного хода поверх модуля данных (agents/130 §4)."""
