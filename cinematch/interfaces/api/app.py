"""FastAPI-приложение CineMatch: маршруты `/api/v1` (documents/ui/130).

Порядок старта backend — build.md §3: конфигурация, готовность базы, промпты,
маршруты, запись `backend ready`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from cinematch.agents.prompt_loader import PromptLibrary, load_prompts
from cinematch.data.db import init_database
from cinematch.overall.config import Settings, load_settings
from cinematch.overall.errors import ServiceError
from cinematch.overall.logging import write_event

from .dependencies import DataPort, get_data
from .errors import error_response
from .routes import api_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Проверить конфигурацию, подготовить базу и записать готовность.

    `init_database()` — стык модулей: шаги 3–5 порядка старта (build.md §3)
    выполняет модуль данных, вызывает их API-слой (data/120 §9, §4.18).
    `load_prompts()` — шаг 2: все файлы читаются при старте, ошибка останавливает
    backend (build.md §3; 125 §1).
    """
    settings: Settings = load_settings()
    app.state.settings = settings
    # Шаг 2 порядка старта: все промпты читаются до открытия базы (build.md §3).
    prompts: PromptLibrary = load_prompts()
    app.state.prompts = prompts
    init_database(settings.db_path)
    catalog_size = get_data().get_catalog_size()
    write_event("backend_ready", payload={"stage": "startup", "count": catalog_size})
    yield


def create_app() -> FastAPI:
    """Собрать приложение: маршруты и проверка конфигурации на старте."""
    application = FastAPI(
        title="CineMatch",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    @application.exception_handler(ServiceError)
    async def service_error_handler(_request: Request, error: ServiceError) -> JSONResponse:
        """Ошибка модулей без потока — `{"code", "message"}` contracts §6.

        `DATA_UNAVAILABLE` в таблице описан только как `AgentResponse.error`;
        для REST-ответов используется 503 (тот же код и текст, см. описание
        изменения).
        """
        return error_response(error.code, message=error.message)

    @application.get("/api/v1/health")
    def health(data: Annotated[DataPort, Depends(get_data)]) -> dict[str, Any]:
        """Проверка работы: `{"status": "ok", "catalog_size": N}` (ui/130)."""
        return {"status": "ok", "catalog_size": data.get_catalog_size()}

    application.include_router(api_router)
    return application


app = create_app()
