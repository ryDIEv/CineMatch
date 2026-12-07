"""Общий оркестратор процесса с настоящей моделью — contracts §3."""

from __future__ import annotations

from pathlib import Path

import pytest

from cinematch.agents.orchestrator import (
    default_orchestrator,
)
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.config import Settings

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


async def test_default_orchestrator_is_shared(
    live_settings: Settings,
    prompts: PromptLibrary,
) -> None:
    """Функция `handle_user_turn` идёт через оркестратор процесса (130 §1)."""
    assert default_orchestrator() is default_orchestrator()
