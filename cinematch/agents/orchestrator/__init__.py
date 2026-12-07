"""Оркестратор модуля ИИ-агентов — agents/146, agents/130 §1–2.

Один ход диалога — точка входа `handle_user_turn`; согласие приходит отдельной
функцией `set_consent` (130 §2, ADR-033). Пакет разбит по этапам сессии:

* `turn.py` — проверки, блокировка, выбор этапа и приветствие `/start`;
* `consent.py` — согласие кнопкой и текстом;
* `onboarding.py` — город и его варианты;
* `dialog.py` — каталог, классификатор, агент и сохранение сессии;
* `confirm_delete.py` — подтверждение удаления данных;
* `base.py`, `locks.py`, `helpers.py` — общие операции, блокировки, тексты.

Здесь живут инварианты, которые документ закрепляет за кодом, а не за промптом
(ADR-002): этапы `consent`, `onboarding`, `dialog`, `confirm_delete` и переходы
(146 §1–7); проверка каталога до классификатора (ADR-046); один активный ход на
пользователя (`SESSION_BUSY`) и тайм-аут хода `TURN_TIMEOUT_S`; профиль вкуса
считается кодом (ADR-048); склейка `RecommendedMovie` (contracts §2.2);
удаление данных выполняет код после подтверждения.

Функции модуля данных синхронные, поэтому служебные вызовы идут через
`asyncio.to_thread` (ADR-047). Промпты и тексты — только из документов:
промпты из `prompts/` (125, ADR-037), тексты для пользователя — 110 §2 и §5,
ошибки — contracts §6.
"""

from __future__ import annotations

from cinematch.agents.prompt_loader import load_prompts
from cinematch.data import api as data_api
from cinematch.overall.contracts import AgentResponse

from .base import ProgressFn
from .confirm_delete import ConfirmDeleteStage
from .consent import ConsentStage
from .constants import PROFILE_STEP, START_COMMAND
from .dialog import DialogStage
from .helpers import (
    city_label,
    city_option_label,
    glue_movies,
    looks_like_question,
    match_city_option,
    pending_greeting,
    pending_placeholder,
)
from .history import decode_history, history_records
from .locks import is_turn_active, release_turn, try_acquire_turn
from .onboarding import OnboardingStage
from .texts import (
    CITY_OPTIONS_TEMPLATE,
    CITY_PROMPT,
    CONSENT_REFUSED_TEXT,
    CONSENT_TEXT,
    DELETE_CANCELLED,
    DELETE_DONE,
    DELETE_HELP,
    DELETE_PROMPT,
    OFF_TOPIC_TEXT,
    START_GREETING,
    UNSAFE_TEXT,
)
from .turn import TurnStage


class Orchestrator(
    TurnStage,
    ConsentStage,
    OnboardingStage,
    ConfirmDeleteStage,
    DialogStage,
):
    """Этапы сессии, инварианты и сборка `AgentResponse` (agents/150, 146)."""


_default: Orchestrator | None = None


def default_orchestrator() -> Orchestrator:
    """Оркестратор процесса: настройки и промпты читаются при первом обращении."""
    global _default
    if _default is None:
        _default = Orchestrator(data=data_api, prompts=load_prompts())
    return _default


async def handle_user_turn(
    user_id: str,
    message: str,
    movie_id: int | None = None,
    on_progress: ProgressFn | None = None,
) -> AgentResponse:
    """Функция хода модуля агентов — agents/130 §1, contracts §3."""
    return await default_orchestrator().handle_user_turn(user_id, message, movie_id, on_progress)


async def set_consent(user_id: str, accepted: bool) -> AgentResponse:
    """Согласие кнопкой — agents/130 §2, contracts §4.2."""
    return await default_orchestrator().set_consent(user_id, accepted)


__all__ = [
    "CITY_OPTIONS_TEMPLATE",
    "CITY_PROMPT",
    "CONSENT_REFUSED_TEXT",
    "CONSENT_TEXT",
    "DELETE_CANCELLED",
    "DELETE_DONE",
    "DELETE_HELP",
    "DELETE_PROMPT",
    "OFF_TOPIC_TEXT",
    "PROFILE_STEP",
    "START_COMMAND",
    "START_GREETING",
    "UNSAFE_TEXT",
    "Orchestrator",
    "city_label",
    "city_option_label",
    "decode_history",
    "default_orchestrator",
    "glue_movies",
    "handle_user_turn",
    "history_records",
    "is_turn_active",
    "looks_like_question",
    "match_city_option",
    "pending_greeting",
    "pending_placeholder",
    "release_turn",
    "set_consent",
    "try_acquire_turn",
]
