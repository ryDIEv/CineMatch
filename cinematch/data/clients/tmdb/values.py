"""Приведение значений ответа TMDB — data/130 §7.2."""

from __future__ import annotations


def text(value: object) -> str | None:
    """Непустая обрезанная строка или `None` (§7.2: пустая строка — NULL)."""
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def as_int(value: object) -> int | None:
    """Целое из ответа TMDB; `bool` и прочее — `None`."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def as_float(value: object) -> float | None:
    """Число из ответа TMDB; `bool` и строки — `None`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
