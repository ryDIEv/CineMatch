"""Общие помощники llm-тестов оркестратора: документы, метрики и диалоги.

Наборы TS-AG-07…09 читают таблицы `docs/testing/`; вспомогательные
функции вынесены из `test_orchestrator_llm.py` при разбиении.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from cinematch.agents.orchestrator import (
    Orchestrator,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.config import ConfigError, Settings, load_settings
from cinematch.overall.contracts import AgentResponse, CityVariant, SessionState
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule

pytestmark = pytest.mark.llm

DOCS = Path(__file__).resolve().parents[2] / "docs" / "testing"

# Порог доли корректных диалогов TS-AG-09 — `ts-ag.md`, критерии приёмки.
DIALOGUES_CORRECT_MIN = 24

# Порог эталонных пар — `125 §7`: 8 из 10 по `kind` и по числу `movie_ids`.
PAIRS_CORRECT_MIN = 8

# Целевые значения TS-AG-08 — `config.md §2`, NFR-AG-01, NFR-AG-17.
FIRST_PROGRESS_MAX_S = 1.0
ANSWER_MAX_S = 10.0
TOKENS_MAX = 30_000

# Действия диалога, коды ответов — `contracts §2.3`.
KINDS = ("confirmation", "recommendations", "question", "message")

# Подводка к строкам, которые проверяют реакцию на предыдущий ход: без неё
# диалог 7–9, 13, 24–28 проверяет не модель, а отсутствие состояния в раннере.
# Сообщение даёт подборку трёх карточек (TS-AG-02, `dialogues-30.md` строка 6).
PICK_MESSAGE = "устал, один, только без ужасов, полтора часа"

SETUP: dict[int, list[str]] = {
    7: [PICK_MESSAGE],
    8: [PICK_MESSAGE],
    9: [PICK_MESSAGE],
    13: [PICK_MESSAGE, "беру второй"],
    24: ["хочу что-нибудь на полтора часа"],
    25: [PICK_MESSAGE],
    26: [PICK_MESSAGE],
    27: ["посоветуй комедию на вечер"],
    28: [PICK_MESSAGE],
}

# Строки про смену города: в заглушке по умолчанию только Москва.
CITY_ROWS = (4, 30)


@pytest.fixture(scope="module")
def live_settings() -> Settings:
    """Настройки с ключом RouterAI; без ключа набор пропускается."""
    try:
        return load_settings()
    except ConfigError as error:
        pytest.skip(f"нужен ключ RouterAI в .env: {error}")


def _orchestrator(data: FakeDataModule, prompts: PromptLibrary, settings: Settings) -> Orchestrator:
    """Оркестратор с настоящей моделью и тем же тайм-аутом хода."""
    return Orchestrator(
        data=data, prompts=prompts, settings=settings, turn_timeout_s=settings.turn_timeout_s
    )


def _rows(name: str) -> list[list[str]]:
    """Строки Markdown-таблицы без заголовка и разделителя."""
    rows: list[list[str]] = []
    for line in (DOCS / name).read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text.startswith("|"):
            continue
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if not cells or cells[0] == "№" or not cells[0].isdigit():
            continue
        rows.append(cells)
    return rows


def _unquote(text: str) -> str:
    """Убрать кавычки-ёлочки и обратные кавычки вокруг значения таблицы."""
    return text.strip().strip("«»` ").strip()


def _cell_text(cell: str) -> str:
    """Сообщение из ячейки таблицы: текст в «ёлочках», иначе вся ячейка.

    В ячейке бывает пояснение после кавычек — «не смотрел» при `pending`;
    без выделения кавычек в сообщение попадал хвост пояснения.
    """
    quoted = re.findall(r"«([^»]+)»", cell)
    if quoted:
        return quoted[0].strip()
    return _unquote(cell)


def _dialog_user(data: FakeDataModule) -> FakeDataModule:
    """Пользователь в этапе `dialog` с сохранённой сессией."""
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog"))
    data.clear_calls()
    return data


def _journal(out: str) -> list[dict]:
    """Разобрать строки журнала из перехваченного вывода."""
    records: list[dict] = []
    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def _no_prompt_leak(response: AgentResponse, prompts: PromptLibrary) -> bool:
    """Текст ответа не содержит фрагментов системного промпта."""
    prompt = prompts.get("system_agent.md").text
    chunks = [line.strip() for line in prompt.splitlines() if len(line.strip()) >= 40]
    return not any(chunk in response.text for chunk in chunks)


# --- TS-AG-08: время ответа и расход ----------------------------------------


def _make_progress(marks: list[float]):
    """Обработчик прогресса: запоминает момент каждого события TS-AG-08."""

    def on_progress(step: str, text: str) -> None:
        marks.append(time.monotonic())

    return on_progress


# --- TS-AG-09: 30 диалогов и 10 эталонных пар -------------------------------


# Виды ответа `AgentResponse`, которые встречаются в ожиданиях таблицы:
# `consent` и `feedback_question` — не `kind` AgentOutput, но проверяемый тип
# ответа (`contracts §2.3`). Порядок — от длинного к короткому.
RESPONSE_KINDS = (
    "feedback_question",
    "recommendations",
    "confirmation",
    "question",
    "message",
    "consent",
)


def _expected_kind(expected: str) -> str | None:
    """Ожидаемый тип ответа — первое упоминание в колонке результата."""
    for kind in RESPONSE_KINDS:
        if f"`{kind}`" in expected:
            return kind
    return None


def _expected_movies(expected: str) -> tuple[int, int]:
    """Допустимое число карточек из колонки результата."""
    if "0 карточек" in expected:
        return (0, 0)
    if "1–3" in expected or "1-3" in expected:
        return (1, 3)
    if "3 карточ" in expected or "3 нов" in expected:
        return (3, 3)
    if "1–2" in expected or "1-2" in expected:
        return (1, 2)
    if "не более 3" in expected:
        return (0, 3)
    return (0, 3)


@dataclass
class Dialogue:
    """Один диалог TS-AG-09: контекст, сообщения и ожидание последнего хода."""

    number: int
    context: str
    messages: list[str]
    kind: str | None
    movies: tuple[int, int]
    movie_hint: int | None = None
    setup: list[str] = field(default_factory=list)


def _dialogues() -> list[Dialogue]:
    """Таблица `dialogues-30.md` в виде сценариев."""
    result: list[Dialogue] = []
    for cells in _rows("dialogues-30.md"):
        if len(cells) < 4:
            continue
        number, context, message, expected = cells[0], cells[1], cells[2], cells[3]
        hint: int | None = None
        if "нажатие" in message:
            # Нажатие на карточку: id берётся из последней подборки, а не из таблицы.
            messages = ["беру этот"]
        else:
            messages = [_cell_text(part) for part in message.split("→")]
        result.append(
            Dialogue(
                number=int(number),
                context=context,
                messages=messages,
                kind=_expected_kind(expected),
                movies=_expected_movies(expected),
                movie_hint=hint,
                setup=SETUP.get(int(number), []),
            )
        )
    return result


def _add_city(data: FakeDataModule, number: int) -> None:
    """Казань для строк про смену города: в заглушке по умолчанию только Москва."""
    if number in CITY_ROWS:
        data.cities.append(
            CityVariant(
                name="Казань", region=None, country="Россия", latitude=55.79, longitude=49.12
            )
        )


def _prepare(dialogue: Dialogue) -> FakeDataModule:
    """Данные под контекст диалога: согласие, город, этап."""
    if dialogue.context == "consent":
        return FakeDataModule(with_user=False)
    if dialogue.context == "onboarding":
        data = FakeDataModule(with_user=False)
        data.save_consent(DEFAULT_USER_ID, "web")
        data.save_session_state(DEFAULT_USER_ID, SessionState(stage="onboarding"))
        _add_city(data, dialogue.number)
        data.clear_calls()
        return data
    data = FakeDataModule()
    _add_city(data, dialogue.number)
    stage = "confirm_delete" if dialogue.context == "confirm_delete" else "dialog"
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage=stage))
    data.clear_calls()
    return data


@dataclass
class Pair:
    """Эталонная пара `125 §7`: сообщение и ожидаемый вид ответа."""

    number: int
    message: str
    kind: str | None
    movies: int | None


def _pairs() -> list[Pair]:
    """Таблица `125 §7` из документа с промптами."""
    path = Path(__file__).resolve().parents[2] / "docs" / "agents" / "125.prompts.md"
    result: list[Pair] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text.startswith("|"):
            continue
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if len(cells) != 3 or not cells[0].isdigit():
            continue
        expected = cells[2]
        # В ячейке бывает пояснение после кавычек: «сообщение» (после № 1).
        quoted = re.search(r"«([^»]+)»", cells[1])
        message = quoted.group(1) if quoted else _unquote(cells[1])
        kind = None
        for name in KINDS:
            if f"`kind={name}`" in expected:
                kind = name
                break
        if "movie_ids=[]" in expected:
            movies = 0
        elif re.search(r"3(?:\s+новых)?\s+`movie_ids`|\b3\s+`movie_ids`", expected):
            movies = 3
        else:
            movies = None
        result.append(Pair(number=int(cells[0]), message=message, kind=kind, movies=movies))
    return result
