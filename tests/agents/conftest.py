"""Тесты модуля агентов: загрузчик промптов, модель и классификатор.

Реальные запросы запрещены на весь набор: модели подменяются `TestModel` и
`FunctionModel`, ключи не читаются (AGENTS.md, documents/testing/ts-ag.md).
"""

from __future__ import annotations

import pytest
from pydantic_ai import models

from cinematch.agents.prompt_loader import PromptLibrary, load_prompts
from cinematch.overall.config import ConfigError, Settings, load_settings

# Запрет реальных запросов к модели на весь набор тестов: до импорта кода,
# который создаёт модели, и до выполнения любого теста.
models.ALLOW_MODEL_REQUESTS = False


@pytest.fixture(scope="module")
def prompts() -> PromptLibrary:
    """Библиотека промптов из репозитория: общая для тестов модуля агентов."""
    return load_prompts()


@pytest.fixture(scope="module")
def live_settings() -> Settings:
    """Настройки с ключом RouterAI; без ключа llm-набор пропускается."""
    try:
        return load_settings()
    except ConfigError as error:
        pytest.skip(f"нужен ключ RouterAI в .env: {error}")
