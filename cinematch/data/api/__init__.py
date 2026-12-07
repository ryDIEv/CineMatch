"""Функции-инструменты модуля данных для агента и оркестратора.

Единственная точка входа модуля: эти функции импортируют модуль агентов и
API-слой (data/150 §1, п. 3). Сигнатуры, проверки, ошибки и тексты — дословно
по documents/data/130 §3–4; коды ошибок и тексты — contracts.md §6.

Пакет разбит по группам data/130: `catalog.py` — подбор и карточки,
`ratings.py` — оценки и выборы, `users.py` — пользователь, город и погода,
`sessions.py` — состояние сессии, `history.py` — история и удаление,
`ingest.py` — загрузка каталога. Имена и сигнатуры прежнего модуля `data/api`
сохранены: пакет реэкспортирует их.

Функции синхронные (ADR-047): Pydantic AI выполняет их в пуле потоков, а
оркестратор вызывает служебные функции через `asyncio.to_thread`.
"""

from __future__ import annotations

from .catalog import (
    find_movies,
    get_catalog_size,
    get_genres,
    get_movie_with_credits,
    search_movie,
)
from .history import delete_user_data, get_history
from .ingest import ingest_movies
from .ratings import (
    close_choice,
    get_user_profile,
    get_user_ratings,
    save_choice,
    save_rating,
)
from .sessions import (
    clear_session_state,
    get_pending_feedback,
    get_session_state,
    purge_expired,
    save_session_state,
)
from .users import (
    get_user,
    get_weather,
    resolve_city,
    save_consent,
    save_user_settings,
)

__all__ = [
    "clear_session_state",
    "close_choice",
    "delete_user_data",
    "find_movies",
    "get_catalog_size",
    "get_genres",
    "get_history",
    "get_movie_with_credits",
    "get_pending_feedback",
    "get_session_state",
    "get_user",
    "get_user_profile",
    "get_user_ratings",
    "get_weather",
    "ingest_movies",
    "purge_expired",
    "resolve_city",
    "save_choice",
    "save_consent",
    "save_rating",
    "save_session_state",
    "save_user_settings",
    "search_movie",
]
