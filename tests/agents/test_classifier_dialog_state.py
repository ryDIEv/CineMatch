"""Признаки этапа в промпте классификатора — ADR-053."""

from __future__ import annotations

import pytest
from pydantic_ai.messages import (
    SystemPromptPart,
    UserPromptPart,
)

from cinematch.agents.classifier import (
    Classifier,
    DialogState,
    dialog_state_text,
)
from cinematch.agents.prompt_loader import PromptLibrary

# Короткие реакции после подборки или вопроса агента — 125 §3, ADR-053.
REACTIONS = (
    "не то",
    "мимо",
    "ещё",
    "другое",
    "нет",
    "да",
    "один",
    "что-нибудь полегче",
    "а постарше?",
)

# Ответы на вопрос об оценке при ожидающем выборе — 125 §3, ADR-053.
FEEDBACK_ANSWERS = ("7", "не смотрел", "понравилось", "не зашло")

from tests.agents.classifier_support import _parts, _responder  # noqa: E402


@pytest.mark.parametrize(
    ("shown", "pending", "asked", "expected"),
    [
        (
            False,
            False,
            False,
            "подборки ещё не было, ожидающего выбора нет, вопроса от агента нет",
        ),
        (
            True,
            False,
            False,
            "подборка уже показана, ожидающего выбора нет, вопроса от агента нет",
        ),
        (
            False,
            True,
            False,
            "подборки ещё не было, ожидает оценки фильм, вопроса от агента нет",
        ),
        (
            False,
            False,
            True,
            "подборки ещё не было, ожидающего выбора нет, агент задал уточняющий вопрос",
        ),
        (
            True,
            True,
            True,
            "подборка уже показана, ожидает оценки фильм, агент задал уточняющий вопрос",
        ),
    ],
)
def test_dialog_state_text_values(shown: bool, pending: bool, asked: bool, expected: str) -> None:
    """Значение `{dialog_state}` — закрытые формулировки 125 §3 (ADR-053)."""
    state = DialogState(shown=shown, pending=pending, asked=asked)

    assert dialog_state_text(state) == expected


@pytest.mark.parametrize(
    ("state", "message", "marker"),
    [
        (
            DialogState(asked=True),
            "нет",
            "агент задал уточняющий вопрос",
        ),
        (
            DialogState(pending=True),
            "7",
            "ожидает оценки фильм",
        ),
        (
            DialogState(shown=False, asked=False, pending=False),
            "ещё",
            "вопроса от агента нет",
        ),
    ],
)
async def test_dialog_state_markers_reach_the_prompt(
    state: DialogState, message: str, marker: str, prompts: PromptLibrary
) -> None:
    """Признак вопроса и ожидающего выбора подставляется в промпт (ADR-053).

    Ответ «нет» на уточняющий вопрос и «7» на вопрос об оценке раньше уходили
    в `off_topic` — теперь классификатор видит, что его спросили.
    """
    seen: list[list] = []
    classifier = Classifier(_responder("cinema", seen), prompts)

    await classifier.classify(message, stage="dialog", dialog=state)

    systems = _parts(seen[0], SystemPromptPart)
    users = _parts(seen[0], UserPromptPart)
    assert marker in systems[0]
    assert users == [message]


async def test_dialog_state_is_a_prompt_line(prompts: PromptLibrary) -> None:
    """Признак этапа — строка системного промпта, текст — отдельным сообщением."""
    seen: list[list] = []
    classifier = Classifier(_responder("cinema", seen), prompts)

    await classifier.classify(
        "покажи что-нибудь про кота на два часа",
        stage="dialog",
        dialog=DialogState(shown=True, pending=True),
    )

    systems = _parts(seen[0], SystemPromptPart)
    users = _parts(seen[0], UserPromptPart)
    assert (
        "Состояние диалога: подборка уже показана, ожидает оценки фильм, "
        "вопроса от агента нет." in systems[0]
    )
    assert users == ["покажи что-нибудь про кота на два часа"]
    # Текст пользователя не попал в промпт (125 §1, п. 4).
    assert "про кота" not in systems[0]


async def test_dialog_state_changes_between_calls(prompts: PromptLibrary) -> None:
    """Промпт меняется от хода к ходу: подборка показана — признак другой."""
    seen: list[list] = []
    classifier = Classifier(_responder("cinema", seen), prompts)

    await classifier.classify("ещё", stage="dialog", dialog=DialogState(shown=False))
    await classifier.classify("ещё", stage="dialog", dialog=DialogState(shown=True))

    first = _parts(seen[0], SystemPromptPart)[0]
    second = _parts(seen[1], SystemPromptPart)[0]
    assert "подборки ещё не было" in first
    assert "подборка уже показана" in second


def test_prompt_has_conditional_reaction_rule(prompts: PromptLibrary) -> None:
    """Правила о коротких ответах условны и содержат примеры (125 §3)."""
    text = prompts.get("classifier.md").text

    assert "Если подборка уже показана или агент задал уточняющий вопрос" in text
    assert "Если ожидает оценки фильм" in text
    assert "Если подборки не было, агент ничего не спрашивал и выбора нет" in text
    for reaction in REACTIONS:
        assert f"«{reaction}»" in text
    for answer in FEEDBACK_ANSWERS:
        assert f"«{answer}»" in text


def test_onboarding_stage_is_not_classified(prompts: PromptLibrary) -> None:
    classifier = Classifier(_responder("cinema", []), prompts)

    with pytest.raises(ValueError, match="onboarding"):
        classifier._agent("onboarding")
