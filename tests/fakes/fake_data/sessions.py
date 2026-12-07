"""Состояние сессии и очистка — data/130 §4.14, 4.18."""

from __future__ import annotations

from cinematch.overall.contracts import SessionState

from .base import (
    FakeDataModuleBase,
    _journal,
)


class SessionsMixin(FakeDataModuleBase):
    """Состояние сессии и просроченные сессии."""

    @_journal
    def get_session_state(self, user_id: str) -> SessionState | None:
        """Прочитать состояние диалога — data/130 §4.14 (срок жизни не истекает)."""
        state = self.sessions.get(user_id)
        return state.model_copy(deep=True) if state is not None else None

    @_journal
    def save_session_state(self, user_id: str, state: SessionState) -> None:
        """Upsert состояния; последняя подборка запоминается для `save_choice`."""
        self.sessions[user_id] = state.model_copy(deep=True)
        self.last_shown[user_id] = list(state.last_shown_ids)

    @_journal
    def clear_session_state(self, user_id: str) -> None:
        """Удалить состояние; отсутствие — не ошибка (§4.14)."""
        self.sessions.pop(user_id, None)

    @_journal
    def purge_expired(self) -> int:
        """Просроченные сессии; в заглушке сессии не истекают — всегда 0."""
        return 0
