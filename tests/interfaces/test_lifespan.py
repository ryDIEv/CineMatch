"""Порядок старта backend — build.md §3.

Шаги 1–2 и 3–5 проверяются по вызовам: конфигурация → промпты → база.
Ошибка внутри шага останавливает старт: скрывается только отсутствие модуля
(`ImportError`), а не его собственные ошибки.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cinematch.interfaces.api import app as app_module


class Recorder:
    """Журнал шагов старта: `config`, `prompts`, `db`."""

    def __init__(self) -> None:
        self.steps: list[str] = []

    def load_settings(self) -> SimpleNamespace:
        self.steps.append("config")
        return SimpleNamespace(
            agent_timeout_s=60,
            db_path="storage/test.db",
            user_id="web:local",
        )

    def load_prompts(self) -> dict[str, str]:
        self.steps.append("prompts")
        return {"system_agent.md": "prompt"}

    def init_database(self, db_path: str) -> None:
        self.steps.append("db")


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """Подменить три шага старта и запись `backend_ready`."""
    record = Recorder()
    monkeypatch.setattr(app_module, "load_settings", record.load_settings)
    monkeypatch.setattr(app_module, "load_prompts", record.load_prompts)
    monkeypatch.setattr(app_module, "init_database", record.init_database)
    monkeypatch.setattr(app_module, "write_event", lambda *args, **kwargs: {})
    # Размер каталога для `backend ready` берётся у модуля данных; базы в тесте нет.
    monkeypatch.setattr(
        app_module, "get_data", lambda: SimpleNamespace(get_catalog_size=lambda: 0)
    )
    return record


def test_startup_order_is_config_prompts_db(recorder: Recorder) -> None:
    application: FastAPI = app_module.create_app()

    with TestClient(application):
        pass

    assert recorder.steps == ["config", "prompts", "db"]
    assert application.state.settings.user_id == "web:local"
    assert "system_agent.md" in application.state.prompts


def test_startup_failure_in_prompts_stops_app(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Отсутствие промпта — ошибка старта (build.md §3, п. 2), а не тихий пропуск."""

    def broken_prompts() -> dict[str, str]:
        raise FileNotFoundError("system_agent.md")

    monkeypatch.setattr(app_module, "load_prompts", broken_prompts)
    application: FastAPI = app_module.create_app()

    with pytest.raises(FileNotFoundError), TestClient(application):
        pass

    assert recorder.steps == ["config"]
