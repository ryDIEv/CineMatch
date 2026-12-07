"""Общие приспособления проверок заглушки модуля данных."""

from __future__ import annotations

import pytest

from tests.fakes.fake_data import FakeDataModule


@pytest.fixture
def fake() -> FakeDataModule:
    """Заглушка с пользователем и каталогом фикстуры, без оценок."""
    return FakeDataModule()
