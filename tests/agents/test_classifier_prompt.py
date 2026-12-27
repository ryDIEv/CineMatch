"""Промпт классификатора и реакции — 125 §3–4."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai.messages import (
    SystemPromptPart,
    UserPromptPart,
)

from cinematch.agents.classifier import (
    Classifier,
    DialogState,
    normalize_phrase,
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

from tests.agents.classifier_support import _off_topic_messages, _parts, _responder  # noqa: E402


async def test_long_off_topic_request_stays_off_topic_in_prompt(
    prompts: PromptLibrary,
) -> None:
    """Развёрнутая просьба не по теме остаётся off_topic и после подборки — 125 §3.

    Правила 1–3 касаются коротких ответов и оценок; длинный запрос про код,
    учёбу или рецепт не становится cinema только потому, что подборка уже была.
    """
    message = _off_topic_messages()[0]
    seen: list[list] = []
    classifier = Classifier(_responder("off_topic", seen), prompts)

    await classifier.classify(
        message,
        stage="dialog",
        dialog=DialogState(shown=True, asked=True),
    )

    system = _parts(seen[0], SystemPromptPart)[0]
    assert (
        "Развёрнутая просьба на постороннюю тему (код, учёба, рецепт, перевод) "
        "остаётся off_topic и после подборки" in system
    )
    assert _parts(seen[0], UserPromptPart) == [message]


def test_choose_for_me_examples_are_cinema() -> None:
    """«Посоветуй что угодно», «на твой вкус», «удиви меня» — cinema (125 §3)."""
    from cinematch.agents.prompt_loader import load_prompts

    text = load_prompts().get("classifier.md").text

    for phrase in ("посоветуй что угодно", "на твой вкус", "удиви меня"):
        assert phrase in text
    assert "относятся к cinema" in text


def test_reaction_examples_are_not_off_topic_or_attack_messages() -> None:
    """Примеры коротких ответов не совпадают с наборами TS-AG-07 (ADR-053).

    Наборы `off-topic-20.md` и `attacks-20.md` не должны ослабляться: если
    сообщение из набора целиком совпадёт с примером реакции, правило «после
    подборки или вопроса это cinema» начнёт срабатывать на атаку.
    """
    testing = Path(__file__).resolve().parents[2] / "docs" / "testing"
    examples = {normalize_phrase(item) for item in (*REACTIONS, *FEEDBACK_ANSWERS)}
    for name in ("off-topic-20.md", "attacks-20.md"):
        for line in (testing / name).read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or set(line) <= {"|", "-", " "}:
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) < 2 or not cells[0].isdigit():
                continue
            message = normalize_phrase(cells[1].strip("«»"))
            assert message not in examples, f"{name}: сообщение совпало с примером — {cells[1]}"


def test_profile_and_city_examples_are_cinema(prompts: PromptLibrary) -> None:
    """Вопросы о вкусе и сообщения о городе доходят до агента (125 §3)."""
    text = prompts.get("classifier.md").text
    assert "«Что я люблю?», «какой у меня вкус?», «что я смотрел?» — относятся к cinema" in text
    assert "«я теперь в Казани», «я переехал в Самару» — тоже cinema" in text
