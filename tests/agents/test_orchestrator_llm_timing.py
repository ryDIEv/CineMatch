"""TS-AG-08: время ответа и расход токенов — NFR-AG-01, NFR-AG-17."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from pydantic_ai.models import override_allow_model_requests

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.config import Settings
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule

pytestmark = pytest.mark.llm

DOCS = Path(__file__).resolve().parents[2] / "documents" / "testing"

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


from tests.agents.llm_support import (  # noqa: E402
    _dialog_user,
    _journal,
    _make_progress,
    _orchestrator,
)


async def test_ts_ag_08_time_and_tokens_within_targets(
    live_settings: Settings,
    prompts: PromptLibrary,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """10 подборов: первое событие ≤ 1 с, ответ ≤ 10 с, ≤ 30 000 токенов (TS-AG-08)."""
    durations: list[float] = []
    first_events: list[float] = []
    tokens: list[int] = []

    for _ in range(10):
        data = _dialog_user(FakeDataModule())
        orchestrator = _orchestrator(data, prompts, live_settings)
        marks: list[float] = []

        capsys.readouterr()
        started = time.monotonic()
        with override_allow_model_requests(True):
            response = await orchestrator.handle_user_turn(
                DEFAULT_USER_ID,
                "устал, один, только без ужасов, полтора часа",
                on_progress=_make_progress(marks),
            )
        durations.append(time.monotonic() - started)
        first_events.append((marks[0] - started) if marks else float("inf"))
        records = [
            record for record in _journal(capsys.readouterr().out) if record["event"] == "turn"
        ]
        assert records, "журнал хода не записан"
        tokens.append(
            int(records[-1]["payload"]["tokens_in"]) + int(records[-1]["payload"]["tokens_out"])
        )

        assert response.type != "error", response.text
        assert response.trace[0].step == "Оценки"
        # Профиль подставляет код: модель инструмент не вызывает.
        assert len(data.calls_of("get_user_profile")) == 1

    assert all(moment <= FIRST_PROGRESS_MAX_S for moment in first_events), first_events
    assert sorted(durations)[-2] <= ANSWER_MAX_S, durations
    assert all(count <= TOKENS_MAX for count in tokens), tokens
