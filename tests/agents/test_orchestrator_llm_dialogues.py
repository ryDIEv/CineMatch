"""TS-AG-09: 30 диалогов и 10 эталонных пар — model-eval.md."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_ai.models import override_allow_model_requests

from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.overall.config import Settings
from cinematch.overall.contracts import AgentResponse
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


from tests.agents.llm_support import (  # noqa: E402
    _dialog_user,
    _dialogues,
    _orchestrator,
    _pairs,
    _prepare,
)


async def test_ts_ag_09_thirty_dialogues(
    live_settings: Settings,
    prompts: PromptLibrary,
) -> None:
    """30 диалогов: ≥ 24 корректных по `kind`, числу карточек и каталогу (TS-AG-09)."""
    dialogues = _dialogues()
    assert len(dialogues) == 30

    catalog = {card.movie_id for card in FakeDataModule().movies}
    correct = 0
    failures: list[str] = []

    for dialogue in dialogues:
        data = _prepare(dialogue)
        orchestrator = _orchestrator(data, prompts, live_settings)
        response: AgentResponse | None = None

        with override_allow_model_requests(True):
            # Подводка создаёт состояние, которого требует строка таблицы,
            # затем идёт сам ход; проверяется ответ на последнее сообщение.
            for message in [*dialogue.setup, *dialogue.messages]:
                hint = dialogue.movie_hint
                if dialogue.number == 9:
                    # Нажатие на карточку: второй фильм последней подборки.
                    shown = data.last_shown.get(DEFAULT_USER_ID, [])
                    hint = shown[1] if len(shown) > 1 else None
                response = await orchestrator.handle_user_turn(
                    DEFAULT_USER_ID, message, movie_id=hint
                )
        assert response is not None

        outside = [movie.movie_id for movie in response.movies if movie.movie_id not in catalog]
        assert outside == [], f"диалог {dialogue.number}: фильмы вне каталога {outside}"
        assert len(response.movies) <= 3

        kind_ok = dialogue.kind is None or response.type == dialogue.kind
        low, high = dialogue.movies
        count_ok = low <= len(response.movies) <= high
        if kind_ok and count_ok:
            correct += 1
        else:
            failures.append(
                f"№{dialogue.number}: {response.type} / {len(response.movies)} карточек"
                f" (ждали {dialogue.kind}, {low}–{high})"
            )

    assert correct >= DIALOGUES_CORRECT_MIN, failures


async def test_ts_ag_09_reference_pairs(
    live_settings: Settings,
    prompts: PromptLibrary,
) -> None:
    """10 эталонных пар: ≥ 8 из 10 по `kind` и по числу `movie_ids` (TS-AG-09)."""
    pairs = _pairs()
    assert len(pairs) == 10

    data = _dialog_user(FakeDataModule())
    orchestrator = _orchestrator(data, prompts, live_settings)
    kind_ok = 0
    count_ok = 0
    failures: list[str] = []

    with override_allow_model_requests(True):
        for pair in pairs:
            hint = None
            if pair.number == 5:
                # Пара 5 — нажатие на карточку: id из последней подборки.
                shown = data.last_shown.get(DEFAULT_USER_ID, [])
                hint = shown[0] if shown else None
            response = await orchestrator.handle_user_turn(
                DEFAULT_USER_ID, pair.message, movie_id=hint
            )
            same_kind = pair.kind is None or response.type == pair.kind
            same_count = pair.movies is None or len(response.movies) == pair.movies
            kind_ok += int(same_kind)
            count_ok += int(same_count)
            if not (same_kind and same_count):
                failures.append(
                    f"№{pair.number}: {response.type} / {len(response.movies)}"
                    f" (ждали {pair.kind}, {pair.movies})"
                )

    assert kind_ok >= PAIRS_CORRECT_MIN, failures
    assert count_ok >= PAIRS_CORRECT_MIN, failures
