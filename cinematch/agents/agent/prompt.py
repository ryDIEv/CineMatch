"""Плейсхолдеры системного промпта и слияние контекста — 125 §2, 120 §2.0."""

from __future__ import annotations

from datetime import date

from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import EveningContext

# Значения плейсхолдеров по умолчанию — таблица 125 §2.
PROFILE_EMPTY = "пусто"
CITY_UNKNOWN = "не указан"
MINUTES_UNKNOWN = "не указано"
PENDING_NONE = "нет"

# Вопросов до подборки — 2 (contracts.md §8): остаток = 2 − clarifications_asked.
QUESTIONS_BEFORE_PICK = 2

# Месяцы для `{today}`: формат «8 ноября 2026» (125 §2).
MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

# Знаки весов профиля: «Драма +0,352; Ужасы −0,222» (125 §2, ADR-048).
PLUS = "+"
MINUS = "−"


def format_today(moment: date) -> str:
    """Дата для `{today}`: «8 ноября 2026» (125 §2)."""
    return f"{moment.day} {MONTHS[moment.month - 1]} {moment.year}"


def format_profile(profile: PreferenceProfile | None) -> str:
    """Плейсхолдер `{profile}`: веса жанров или «пусто» при холодном старте.

    Формат — 125 §2: «Драма +0,352; Комедия +0,089; Ужасы −0,222»; десятичный
    разделитель — запятая, минус — типографский (`−`). Порядок ключей задаёт
    модуль данных: |weight| по убыванию (ADR-013, п. 5).
    """
    if profile is None or not profile.genre_weights:
        return PROFILE_EMPTY
    parts: list[str] = []
    for name, weight in profile.genre_weights.items():
        sign = MINUS if weight < 0 else PLUS
        parts.append(f"{name} {sign}{abs(weight):.3f}".replace(".", ","))
    return "; ".join(parts)


def merge_context(current: EveningContext | None, update: EveningContext) -> EveningContext:
    """Слить новый контекст с накопленным — 120 §2.0, ADR-044.

    Скаляры: непустое значение заменяет прежнее, `null` оставляет прежнее.
    Жанровые списки: `null` оставляет прежний, `[]` очищает, непустой список
    заменяет прежний.
    """
    merged = (current or EveningContext()).model_dump()

    for name in ("mood", "energy", "available_minutes", "company", "notes"):
        value = getattr(update, name)
        if value is not None:
            merged[name] = value

    for name in ("genre_wishes", "genre_avoid"):
        value = getattr(update, name)
        if value is not None:
            merged[name] = list(value)

    return EveningContext.model_validate(merged)
