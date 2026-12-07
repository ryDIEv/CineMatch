"""Состояние сессии, ожидающий выбор и очистка — data/130 §4.14–4.15, 4.18."""

from __future__ import annotations

from cinematch.data import db
from cinematch.data.repositories import catalog, choices, sessions
from cinematch.data.schemas import PendingFeedback
from cinematch.overall.contracts import SessionState
from cinematch.overall.logging import write_event


def get_session_state(user_id: str) -> SessionState | None:
    """Прочитать состояние; просроченное или повреждённое удаляет (§4.14)."""
    with db.translate_db_errors(), db.session_scope() as session:
        row = sessions.get_session(session, user_id)
        if row is None:
            return None
        if row.expires_at <= db.utc_now():
            sessions.delete_session(session, user_id)
            return None
        try:
            return SessionState.model_validate_json(row.state_json)
        except ValueError:
            # Повреждённый JSON: удалить строку, записать DATA_UNAVAILABLE (data/120 §6, п. 3).
            sessions.delete_session(session, user_id)
            write_event(
                "error",
                user_id=user_id,
                payload={"code": "DATA_UNAVAILABLE", "layer": "data"},
            )
            return None


def save_session_state(user_id: str, state: SessionState) -> None:
    """Upsert состояния; каждое сохранение продлевает сессию (§4.14)."""
    with db.translate_db_errors(), db.session_scope() as session:
        sessions.save_session(session, user_id, state.model_dump_json())


def clear_session_state(user_id: str) -> None:
    """Удалить состояние; отсутствие — не ошибка (§4.14)."""
    with db.translate_db_errors(), db.session_scope() as session:
        sessions.delete_session(session, user_id)


def get_pending_feedback(user_id: str) -> PendingFeedback | None:
    """Ожидающий выбор с карточкой фильма — data/130 §4.15."""
    with db.translate_db_errors(), db.session_scope() as session:
        choice = choices.pending_choice(session, user_id)
        if choice is None:
            return None
        card = catalog.cards_for_movies(session, [choice.movie_id]).get(choice.movie_id)
        if card is None:
            return None
        return PendingFeedback(choice_id=choice.id, movie=card, chosen_at=choice.chosen_at)


def purge_expired() -> int:
    """Удалить сессии с `expires_at <= now` — data/130 §4.18.

    Событие `SessionExpired` пакетное: `user_id = null`, в `payload` только
    число удалённых строк (data/140 §1, п. 2).
    """
    with db.translate_db_errors(), db.session_scope() as session:
        removed = sessions.purge_expired(session)
    if removed:
        # Пакетная запись: `user_id = null`, в `payload` только число строк
        # (data/140 §1, п. 2). Пустой результат не публикуется: событие
        # «сессия истекла» без истёкших сессий ничего не сообщает, а старт
        # backend вызывает `purge_expired` каждый раз (build.md §3, шаг 5).
        write_event("SessionExpired", payload={"sessions": removed})
    return removed
