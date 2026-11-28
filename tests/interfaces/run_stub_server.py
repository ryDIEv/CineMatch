"""Стенд API-слоя на заглушках — ui/130.

Поднимает `create_app()` с подменёнными зависимостями (модуль данных и
оркестратор — из tests/interfaces/stubs.py) и без lifespan: конфигурация,
промпты и миграции стенду не нужны. Новых переменных окружения нет: хост и
порт передаются аргументами командной строки.

Запуск:

    uv run python tests/interfaces/run_stub_server.py --port 8000

`CINEMATCH_USER_ID` читается `CurrentUser`, как в рабочем приложении.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI

# Запуск файлом: корень репозитория — в `sys.path`, чтобы импортировать cinematch.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cinematch.interfaces.api.app import create_app  # noqa: E402
from cinematch.interfaces.api.dependencies import (  # noqa: E402
    get_agent_timeout_s,
    get_data,
    get_orchestrator,
)
from tests.interfaces.stubs import StubData, StubOrchestrator  # noqa: E402


def build_app() -> FastAPI:
    """Приложение с заглушками вместо модулей данных и агентов."""
    application = create_app()
    stub_data = StubData()
    stub_orchestrator = StubOrchestrator()
    application.dependency_overrides[get_data] = lambda: stub_data
    application.dependency_overrides[get_orchestrator] = lambda: stub_orchestrator
    application.dependency_overrides[get_agent_timeout_s] = lambda: 60
    return application


def main() -> None:
    """Разобрать `--host`/`--port` и запустить uvicorn."""
    parser = argparse.ArgumentParser(description="Стенд API-слоя CineMatch на заглушках")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(build_app(), host=args.host, port=args.port, lifespan="off")


if __name__ == "__main__":
    main()
