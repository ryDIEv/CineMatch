"""Общая часть раннеров испытаний: настройки, тарифы, замер хода.

Скрипты запускаются из корня репозитория как модули:

    uv run python -m scripts.eval.harness --scenario dialogues --repeat 1 --out …

Модель берётся из `LLM_MODEL` (окружение важнее `.env`), ключ — из `.env`.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from cinematch.agents.llm import LlmClient
from cinematch.agents.orchestrator import Orchestrator
from cinematch.overall.config import Settings, load_settings
from tests.fakes.fake_data import DEFAULT_USER_ID, FakeDataModule

# Действия диалога — `contracts §2.3`.
KINDS = ("confirmation", "recommendations", "question", "message")


@dataclass
class Meter:
    """Счётчик расхода текущего хода: токены и вызовы модели."""

    usage: Any = None
    client: LlmClient | None = None

    def factory(self, usage: Any) -> Any:
        self.usage = usage
        assert self.client is not None
        return self.client.for_turn(usage)


def copy_catalog(source: Path, target: Path) -> None:
    """Согласованный снимок SQLite, включая содержимое WAL."""
    if not source.is_file():
        raise ValueError("Укажите загруженный каталог в CINEMATCH_DB_PATH.")
    with (
        closing(sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)) as db,
        closing(sqlite3.connect(target)) as copy,
    ):
        db.backup(copy)


def make_meter(settings: Settings) -> Meter:
    """Счётчик с клиентом моделей по настройкам прогона."""
    return Meter(client=LlmClient(settings))


def pricing(model: str) -> dict[str, float]:
    """Тариф модели в рублях за токен — из `/models` на дату прогона."""
    settings = load_settings()
    with httpx.Client(timeout=15) as client:
        response = client.get(
            settings.llm_base_url.rstrip("/") + "/models",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        )
        response.raise_for_status()
        for item in response.json().get("data", []):
            if item.get("id") == model:
                return {key: float(value) for key, value in item["pricing"].items()}
    raise LookupError(model)


def cost(tokens_in: int, tokens_out: int, tariff: dict[str, float]) -> float:
    """Стоимость хода в рублях по тарифу прогона."""
    return tokens_in * tariff["prompt"] + tokens_out * tariff["completion"]


def new_orchestrator(
    data: FakeDataModule, prompts: Any, meter: Meter, settings: Settings
) -> Orchestrator:
    """Оркестратор с моделью прогона и тем же тайм-аутом хода."""
    return Orchestrator(
        data=data,
        prompts=prompts,
        models_factory=meter.factory,
        settings=settings,
        turn_timeout_s=settings.turn_timeout_s,
    )


async def one_turn(
    orchestrator: Orchestrator,
    message: str,
    movie_id: int | None,
    meter: Meter,
    on_progress: Any = None,
) -> tuple[Any, dict[str, Any]]:
    """Один ход с замером времени и расхода модели."""
    meter.usage = None
    started = time.monotonic()
    response = await orchestrator.handle_user_turn(
        DEFAULT_USER_ID, message, movie_id=movie_id, on_progress=on_progress
    )
    duration = time.monotonic() - started
    usage = meter.usage
    return response, {
        "duration_s": round(duration, 3),
        "tokens_in": int(usage.tokens_in) if usage else 0,
        "tokens_out": int(usage.tokens_out) if usage else 0,
        "model_calls": int(usage.model_calls) if usage else 0,
    }


def kind_expected(expected: str) -> str | None:
    """Ожидаемый `kind` из колонки результата таблицы."""
    for kind in KINDS:
        if f"`{kind}`" in expected:
            return kind
    return None


def movies_expected(expected: str) -> tuple[int, int]:
    """Допустимое число карточек из колонки результата таблицы."""
    if "0 карточек" in expected:
        return (0, 0)
    if "3 карточ" in expected or "3 нов" in expected:
        return (3, 3)
    if "1–2" in expected or "1-2" in expected:
        return (1, 2)
    return (0, 3)
