"""История и удаление данных пользователя — data/130 §4.16–4.17."""

from __future__ import annotations

from cinematch.data import db
from cinematch.data.repositories import catalog, choices, ratings, sessions, users
from cinematch.data.schemas import HistoryItem

from .params import require_int


def get_history(user_id: str, limit: int = 50) -> list[HistoryItem]:
    """Оценки и выборы по убыванию времени — data/130 §4.16."""
    limit = require_int(limit, "limit", 1, 50)
    with db.translate_db_errors(), db.session_scope() as session:
        rows = choices.history_rows(session, user_id, limit)
        movie_ids = [row.movie_id for _kind, row in rows]
        cards = catalog.cards_for_movies(session, movie_ids)
        items: list[HistoryItem] = []
        for kind, row in rows:
            card = cards.get(row.movie_id)
            if card is None:
                continue
            if kind == "rating":
                items.append(
                    HistoryItem(
                        kind="rating",
                        movie=card,
                        rating=row.rating,
                        mood_match=row.mood_match,
                        status=None,
                        at=row.rated_at,
                    )
                )
            else:
                items.append(
                    HistoryItem(
                        kind="choice",
                        movie=card,
                        rating=None,
                        mood_match=None,
                        status=row.status,
                        at=row.chosen_at,
                    )
                )
        return items


def delete_user_data(user_id: str) -> dict[str, dict[str, int]]:
    """Удалить данные пользователя одной транзакцией — data/130 §4.17."""
    with db.translate_db_errors(), db.session_scope() as session:
        counts = {
            "user_ratings": ratings.count_ratings(session, user_id),
            "user_choices": choices.count_choices(session, user_id),
            "sessions": sessions.count_sessions(session, user_id),
            "users": 1 if users.get_user(session, user_id) is not None else 0,
        }
        users.delete_user(session, user_id)
        return {"deleted_counts": counts}
