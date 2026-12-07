"""История модели без системных промптов — contracts §2.5, ADR-047."""

from __future__ import annotations

import json

from pydantic_ai.messages import (
    ModelRequest,
    SystemPromptPart,
    UserPromptPart,
)

from cinematch.agents.orchestrator import (
    history_records,
)


def test_history_records_drop_system_prompt_text() -> None:
    """В истории сессии нет системных текстов — contracts §2.5, ADR-047.

    Промпт идёт `instructions` (agent.py), поэтому Pydantic AI пишет его в JSON
    запроса полем `instructions`. Без очистки он оседал бы в базе и приходил
    обратно на каждом ходе; `SystemPromptPart` вырезается так же.
    """
    request = ModelRequest(
        parts=[
            SystemPromptPart(content="Ты — CineMatch, тестовый промпт."),
            UserPromptPart(content="привет"),
        ],
        instructions="Ты — CineMatch, тестовый промпт.",
    )

    records = history_records([request])

    assert records, "запись с текстом пользователя должна сохраниться"
    assert all(record.get("instructions") is None for record in records)
    dumped = json.dumps(records, ensure_ascii=False)
    assert "CineMatch" not in dumped
    assert "привет" in dumped
