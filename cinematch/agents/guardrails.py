"""Проверка ответа агента и пределы — agents/120 §5, contracts.md §5 и §8.

Проверка не вызывает модель: она либо принимает ответ, либо возвращает
причины, с которыми оркестратор делает один повтор (`retry_invalid_output.md`),
а после второго невалидного ответа — `LLM_INVALID_OUTPUT` (ADR-040, 120 §5).

Порядок проверок — 120 §5:

1. схема `AgentOutput` — её проверяет Pydantic при разборе ответа модели;
2. все `movie_id` есть в результате `find_movies` текущего хода; для
   `confirmation` и `feedback_question` — в `last_shown_ids` или `pending`;
3. длина `text` ≤ 1200 и каждого `reason` ≤ 240; у подтверждения и вопроса
   об оценке `reasons` пустые и равенство длин не проверяется;
4. число фильмов: ровно 3, если `find_movies` вернул не меньше трёх, иначе —
   сколько вернул поиск; поиск по названию (`search_movie`), вернувший один
   фильм, показывает один;
5. в `kind = question` не больше одного вопроса;
6. ни один фильм не содержит жанр из фактического `exclude_genres` хода;
   автоматические запреты приходят в том же списке, поэтому отдельного шага
   нет (120 §5, п. 7; ADR-051); запреты сверх лимита в запрос не попадают
   и проверку не отклоняют.

Свободное время не ослабляется никогда: фильм длиннее `available_minutes` —
ошибка проверки (contracts.md §5, п. 6; 120 §2.1).
"""

from __future__ import annotations

from cinematch.agents.tools import normalize_genre
from cinematch.overall.contracts import AgentOutput, EveningContext, MovieCard

# Пределы — contracts.md §8.
MAX_TEXT_LENGTH = 1200
MAX_REASON_LENGTH = 240
MOVIES_IN_RECOMMENDATION = 3


def validate_output(
    output: AgentOutput,
    *,
    found: list[MovieCard],
    available: int | None = None,
    context: EveningContext | None = None,
    excluded_genres: list[str] | None = None,
    allowed_ids: list[int] | None = None,
    title_found: int = 0,
) -> list[str]:
    """Причины, по которым ответ не прошёл проверку; пусто — ответ годен.

    `found` — все карточки, которые `find_movies` вернул за этот ход: модель
    может искать повторно, ослабляя критерии (120 §2.1), поэтому допустимы
    фильмы из любого поиска хода. `available` — размер лучшей выдачи хода:
    по нему решается, требует ли документ ровно три фильма. `excluded_genres`
    — пересечение жанров, фактически ушедших в `find_movies` за ход: при
    переполнении лимита часть запретов не передаётся, а запрет, не ушедший в
    конкретный запрос, не должен отклонять его фильм (ADR-051). `None` —
    поиска не было, проверка смотрит на полный `context.genre_avoid`.

    `allowed_ids` — `last_shown_ids` и `pending` хода: для `confirmation` и
    `feedback_question` модель может приложить карточку из прошлой подборки,
    которой нет в выдаче текущего хода (120 §5, п. 2). `title_found` — размер
    выдачи поиска по названию: один найденный фильм не требует «ровно три»
    (120 §5, п. 4).
    """
    errors: list[str] = []
    by_id = {card.movie_id: card for card in found}
    shows_movies = bool(output.movie_ids) or output.kind == "recommendations"
    session_kind = output.kind in ("confirmation", "feedback_question")

    if session_kind:
        errors += _session_id_errors(output, allowed_ids or [])
        errors += _length_errors(output, require_reasons=False)
    else:
        errors += _id_errors(output, by_id)
        errors += _length_errors(output)
        errors += _count_errors(output, found, available, shows_movies, title_found)

    if output.kind == "question" and output.text.count("?") > 1:
        errors.append("text: в вопросе не больше одного знака «?»")

    if context is not None:
        errors.extend(_context_errors(output, by_id, context, excluded_genres))

    return errors


