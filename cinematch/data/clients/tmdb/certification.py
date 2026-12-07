"""Возрастная маркировка TMDB по правилу ADR-018."""

from __future__ import annotations

from collections.abc import Mapping

from .values import as_int, text

# Маркировка: закрытый перечень contracts.md §2.1, правило — ADR-018.
AGE_RATINGS = ("0+", "6+", "12+", "16+", "18+")
CERTIFICATION_TYPES = (3, 4, 5, 6, 1)
US_CERTIFICATIONS = {
    "G": "0+",
    "PG": "6+",
    "PG-13": "12+",
    "R": "16+",
    "NC-17": "18+",
}


def age_rating(details: Mapping[str, object], *, adult: bool) -> str | None:
    """Возрастная маркировка из `release_dates` по правилу ADR-018.

    `adult = true` → `18+`; затем блок `RU` (типы 3, 4, 5, 6, 1), затем `US`
    с преобразованием; пусто в обоих — `NULL`.
    """
    if adult:
        return "18+"

    blocks = {
        str(block.get("iso_3166_1")): block
        for block in ((details.get("release_dates") or {}).get("results") or [])
    }
    russian = _certification(blocks.get("RU"))
    if russian is not None:
        return normalize_russian_certification(russian)
    american = _certification(blocks.get("US"))
    if american is not None:
        return US_CERTIFICATIONS.get(american)
    return None


def _certification(block: Mapping[str, object] | None) -> str | None:
    """Первая непустая `certification` в порядке `type` 3, 4, 5, 6, 1 (ADR-018)."""
    if block is None:
        return None
    dates = list(block.get("release_dates") or [])
    for kind in CERTIFICATION_TYPES:
        for entry in dates:
            if as_int(entry.get("type")) != kind:
                continue
            value = text(entry.get("certification"))
            if value:
                return value
    return None


def normalize_russian_certification(value: str) -> str | None:
    """Привести маркировку RU к ближайшему значению перечня (ADR-018).

    Перечень закрыт: `0+`, `6+`, `12+`, `16+`, `18+`. Значение без плюса
    (`12`, `16`) приводится к ближайшему из перечня; при равном расстоянии
    выбирается старшая маркировка — так фильм не получает менее строгую
    оценку. Нераспознанное значение — `NULL` («маркировка не определена»).
    """
    cleaned = value.strip().replace(" ", "")
    if cleaned in AGE_RATINGS:
        return cleaned
    digits = cleaned.removesuffix("+")
    if not digits.isdigit():
        return None
    age = int(digits)
    boundaries = (0, 6, 12, 16, 18)
    # Ключ сортировки: сначала расстояние, затем старшая маркировка.
    nearest = min(range(len(boundaries)), key=lambda i: (abs(age - boundaries[i]), -boundaries[i]))
    return AGE_RATINGS[nearest]
