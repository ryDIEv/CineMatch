"""Константы оркестратора: пределы, служебные коды и шаги — agents/146, 130.

Значения не меняются при разбиении: их читают этапы сессии, журнал и ответы.
Тексты для пользователя живут отдельно — `texts.py` (110 §2, §5).
"""

from __future__ import annotations

from pydantic_ai.messages import ModelMessagesTypeAdapter

from cinematch.overall.contracts import AgentTrace
from cinematch.overall.errors import ErrorCode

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
