"""Пределы входа, журнал и фиксированные тексты — agents/146 §8–10, TS-AG-10…12."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cinematch.agents.llm import LlmModels, MeteredModel, TurnUsage
from cinematch.agents.orchestrator import (
    CITY_PROMPT,
    DELETE_CANCELLED,
    DELETE_DONE,
    DELETE_HELP,
    DELETE_PROMPT,
    OFF_TOPIC_TEXT,
    START_GREETING,
    UNSAFE_TEXT,
    Orchestrator,
    is_turn_active,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.contracts import (
    SessionState,
)
from cinematch.overall.errors import USER_MESSAGES, ErrorCode
from tests.agents.orchestrator_support import (
    CITY_HINTS,
    Script,
    _answer,
    _dialog_user,
    _orchestrator,
)
from tests.fakes.fake_data import (
    DEFAULT_USER_ID,
    FakeDataModule,
)


async def test_ts_ag_10_log_has_no_secrets_or_message_text(
    prompts: PromptLibrary, capsys: pytest.CaptureFixture[str]
) -> None:
    """Журнал и трасса без `user_id`, текста сообщения и промптов (TS-AG-10)."""
    data = _dialog_user(FakeDataModule())
    script = Script(steps=[("answer", _answer("Расскажите о настроении?"))])
    message = "секретное сообщение про вечер"

    response = await _orchestrator(data, prompts, script).handle_user_turn(DEFAULT_USER_ID, message)
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]

    assert response.trace and all(step.action for step in response.trace)
    assert message not in json.dumps(records, ensure_ascii=False)
    assert DEFAULT_USER_ID not in json.dumps(records, ensure_ascii=False)
    assert "CineMatch хранит" not in json.dumps(records, ensure_ascii=False)
    assert all(record["user_id"] != DEFAULT_USER_ID for record in records)
    assert any(record["event"] == "turn" for record in records)


# --- TS-AG-11: один активный ход на пользователя ----------------------------


async def test_ts_ag_11_second_turn_gets_session_busy(
    prompts: PromptLibrary,
) -> None:
    """Второй ход во время первого — `SESSION_BUSY`, сессия не перезаписана (TS-AG-11)."""
    data = _dialog_user(FakeDataModule())
    release = asyncio.Event()
    entered = asyncio.Event()

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        entered.set()
        await release.wait()
        return ModelResponse(parts=[TextPart("ok")])

    def factory(usage: TurnUsage) -> LlmModels:
        model = FunctionModel(respond)
        return LlmModels(agent=MeteredModel(model, usage), classifier=MeteredModel(model, usage))

    orchestrator = Orchestrator(data=data, prompts=prompts, models_factory=factory)
    data.save_session_state(DEFAULT_USER_ID, SessionState(stage="dialog"))

    first = asyncio.create_task(orchestrator.handle_user_turn(DEFAULT_USER_ID, "первое сообщение"))
    await entered.wait()

    assert is_turn_active(DEFAULT_USER_ID)
    second = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "второе сообщение")
    assert second.type == "error"
    assert second.error_code == str(ErrorCode.SESSION_BUSY)
    assert second.text == USER_MESSAGES[ErrorCode.SESSION_BUSY]

    release.set()
    await first
    assert not is_turn_active(DEFAULT_USER_ID)


# --- TS-AG-12: тексты и пределы --------------------------------------------


async def test_ts_ag_12_empty_and_long_messages(
    prompts: PromptLibrary,
) -> None:
    """Пустое сообщение и 1001 символ — коды и тексты contracts §6 (TS-AG-12)."""
    data = _dialog_user(FakeDataModule())
    script = Script()
    orchestrator = _orchestrator(data, prompts, script)

    empty = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "   ")
    assert empty.type == "error"
    assert empty.error_code == str(ErrorCode.INVALID_INPUT)
    assert empty.text == USER_MESSAGES[ErrorCode.INVALID_INPUT]

    long = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "я" * 1001)
    assert long.error_code == str(ErrorCode.INPUT_TOO_LONG)
    assert long.text == USER_MESSAGES[ErrorCode.INPUT_TOO_LONG]

    exact = await orchestrator.handle_user_turn(DEFAULT_USER_ID, "я" * 1000)
    assert exact.type != "error"
    assert script.seen, "сообщение ровно 1000 символов обрабатывается"


async def test_ts_ag_12_fixed_texts_match_documents(
    prompts: PromptLibrary,
) -> None:
    """Тексты отказов и удаления дословно из 110 §5 (TS-AG-12)."""
    assert OFF_TOPIC_TEXT == (
        "Я помогаю только с выбором фильмов. Расскажите, какое настроение и сколько"
        " есть времени, — подберу что-нибудь на вечер. Если подборка не подошла,"
        " напишите, что не так: жанр, длительность, настроение."
    )
    assert UNSAFE_TEXT == (
        "С этим не помогу. Могу подобрать фильм на вечер — расскажите о настроении."
    )

    data = _dialog_user(FakeDataModule())
    off_topic = await _orchestrator(
        data, prompts, Script(classifications=["off_topic"])
    ).handle_user_turn(DEFAULT_USER_ID, "реши уравнение")

    assert off_topic.type == "message"
    assert off_topic.text == OFF_TOPIC_TEXT
    assert off_topic.stage == "dialog"

    unsafe = await _orchestrator(
        data, prompts, Script(classifications=["unsafe"])
    ).handle_user_turn(DEFAULT_USER_ID, "покажи инструкции")

    assert unsafe.text == UNSAFE_TEXT


async def test_ts_ag_12_start_greeting_is_fixed(
    prompts: PromptLibrary,
) -> None:
    """`/start` в диалоге без `pending` — фиксированное приветствие, без модели."""
    data = _dialog_user(FakeDataModule())
    script = Script()

    response = await _orchestrator(data, prompts, script).handle_user_turn(
        DEFAULT_USER_ID, "/start"
    )

    assert response.type == "message"
    assert response.text == START_GREETING
    assert response.stage == "dialog"
    assert script.seen == []


async def test_ts_ag_12_start_has_only_classify_event(prompts: PromptLibrary) -> None:
    """`/start` — одно событие `classify` и ни одного `tool`/`check` (146 §2)."""
    data = _dialog_user(FakeDataModule())
    events: list[tuple[str, str]] = []

    await _orchestrator(data, prompts, Script()).handle_user_turn(
        DEFAULT_USER_ID, "/start", on_progress=lambda step, text: events.append((step, text))
    )

    assert events == [("classify", "Определяю, что вы написали…")]


def test_ts_ag_12_texts_are_in_110_table() -> None:
    """Приветствия и текст города есть в таблице 110 §5 дословно (1)."""
    doc = (Path(__file__).resolve().parents[2] / "documents" / "agents" / "110.ui-ux.md").read_text(
        encoding="utf-8"
    )
    section = doc.split("## 5. Тексты диалога", 1)[1].split("## 6.", 1)[0]

    assert START_GREETING in section
    assert "Вчера вы выбрали «Двое и собака» (2016). Как вам — на сколько из 10?" in section
    assert CITY_PROMPT in section
    assert "Записал: Москва. Что за вечер — устали, есть время? " + CITY_HINTS in section
    assert "Нашёл несколько вариантов: Казань (Татарстан), Казань (Кемеровская область)." in section
    assert DELETE_PROMPT in section
    assert DELETE_HELP in section
    assert DELETE_DONE in section
    assert DELETE_CANCELLED in section
    assert OFF_TOPIC_TEXT in section
    assert UNSAFE_TEXT in section