def _id_errors(output: AgentOutput, by_id: dict[int, MovieCard]) -> list[str]:
    """Фильмы ответа есть в выдаче хода и не повторяются — 120 §5, п. 2."""
    errors: list[str] = []
    unknown = [movie_id for movie_id in output.movie_ids if movie_id not in by_id]
    if unknown:
        errors.append(
            "movie_ids: фильм "
            + ", ".join(str(movie_id) for movie_id in unknown)
            + " отсутствует в результате find_movies текущего хода"
        )
    if len(set(output.movie_ids)) != len(output.movie_ids):
        errors.append("movie_ids: фильмы не должны повторяться")
    return errors


def _session_id_errors(output: AgentOutput, allowed_ids: list[int]) -> list[str]:
    """Фильмы подтверждения берутся из прошлой подборки или `pending` — 120 §5, п. 2.

    Подтверждение и вопрос об оценке относятся к выбору, сделанному раньше:
    `find_movies` в этом ходе обычно не вызывается, поэтому проверять фильмы по
    выдаче хода нельзя. Модели разрешено приложить карточку выбранного фильма;
    допустимы только `last_shown_ids` и фильм ожидающего выбора.
    """
    errors: list[str] = []
    unknown = [movie_id for movie_id in output.movie_ids if movie_id not in allowed_ids]
    if unknown:
        errors.append(
            "movie_ids: фильм "
            + ", ".join(str(movie_id) for movie_id in unknown)
            + " отсутствует в последней подборке и ожидающем выборе"
        )
    if len(set(output.movie_ids)) != len(output.movie_ids):
        errors.append("movie_ids: фильмы не должны повторяться")
    return errors


def _length_errors(output: AgentOutput, *, require_reasons: bool = True) -> list[str]:
    """Длины текста, объяснений и их согласованность — 120 §5, п. 3."""
    errors: list[str] = []
    if len(output.text) > MAX_TEXT_LENGTH:
        errors.append(f"text: длиннее {MAX_TEXT_LENGTH} символов")
    if any(len(reason) > MAX_REASON_LENGTH for reason in output.reasons):
        errors.append(f"reasons: каждый элемент не длиннее {MAX_REASON_LENGTH} символов")
    # У confirmation и feedback_question объяснений нет: приложенная карточка
    # не требует reason (125 §2, «Формат ответа»).
    if require_reasons and len(output.reasons) != len(output.movie_ids):
        errors.append("reasons: длина должна совпадать с длиной movie_ids")
    return errors


def _count_errors(
    output: AgentOutput,
    found: list[MovieCard],
    available: int | None,
    shows_movies: bool,
    title_found: int = 0,
) -> list[str]:
    """Число фильмов ответа — 120 §5, п. 4."""
    search_size = len(found) if available is None else available
    # Поиск по названию вернул один фильм: правило «ровно три» к нему не
    # применяется, но показать этот фильм можно (120 §5, п. 4).
    search_size = max(search_size, title_found)
    if shows_movies and search_size >= MOVIES_IN_RECOMMENDATION:
        if len(output.movie_ids) != MOVIES_IN_RECOMMENDATION:
            return [
                f"movie_ids: поиск вернул {search_size} фильмов, в ответе должно быть ровно "
                f"{MOVIES_IN_RECOMMENDATION}"
            ]
        return []
    if len(output.movie_ids) > search_size:
        return [f"movie_ids: поиск вернул {search_size} фильмов, показать больше нельзя"]
    return []


def _context_errors(
    output: AgentOutput,
    by_id: dict[int, MovieCard],
    context: EveningContext,
    excluded_genres: list[str] | None = None,
) -> list[str]:
    """Запрещённые жанры и свободное время — жёсткие ограничения (contracts.md §5).

    `excluded_genres` — фактический `exclude_genres` хода; если поиска не было,
    проверка смотрит на полный `context.genre_avoid`, как раньше.
    """
    errors: list[str] = []
    avoid_source = excluded_genres if excluded_genres is not None else context.genre_avoid
    avoid = {normalize_genre(name) for name in avoid_source or []}
    for movie_id in output.movie_ids:
        card = by_id.get(movie_id)
        if card is None:
            continue
        if avoid and {normalize_genre(name) for name in card.genres} & avoid:
            errors.append(f"movie_ids: фильм {movie_id} содержит запрещённый жанр")
        if (
            context.available_minutes is not None
            and card.runtime is not None
            and card.runtime > context.available_minutes
        ):
            errors.append(f"movie_ids: фильм {movie_id} длиннее {context.available_minutes} минут")
    return errors
