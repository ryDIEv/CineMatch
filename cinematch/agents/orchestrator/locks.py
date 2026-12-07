"""Блокировки ходов в памяти процесса — ADR-046, agents/146 §9.

Один активный ход на `user_id`: второй запрос получает `SESSION_BUSY`, не
дожидаясь первого. Lock снимается в `finally`, в том числе после тайм-аута.
"""

from __future__ import annotations

import asyncio

_TURN_LOCKS: dict[str, asyncio.Lock] = {}


async def try_acquire_turn(user_id: str) -> asyncio.Lock | None:
    """Взять блокировку хода без ожидания; `None` — пользователь занят (146 §9)."""
    lock = _TURN_LOCKS.get(user_id)
    if lock is None:
        lock = _TURN_LOCKS[user_id] = asyncio.Lock()
    if lock.locked():
        return None
    await lock.acquire()
    return lock


def release_turn(user_id: str, lock: asyncio.Lock) -> None:
    """Снять блокировку в `finally`, в том числе после тайм-аута (146 §9)."""
    if lock.locked():
        lock.release()
    if not lock.locked() and _TURN_LOCKS.get(user_id) is lock:
        _TURN_LOCKS.pop(user_id, None)


def is_turn_active(user_id: str) -> bool:
    """Признак занятости для API-слоя: тот же lock, второго не создаётся (150 §1)."""
    lock = _TURN_LOCKS.get(user_id)
    return lock is not None and lock.locked()
