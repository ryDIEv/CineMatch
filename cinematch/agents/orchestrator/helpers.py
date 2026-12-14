"""Мелкие функции этапов: город, приветствия, склейка карточек — 146, 115, contracts."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from cinematch.agents.agent import PENDING_NONE
from cinematch.agents.classifier import normalize_phrase
from cinematch.data.schemas import PendingFeedback
from cinematch.overall.contracts import (
    CityVariant,
    MovieCard,
    RecommendedMovie,
)

from .constants import CITY_DIGITS, CITY_ORDINALS, MAX_SHOWN, QUESTION_WORDS
from .texts import PENDING_GREETING, PENDING_GREETING_NO_YEAR


def looks_like_question(message: str) -> bool:
    """Вопрос об удалении: «?» или слова «что», «какие», «как» — 146 §7."""
    if "?" in message:
        return True
    return any(word in QUESTION_WORDS for word in normalize_phrase(message).split())


def city_option_label(variant: CityVariant) -> str:
    """Подпись варианта в списке — «Казань (Татарстан)» (110 §5)."""
    return f"{variant.name} ({variant.region})" if variant.region else variant.name


def city_label(variant: CityVariant) -> str:
    """Название для подтверждения — «Казань, Татарстан» (115 §2)."""
    return f"{variant.name}, {variant.region}" if variant.region else variant.name


def match_city_option(answer: str, options: list[CityVariant]) -> CityVariant | None:
    """Сопоставить ответ с вариантами: номер, название или «название, регион».

    Правило — 146 §5, п. 1. Ответ, который не сопоставлен, ведёт к новому
    поиску города; модель на этапе не вызывается.
    """
    words = normalize_phrase(answer).split()
    haystack = f" {' '.join(words)} "
    for word, index in CITY_ORDINALS.items():
        if f" {word} " in haystack and index < len(options):
            return options[index]
    for word in words:
        if word in CITY_DIGITS and int(word) - 1 < len(options):
            return options[int(word) - 1]

    by_name: list[CityVariant] = []
    for option in options:
        name = normalize_phrase(option.name)
        region = normalize_phrase(option.region) if option.region else ""
        if not name or f" {name} " not in haystack:
            continue
        if region and f" {region} " in haystack:
            return option
        by_name.append(option)
    return by_name[0] if len(by_name) == 1 else None


def pending_placeholder(feedback: PendingFeedback | None) -> str:
    """Плейсхолдер `{pending_feedback}` — 125 §2: «Двое и собака (2016), выбрана вчера»."""
    if feedback is None:
        return PENDING_NONE
    title = feedback.movie.title
    year = feedback.movie.year
    return f"{title} ({year}), выбрана вчера" if year else f"{title}, выбрана вчера"


def pending_greeting(feedback: PendingFeedback) -> str:
    """Вопрос об оценке при открытии — 115 §5, с названием и годом (ТЗ 4.2.7)."""
    title = feedback.movie.title
    year = feedback.movie.year
    template = PENDING_GREETING if year else PENDING_GREETING_NO_YEAR
    return template.format(title=title, year=year)


def days_since(chosen_at: str) -> int:
    """Сколько дней прошло с выбора — поле `days_since` события `RatingRequested`.

    `chosen_at` — метка UTC из модуля данных; нечитаемая метка даёт 0.
    """
    try:
        moment = datetime.fromisoformat(chosen_at.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max((datetime.now(UTC) - moment).days, 0)


def glue_movies(
    movie_ids: list[int], reasons: list[str], cards: list[MovieCard]
) -> list[RecommendedMovie]:
    """Склеить карточки текущего хода с объяснениями агента — contracts §2.2."""
    by_id = {card.movie_id: card for card in cards}
    movies: list[RecommendedMovie] = []
    for index, movie_id in enumerate(movie_ids):
        card = by_id.get(movie_id)
        if card is None:
            continue
        reason = reasons[index] if index < len(reasons) else ""
        movies.append(RecommendedMovie(**card.model_dump(), reason=reason))
    return movies


def last_shown_block(cards: list[MovieCard]) -> str:
    """Последняя подборка для промпта: порядок карточек, название, год, `movie_id` — 146 §6, п. 1.

    Без этого блока модель не знает, что было на экране: в истории сессии лежат
    только тексты, а `movie_ids` прошлой подборки не сохраняются. Из-за этого
    «второй», «этот фильм» и нажатие на карточку не разрешались.
    """
    items = "; ".join(
        f"{index}) {card.title} ({card.year}), movie_id={card.movie_id}"
        for index, card in enumerate(cards, start=1)
    )
    return f"Последняя подборка, порядок карточек как на экране: {items}."


def append_shown(shown: list[int], movie_ids: list[int]) -> list[int]:
    """Дописать показанные фильмы без повторов; старые вытесняются — 120 §3, п. 4."""
    result = list(shown)
    for movie_id in movie_ids:
        if movie_id not in result:
            result.append(movie_id)
    return result[-MAX_SHOWN:]


def duration_ms(started: float) -> int:
    """Длительность хода в миллисекундах для журнала (NFR-AG-13)."""
    return int((time.monotonic() - started) * 1000)
