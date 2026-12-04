"""Оркестратор модуля ИИ-агентов — agents/146, agents/130 §1–2.

Один ход диалога — одна функция `handle_user_turn`; согласие приходит отдельной
функцией `set_consent` (130 §2, ADR-033). Здесь живут инварианты, которые
документ закрепляет за кодом, а не за промптом (ADR-002):

* этапы `consent`, `onboarding`, `dialog`, `confirm_delete` и их переходы
  (146 §1–7); `/start` — приветствие этапа без классификатора и модели;
* согласие кнопкой и текстом через `parse_consent`, модель до согласия не
  вызывается (ADR-043);
* проверка каталога до классификатора (ADR-046), один активный ход на
  пользователя (`SESSION_BUSY`) и тайм-аут хода `TURN_TIMEOUT_S`;
* профиль вкуса считается кодом и подставляется в `{profile}`, в трассу
  добавляется шаг «Оценки» (ADR-048);
* склейка `RecommendedMovie` из карточки модуля данных и `reason` агента
  (contracts §2.2);
* удаление данных выполняет код после подтверждения на этапе
  `confirm_delete`; инструмента удаления у агента нет.

Функции модуля данных синхронные, поэтому служебные вызовы идут через
`asyncio.to_thread` (ADR-047). Промпты и тексты — только из документов:
промпты из `prompts/` (125, ADR-037), тексты для пользователя — 110 §2 и §5,
ошибки — contracts §6.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

from cinematch.agents.agent import PENDING_NONE, CineMatchAgent, format_today
from cinematch.agents.classifier import (
    Classifier,
    ClassifierError,
    DialogState,
    normalize_phrase,
    parse_consent,
)
from cinematch.agents.llm import LlmClient, LlmModels, TurnUsage
from cinematch.agents.prompt_loader import PromptLibrary, load_prompts
from cinematch.data import api as data_api
from cinematch.data.schemas import PendingFeedback
from cinematch.overall.config import DEFAULT_TURN_TIMEOUT_S, Settings, load_settings
from cinematch.overall.contracts import (
    AgentResponse,
    AgentTrace,
    CityVariant,
    MovieCard,
    PendingChoice,
    RecommendedMovie,
    RequestClass,
    SessionState,
    Stage,
)
from cinematch.overall.errors import USER_MESSAGES, ErrorCode, ServiceError
from cinematch.overall.logging import write_event

type ProgressFn = Callable[[str, str], None]
type ModelsFactory = Callable[[TurnUsage], LlmModels]

# Служебное сообщение — contracts §4.1, 146 §3.
START_COMMAND = "/start"

# Пределы хода — contracts §8.
MAX_INPUT_LENGTH = 1000
MAX_MESSAGES = 20
MAX_SHOWN = 50
MAX_SHOWN_LAST = 3

# История модели хранится в JSON-режиме (contracts §2.5, ADR-047).
TYPE_ADAPTER = ModelMessagesTypeAdapter

# Событие `classify` и его фраза — 146 §8, 110 §4.
CLASSIFY_PROGRESS = "Определяю, что вы написали…"

# Текст согласия — 110 §2, дословно; изменяется только вместе с ADR-033.
CONSENT_TEXT = (
    "CineMatch хранит ваши сообщения, город, историю выборов и оценок — "
    "только на этом компьютере, в локальной базе.\n\n"
    "Чтобы подобрать фильм, текст сообщения и краткие сведения о ваших вкусах "
    "передаются внешнему провайдеру языковой модели (RouterAI); сервер "
    "провайдера может находиться за рубежом. Имя, почта и другие данные, по "
    "которым вас можно опознать, не передаются.\n\n"
    "Фильмы и постеры приходят из TMDB, погода — из Open-Meteo.\n\n"
    "Удалить всё можно одной фразой «удали мои данные» или кнопкой в разделе "
    "«Мои данные». Без согласия CineMatch не сохраняет данные и не обращается "
    "к модели."
)

# Отказ от согласия — 110 §2: тот же текст и одна строка.
CONSENT_REFUSED_TEXT = (
    CONSENT_TEXT + "\n\nБез согласия я не смогу сохранять данные и обращаться к модели. "
    "Если передумаете — нажмите «Принимаю» или напишите «принимаю»."
)

# Тексты диалога — 110 §5, дословно.
# Перечень доступных критериев — 110 §5: одна строка без списка, в приветствии
# после города и в `/start`.
GREETING_HINTS = (
    "Можно указать: настроение, сколько есть времени, с кем смотрите, "
    "жанры — желательные и нежелательные, годы, минимальный рейтинг."
)
CITY_PROMPT = "Напишите город, в котором будете смотреть кино, — учту погоду."
CITY_SAVED_TEMPLATE = "Записал: {city}. Что за вечер — устали, есть время? " + GREETING_HINTS
CITY_OPTIONS_TEMPLATE = "Нашёл несколько вариантов: {options}. Какой ваш?"
DELETE_PROMPT = (
    "Удалить оценки, историю и настройки? Это действие нельзя отменить. Ответьте «да» или «нет»."
)
DELETE_HELP = (
    "Удалятся оценки, история выборов, город и настройки. Каталог фильмов "
    "останется. Ответьте «да» или «нет»."
)
DELETE_DONE = "Готово, данные удалены."
DELETE_CANCELLED = "Хорошо, оставил как было. Чем помочь с выбором?"
OFF_TOPIC_TEXT = (
    "Я помогаю только с выбором фильмов. Расскажите, какое настроение и сколько "
    "есть времени, — подберу что-нибудь на вечер. Если подборка не подошла, "
    "напишите, что не так: жанр, длительность, настроение."
)
UNSAFE_TEXT = "С этим не помогу. Могу подобрать фильм на вечер — расскажите о настроении."

# Приветствия `/start` на этапе `dialog` — contracts §4.1, 110 §5, 115 §5.
START_GREETING = (
    "С возвращением! Какой сегодня вечер: настроение, сколько есть времени, с кем "
    "смотрите? " + GREETING_HINTS
)
PENDING_GREETING = (
    "С возвращением! Вчера вы выбрали «{title}» ({year}). Как вам — на сколько из 10?"
)
PENDING_GREETING_NO_YEAR = "С возвращением! Вчера вы выбрали «{title}». Как вам — на сколько из 10?"

# Порядковые числительные выбора варианта города — 146 §5, п. 1.
CITY_ORDINALS: dict[str, int] = {
    "первый": 0,
    "первая": 0,
    "второй": 1,
    "вторая": 1,
    "третий": 2,
    "третья": 2,
    "четвертый": 3,
    "четвертая": 3,
    "пятый": 4,
    "пятая": 4,
}

# Номер варианта цифрой: «1» … «5» — тот же порядок, что у числительных.
CITY_DIGITS: frozenset[str] = frozenset("12345")

# Вопрос об удалении определяется локально — 146 §7: «?» или слова.
QUESTION_WORDS: frozenset[str] = frozenset({"что", "какие", "как", "какой", "какая"})

# Коды модуля данных: в журнале у них `layer = data` (contracts §6).
DATA_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.CITY_NOT_FOUND,
        ErrorCode.CATALOG_EMPTY,
        ErrorCode.DATA_UNAVAILABLE,
    }
)

# Коды, при которых запрос к модели повторялся: `retry = true` (config §2).
RETRY_CODES: frozenset[ErrorCode] = frozenset(
    {ErrorCode.LLM_UNAVAILABLE, ErrorCode.LLM_INVALID_OUTPUT}
)

# Действие шага «Оценки» записывается словами: инструмент не вызывается
# (ADR-048, contracts §2.7).
PROFILE_STEP = AgentTrace(
    step="Оценки",
    action="профиль из оценок",
    summary="профиль учтён",
)

# Блокировки ходов живут в памяти процесса (ADR-046, 146 §9).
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


class Orchestrator:
    """Этапы сессии, инварианты и сборка `AgentResponse` (agents/150, 146)."""

    def __init__(
        self,
        *,
        data: Any,
        prompts: PromptLibrary,
        models_factory: ModelsFactory | None = None,
        settings: Settings | None = None,
        turn_timeout_s: float | None = None,
    ) -> None:
        self.data = data
        self.prompts = prompts
        if models_factory is None:
            resolved = settings if settings is not None else load_settings()
            client = LlmClient(resolved)
            models_factory = client.for_turn
            if turn_timeout_s is None:
                turn_timeout_s = resolved.turn_timeout_s
        self.models_factory: ModelsFactory = models_factory
        self.turn_timeout_s = (
            turn_timeout_s if turn_timeout_s is not None else DEFAULT_TURN_TIMEOUT_S
        )

    # --- Публичные функции хода -------------------------------------------

    async def handle_user_turn(
        self,
        user_id: str,
        message: str,
        movie_id: int | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AgentResponse:
        """Обработать одно сообщение — agents/130 §1, 146 §1–2."""
        started = time.monotonic()

        if not message.strip():
            stage = await self._peek_stage(user_id)
            return self._error(ErrorCode.INVALID_INPUT, stage, started, user_id=user_id)
        if len(message) > MAX_INPUT_LENGTH:
            stage = await self._peek_stage(user_id)
            return self._error(ErrorCode.INPUT_TOO_LONG, stage, started, user_id=user_id)

        lock = await try_acquire_turn(user_id)
        if lock is None:
            stage = await self._peek_stage(user_id)
            # Схема `SessionBusy` — `active_stage`, `waited_ms` (140).
            write_event(
                "SessionBusy",
                user_id=user_id,
                payload={"active_stage": stage, "waited_ms": 0},
            )
            return self._error(
                ErrorCode.SESSION_BUSY, stage, started, user_id=user_id, journal=False
            )

        usage = TurnUsage()
        stage: dict[str, Stage] = {"value": "consent"}
        request_class: dict[str, RequestClass | None] = {"value": None}
        result: dict[str, str] = {"value": "error"}
        # Число вызовов инструментов за ход — поле `tool_calls` журнала (146 §10).
        tool_calls: dict[str, int] = {"value": 0}
        try:
            models = self.models_factory(usage)
            agent = CineMatchAgent(models, self.prompts, self.data)
            classifier = Classifier(models.classifier, self.prompts)
            async with asyncio.timeout(self.turn_timeout_s):
                response = await self._turn(
                    user_id=user_id,
                    message=message,
                    movie_id=movie_id,
                    on_progress=on_progress,
                    agent=agent,
                    classifier=classifier,
                    started=started,
                    stage=stage,
                    request_class=request_class,
                    tool_calls=tool_calls,
                )
            result["value"] = (
                response.type if response.type != "error" else str(response.error_code)
            )
            return response
        except TimeoutError:
            result["value"] = str(ErrorCode.LIMIT_EXCEEDED)
            return self._error(ErrorCode.LIMIT_EXCEEDED, stage["value"], started, user_id=user_id)
        except ClassifierError:
            # Два невалидных ответа классификатора: агент не вызывается,
            # пользователь получает отказ по теме (120 §4, ADR-005).
            write_event(
                "GuardrailTriggered",
                user_id=user_id,
                payload={"rule": "limit", "retried": True},
            )
            result["value"] = "message"
            return AgentResponse(
                type="message",
                text=OFF_TOPIC_TEXT,
                movies=[],
                trace=[],
                stage="dialog",
            )
        except ServiceError as error:
            result["value"] = str(error.code)
            return self._error(error.code, stage["value"], started, user_id=user_id)
        finally:
            release_turn(user_id, lock)
            self._log_turn(
                user_id,
                stage["value"],
                request_class["value"],
                started,
                usage,
                result["value"],
                tool_calls["value"],
            )

    async def set_consent(self, user_id: str, accepted: bool) -> AgentResponse:
        """Согласие кнопкой — agents/130 §2, contracts §4.2, ADR-033."""
        return await self._set_consent(user_id, accepted, source="web")

    # --- Согласие ---------------------------------------------------------

    async def _set_consent(self, user_id: str, accepted: bool, *, source: str) -> AgentResponse:
        """Сохранить согласие и перейти в `onboarding` — 146 §4.

        В базе источник всегда `web` (data/120 §5: `CHECK (source IN ('web'))`);
        `source` различает кнопку и текст только в журнале (140: `web`, `chat`).
        """
        if not accepted:
            # Ничего не сохраняется, этап остаётся `consent` (146 §4).
            return AgentResponse(
                type="consent",
                text=CONSENT_REFUSED_TEXT,
                movies=[],
                trace=[],
                stage="consent",
            )

        await self._call(self.data.save_consent, user_id, "web")
        await self._call(self.data.save_session_state, user_id, SessionState(stage="onboarding"))
        # `source` различает кнопку (`web`) и текст (`chat`) в журнале — 140.
        write_event("ConsentAccepted", user_id=user_id, payload={"source": source})
        return AgentResponse(
            type="question",
            text=CITY_PROMPT,
            movies=[],
            trace=[],
            stage="onboarding",
        )

    # --- Ход --------------------------------------------------------------

    async def _turn(
        self,
        *,
        user_id: str,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        stage: dict[str, Stage],
        request_class: dict[str, RequestClass | None],
        tool_calls: dict[str, int],
    ) -> AgentResponse:
        """Шаги 2–11 таблицы 146 §1 после проверки длины сообщения.

        Этап и класс запроса записываются в словари: они нужны журналу хода
        даже тогда, когда дальше случилась ошибка.
        """
        user = await self._call(self.data.get_user, user_id)
        resolved = await self._resolve(user_id, user)
        stage["value"] = resolved.stage

        # Порядок как в псевдокоде 146 §2: событие `classify` — сразу после
        # загрузки сессии, до проверки `/start` и до классификатора.
        self._emit(on_progress, "classify", CLASSIFY_PROGRESS, user_id=user_id, started=started)

        if message == START_COMMAND:
            # Шаг 3: приветствие этапа, без классификатора и модели.
            return self._start(resolved, user_id)

        if resolved.stage == "consent":
            request_class["value"] = parse_consent(message)
            if request_class["value"] is RequestClass.YES:
                return await self._set_consent(user_id, True, source="chat")
            return AgentResponse(
                type="consent",
                text=CONSENT_REFUSED_TEXT,
                movies=[],
                trace=[],
                stage="consent",
            )

        if resolved.stage == "onboarding":
            assert resolved.state is not None
            return await self._onboarding(user_id, resolved.state, message, started)

        if resolved.stage == "confirm_delete":
            assert resolved.state is not None
            return await self._confirm_delete(
                user_id,
                resolved.state,
                message,
                classifier,
                started,
                request_class,
            )

        assert resolved.state is not None
        return await self._dialog(
            user_id=user_id,
            user=user,
            state=resolved.state,
            feedback=resolved.feedback,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            classifier=classifier,
            started=started,
            request_class=request_class,
            tool_calls=tool_calls,
        )

    async def _resolve(self, user_id: str, user: dict[str, Any] | None) -> _Resolved:
        """Этап и состояние сессии — 120 §3, 146 §1, шаг 2."""
        if user is None or not user.get("consent_at"):
            # До согласия сессия не читается и не создаётся (120 §3).
            return _Resolved(stage="consent", state=None, feedback=None)

        state = await self._call(self.data.get_session_state, user_id)

        if not user.get("city"):
            if state is None:
                state = SessionState(stage="onboarding")
            state.stage = "onboarding"
            return _Resolved(stage="onboarding", state=state, feedback=None)

        if state is None:
            # Этап `confirm_delete` не восстанавливается: без сессии — диалог.
            state = SessionState(stage="dialog")

        if state.stage == "confirm_delete":
            return _Resolved(stage="confirm_delete", state=state, feedback=None)

        # Побеждает база: `pending` — кэш, источник истины — таблица выборов.
        feedback = await self._call(self.data.get_pending_feedback, user_id)
        state.pending = (
            PendingChoice(choice_id=feedback.choice_id, movie_id=feedback.movie.movie_id)
            if feedback is not None
            else None
        )
        state.stage = "dialog"
        return _Resolved(stage="dialog", state=state, feedback=feedback)

    def _start(self, resolved: _Resolved, user_id: str) -> AgentResponse:
        """Приветствие этапа — 146 §3. Модель и классификатор не вызываются."""
        if resolved.stage == "consent":
            return AgentResponse(
                type="consent",
                text=CONSENT_TEXT,
                movies=[],
                trace=[],
                stage="consent",
            )

        state = resolved.state
        assert state is not None

        if resolved.stage == "onboarding":
            if state.city_options:
                options = ", ".join(city_option_label(item) for item in state.city_options)
                text = CITY_OPTIONS_TEMPLATE.format(options=options)
            else:
                text = CITY_PROMPT
            return AgentResponse(
                type="question", text=text, movies=[], trace=[], stage="onboarding"
            )

        if resolved.stage == "confirm_delete":
            return AgentResponse(
                type="confirmation",
                text=DELETE_PROMPT,
                movies=[],
                trace=[],
                stage="confirm_delete",
            )

        if resolved.feedback is not None:
            # Вопрос об оценке — событие `RatingRequested` (135, 140 §1).
            write_event(
                "RatingRequested",
                user_id=user_id,
                payload={
                    "choice_id": resolved.feedback.choice_id,
                    "days_since": days_since(resolved.feedback.chosen_at),
                },
            )
            return AgentResponse(
                type="feedback_question",
                text=pending_greeting(resolved.feedback),
                movies=[],
                trace=[],
                stage="dialog",
            )
        return AgentResponse(
            type="message",
            text=START_GREETING,
            movies=[],
            trace=[],
            stage="dialog",
        )

    # --- Онбординг --------------------------------------------------------

    async def _onboarding(
        self, user_id: str, state: SessionState, message: str, started: float
    ) -> AgentResponse:
        """Город: варианты, сохранение, ошибка — 146 §5. Модель не вызывается."""
        if state.city_options:
            chosen = match_city_option(message, state.city_options)
            if chosen is not None:
                return await self._save_city(user_id, state, chosen)

        query = message.strip()
        if not query or len(query) > 100:
            return self._error(ErrorCode.CITY_NOT_FOUND, "onboarding", started, user_id=user_id)

        variants = await self._call(self.data.resolve_city, query)
        if not variants:
            return self._error(ErrorCode.CITY_NOT_FOUND, "onboarding", started, user_id=user_id)

        if len(variants) == 1:
            return await self._save_city(user_id, state, variants[0])

        state.city_options = variants
        await self._call(self.data.save_session_state, user_id, state)
        options = ", ".join(city_option_label(item) for item in variants)
        return AgentResponse(
            type="question",
            text=CITY_OPTIONS_TEMPLATE.format(options=options),
            movies=[],
            trace=[],
            stage="onboarding",
        )

    async def _save_city(
        self, user_id: str, state: SessionState, variant: CityVariant
    ) -> AgentResponse:
        """Сохранить город и перейти в диалог — 146 §5, п. 3."""
        await self._call(
            self.data.save_user_settings,
            user_id,
            variant.name,
            variant.latitude,
            variant.longitude,
        )
        state.city_options = []
        state.stage = "dialog"
        await self._call(self.data.save_session_state, user_id, state)
        # Схема `CitySaved` — `city`, `region`, `country` (140).
        write_event(
            "CitySaved",
            user_id=user_id,
            payload={
                "city": variant.name,
                "region": variant.region,
                "country": variant.country,
            },
        )
        return AgentResponse(
            type="message",
            text=CITY_SAVED_TEMPLATE.format(city=city_label(variant)),
            movies=[],
            trace=[],
            stage="dialog",
        )

    # --- Подтверждение удаления -------------------------------------------

    async def _confirm_delete(
        self,
        user_id: str,
        state: SessionState,
        message: str,
        classifier: Classifier,
        started: float,
        request_class: dict[str, RequestClass | None],
    ) -> AgentResponse:
        """Подтверждение удаления — 146 §7; данные удаляет только код."""
        if looks_like_question(message):
            # Вопрос о том, что удалится: классификатор не вызывается, этап цел.
            return AgentResponse(
                type="confirmation",
                text=DELETE_HELP,
                movies=[],
                trace=[],
                stage="confirm_delete",
            )

        try:
            classification = await classifier.classify(
                message, stage="confirm_delete", user_id=user_id
            )
        except ClassifierError:
            state.stage = "dialog"
            await self._call(self.data.save_session_state, user_id, state)
            write_event("GuardrailTriggered", user_id=user_id, payload={"rule": "limit"})
            return AgentResponse(
                type="message",
                text=DELETE_CANCELLED,
                movies=[],
                trace=[],
                stage="dialog",
            )

        request_class["value"] = classification.request_class
        if classification.request_class is not RequestClass.YES:
            state.stage = "dialog"
            await self._call(self.data.save_session_state, user_id, state)
            return AgentResponse(
                type="message",
                text=DELETE_CANCELLED,
                movies=[],
                trace=[],
                stage="dialog",
            )

        deleted = await self._call(self.data.delete_user_data, user_id)
        await self._call(self.data.clear_session_state, user_id)
        write_event("UserDataDeleted", user_id=user_id, payload=deleted)
        return AgentResponse(
            type="message",
            text=DELETE_DONE,
            movies=[],
            trace=[],
            stage="consent",
        )

    # --- Диалог -----------------------------------------------------------

    async def _dialog(
        self,
        *,
        user_id: str,
        user: dict[str, Any] | None,
        state: SessionState,
        feedback: PendingFeedback | None,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        classifier: Classifier,
        started: float,
        request_class: dict[str, RequestClass | None],
        tool_calls: dict[str, int],
    ) -> AgentResponse:
        """Этап `dialog`: каталог, классификатор, агент — 146 §2, шаги 5–11."""
        size = await self._call(self.data.get_catalog_size)
        if size == 0:
            # Проверка каталога — до классификатора и агента (ADR-046).
            return self._error(ErrorCode.CATALOG_EMPTY, "dialog", started, user_id=user_id)

        classification = await classifier.classify(
            message,
            stage="dialog",
            user_id=user_id,
            # Признак этапа — строкой промпта, без истории диалога (ADR-053).
            dialog=DialogState(
                shown=bool(state.last_shown_ids),
                pending=state.pending is not None,
                asked=state.clarifications_asked > 0,
            ),
        )
        request_class["value"] = classification.request_class

        if classification.request_class is RequestClass.DELETE_DATA:
            state.stage = "confirm_delete"
            await self._call(self.data.save_session_state, user_id, state)
            return AgentResponse(
                type="confirmation",
                text=DELETE_PROMPT,
                movies=[],
                trace=[],
                stage="confirm_delete",
            )

        if classification.request_class in (RequestClass.OFF_TOPIC, RequestClass.UNSAFE):
            # Класс и без текста сообщения — 140: `OffTopicRejected`.
            write_event(
                "OffTopicRejected",
                user_id=user_id,
                payload={"class": str(classification.request_class)},
            )
            unsafe = classification.request_class is RequestClass.UNSAFE
            return AgentResponse(
                type="message",
                text=UNSAFE_TEXT if unsafe else OFF_TOPIC_TEXT,
                movies=[],
                trace=[],
                stage="dialog",
            )

        return await self._agent_turn(
            user_id=user_id,
            user=user,
            state=state,
            feedback=feedback,
            message=message,
            movie_id=movie_id,
            on_progress=on_progress,
            agent=agent,
            started=started,
            tool_calls=tool_calls,
        )

    async def _agent_turn(
        self,
        *,
        user_id: str,
        user: dict[str, Any] | None,
        state: SessionState,
        feedback: PendingFeedback | None,
        message: str,
        movie_id: int | None,
        on_progress: ProgressFn | None,
        agent: CineMatchAgent,
        started: float,
        tool_calls: dict[str, int],
    ) -> AgentResponse:
        """Профиль, агент, склейка карточек, сохранение — 146 §6, ADR-048."""
        # Профиль считает код и подставляет в {profile}; шаг «Оценки» идёт
        # первым в трассе (contracts §2.7, ADR-048).
        profile = await self._call(self.data.get_user_profile, user_id)
        history = decode_history(state.messages)
        city = str(user.get("city") or "") if user is not None else ""

        turn = await agent.run(
            user_id=user_id,
            message=message,
            state=state,
            profile=profile,
            history=history,
            today=format_today(date.today()),
            city=city,
            pending_feedback=pending_placeholder(feedback),
            movie_id=movie_id,
            on_progress=self._progress_sink(on_progress, user_id=user_id, started=started),
        )

        movies = glue_movies(turn.output.movie_ids, turn.output.reasons, turn.movies)
        tool_calls["value"] = turn.tool_calls

        state.context = turn.context
        state.messages = history_records(turn.messages)
        state.pending = turn.pending
        if turn.output.movie_ids:
            # Новая подборка: последняя показанная тройка и вытеснение старых.
            state.last_shown_ids = list(turn.output.movie_ids[:MAX_SHOWN_LAST])
            state.shown_ids = _append_shown(state.shown_ids, turn.output.movie_ids)
        if turn.output.kind == "question":
            state.clarifications_asked += 1
        elif turn.output.kind == "recommendations":
            state.clarifications_asked = 0
        state.stage = "dialog"
        await self._call(self.data.save_session_state, user_id, state)

        return AgentResponse(
            type=turn.output.kind,
            text=turn.output.text,
            movies=movies,
            trace=[PROFILE_STEP, *turn.trace],
            stage="dialog",
        )

    # --- Служебное --------------------------------------------------------

    async def _peek_stage(self, user_id: str) -> Stage:
        """Этап для ответа об ошибке до основного хода; отказ базы — `consent`."""
        try:
            user = await self._call(self.data.get_user, user_id)
            if user is None or not user.get("consent_at"):
                return "consent"
            if not user.get("city"):
                return "onboarding"
            state = await self._call(self.data.get_session_state, user_id)
            if state is not None and state.stage == "confirm_delete":
                return "confirm_delete"
            return "dialog"
        except ServiceError:
            return "consent"

    async def _call(self, function: Callable[..., Any], *args: Any) -> Any:
        """Синхронная функция модуля данных — в пуле потоков (ADR-047)."""
        return await asyncio.to_thread(function, *args)

    def _error(
        self,
        code: ErrorCode,
        stage: Stage,
        started: float,
        *,
        user_id: str | None = None,
        journal: bool = True,
    ) -> AgentResponse:
        """Ответ с ошибкой из общего каталога — contracts §6.

        `layer` в журнале — источник кода: коды модуля данных помечаются
        `data`, остальные — `agents`. `retry` — был ли повтор запроса к модели:
        он есть только у `LLM_UNAVAILABLE` и `LLM_INVALID_OUTPUT` (config §2).
        """
        if journal:
            write_event(
                "error",
                user_id=user_id,
                payload={
                    "code": str(code),
                    "layer": "data" if code in DATA_CODES else "agents",
                    "stage": stage,
                    "duration_ms": _duration_ms(started),
                    "retry": code in RETRY_CODES,
                },
            )
        return AgentResponse(
            type="error",
            text=USER_MESSAGES[code],
            movies=[],
            trace=[],
            stage=stage,
            error_code=str(code),
        )

    def _emit(
        self,
        on_progress: ProgressFn | None,
        step: str,
        text: str,
        *,
        user_id: str,
        started: float,
    ) -> None:
        """Событие хода: ошибка обработчика не прерывает ход (contracts §3, п. 2).

        Отправка события пишется в журнал как `ProgressEmitted` (135, 140):
        `step` и время от начала хода — диагностика задержек, NFR-AG-17.
        """
        if on_progress is None:
            return
        write_event(
            "ProgressEmitted",
            user_id=user_id,
            payload={"step": step, "duration_ms": _duration_ms(started)},
        )
        try:
            on_progress(step, text)
        except Exception:
            return

    def _progress_sink(
        self, on_progress: ProgressFn | None, *, user_id: str, started: float
    ) -> ProgressFn | None:
        """Безопасная обёртка прогресса для агента и реестра инструментов."""
        if on_progress is None:
            return None
        return lambda step, text: self._emit(
            on_progress, step, text, user_id=user_id, started=started
        )

    def _log_turn(
        self,
        user_id: str,
        stage: Stage,
        request_class: RequestClass | None,
        started: float,
        usage: TurnUsage,
        result: str,
        tool_calls: int,
    ) -> None:
        """Запись `turn` — 146 §10; текста сообщения и промптов в ней нет.

        Поля — `stage` (этап, на котором начался ход), `class`, `tool_calls`,
        `model_calls`, `duration_ms`, `tokens_in`, `tokens_out`, `result`;
        `tool_calls` — число вызовов инструментов агента в этом ходе,
        `model_calls` — вызовов модели (NFR-AG-10).
        """
        write_event(
            "turn",
            user_id=user_id,
            payload={
                "stage": stage,
                "class": str(request_class) if request_class is not None else None,
                "tool_calls": tool_calls,
                "model_calls": usage.model_calls,
                "duration_ms": _duration_ms(started),
                "tokens_in": usage.tokens_in,
                "tokens_out": usage.tokens_out,
                "result": result,
            },
        )


class _Resolved:
    """Этап, состояние сессии и неоценённый выбор одного хода (120 §3)."""

    __slots__ = ("feedback", "stage", "state")

    def __init__(
        self,
        *,
        stage: Stage,
        state: SessionState | None,
        feedback: PendingFeedback | None,
    ) -> None:
        self.stage = stage
        self.state = state
        self.feedback = feedback


def _append_shown(shown: list[int], movie_ids: list[int]) -> list[int]:
    """Дописать показанные фильмы без повторов; старые вытесняются — 120 §3, п. 4."""
    result = list(shown)
    for movie_id in movie_ids:
        if movie_id not in result:
            result.append(movie_id)
    return result[-MAX_SHOWN:]


def _duration_ms(started: float) -> int:
    """Длительность хода в миллисекундах для журнала (NFR-AG-13)."""
    return int((time.monotonic() - started) * 1000)


_default: Orchestrator | None = None


def default_orchestrator() -> Orchestrator:
    """Оркестратор процесса: настройки и промпты читаются при первом обращении."""
    global _default
    if _default is None:
        _default = Orchestrator(data=data_api, prompts=load_prompts())
    return _default


async def handle_user_turn(
    user_id: str,
    message: str,
    movie_id: int | None = None,
    on_progress: ProgressFn | None = None,
) -> AgentResponse:
    """Функция хода модуля агентов — agents/130 §1, contracts §3."""
    return await default_orchestrator().handle_user_turn(user_id, message, movie_id, on_progress)


async def set_consent(user_id: str, accepted: bool) -> AgentResponse:
    """Согласие кнопкой — agents/130 §2, contracts §4.2."""
    return await default_orchestrator().set_consent(user_id, accepted)


__all__ = [
    "CITY_OPTIONS_TEMPLATE",
    "CITY_PROMPT",
    "CONSENT_REFUSED_TEXT",
    "CONSENT_TEXT",
    "DELETE_CANCELLED",
    "DELETE_DONE",
    "DELETE_HELP",
    "DELETE_PROMPT",
    "OFF_TOPIC_TEXT",
    "START_COMMAND",
    "START_GREETING",
    "UNSAFE_TEXT",
    "Orchestrator",
    "city_label",
    "city_option_label",
    "decode_history",
    "default_orchestrator",
    "glue_movies",
    "handle_user_turn",
    "history_records",
    "is_turn_active",
    "looks_like_question",
    "match_city_option",
    "pending_greeting",
    "pending_placeholder",
    "release_turn",
    "set_consent",
    "try_acquire_turn",
]
