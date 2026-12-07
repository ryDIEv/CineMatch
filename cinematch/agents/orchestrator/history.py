"""История модели в сессии: JSON-режим и предел 20 сообщений — contracts §2.5.

Промпты в историю не попадают: они идут `instructions` и лежат в JSON-записи
запроса, поэтому поле тоже очищается (ADR-047).
"""

from __future__ import annotations

from pydantic_ai.messages import ModelMessage

from .constants import MAX_MESSAGES, TYPE_ADAPTER


def history_records(messages: list[ModelMessage]) -> list[dict]:
    """История модели для сессии: без системных промптов, до 20 сообщений.

    `SessionState.messages` хранит историю Pydantic AI в JSON-режиме, но тексты
    системных промптов в неё не попадают (contracts §2.5, ADR-047); предел 20
    соблюдает оркестратор. Промпт идёт `instructions` и лежит в JSON-записи
    запроса — это те же системные тексты, поэтому поле тоже очищается: иначе
    промпт попадал бы в базу и раздувал историю на каждом ходе.
    """
    records = TYPE_ADAPTER.dump_python(list(messages), mode="json")
    cleaned: list[dict] = []
    for record in records:
        item = dict(record)
        if item.get("kind") == "request":
            item["instructions"] = None
            parts = [
                part for part in item.get("parts", []) if part.get("part_kind") != "system-prompt"
            ]
            if not parts:
                continue
            item["parts"] = parts
        cleaned.append(item)
    return cleaned[-MAX_MESSAGES:]


def decode_history(records: list[dict]) -> list[ModelMessage]:
    """Прочитать историю сессии; повреждённые записи не ломают ход."""
    if not records:
        return []
    try:
        return list(TYPE_ADAPTER.validate_python(records))
    except ValueError:
        return []
