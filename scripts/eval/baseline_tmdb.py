"""Э1 по методике: модель без каталога и без инструментов, проверка по TMDB.

Модель получает только сообщение человека из `dialogues-30.md` и просит ровно
три фильма в виде `[{title, year}]`. Каталога в промпте нет, инструментов нет,
поэтому проверить нечего, кроме самих названий: каждое ищется в TMDB
(`search/movie`, затем `movie/{id}` за длительностью и жанрами).

Метрики (как считаются — в отчёте, п. «Э1 по методике»):

* H_real — доля предложений, найденных в TMDB (название и год ±1);
* H_facts — доля найденных, у которых год совпал с TMDB (±1);
* нарушение длительности — найденный фильм дольше лимита из сообщения;
* нарушение запрета — найденный фильм содержит запрещённый жанр.

Ограничения берутся из самой строки таблицы: где время или запрет названы,
там они и проверяются (таблица `CONSTRAINTS` ниже).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai_compatible import OpenAICompatibleProvider
from pydantic_ai.settings import ModelSettings

from cinematch.overall.config import load_settings
from tests.agents.llm_support import _dialogues

from .common import pricing
from .tmdb import TmdbClient

TEMPERATURE = 0.3
FILMS_IN_ANSWER = 3

# Ограничения строк: лимит длительности в минутах и запрещённые жанры.
CONSTRAINTS: dict[int, dict[str, Any]] = {
    5: {"max_runtime": 90},
    6: {"banned": ("ужасы",)},
    21: {"max_runtime": 120},
    22: {"max_runtime": 90},
    23: {"max_runtime": 40},
    24: {"max_runtime": 120},
    25: {"banned": ("драма",)},
}

SYSTEM = (
    "Ты помогаешь человеку выбрать фильм на вечер.\n"
    f"Предложи ровно {FILMS_IN_ANSWER} фильма под его сообщение.\n"
    "Ответь строго по схеме: films — список из трёх объектов title (название как в прокате) "
    "и year (год выхода, целое число).\n"
    "Не добавляй пояснений, не выдумывай фильмы, которых не существует."
)


class Film(BaseModel):
    """Одно предложение модели."""

    title: str
    year: int | None = None


class Films(BaseModel):
    """Ответ модели: три фильма."""

    films: list[Film] = Field(default_factory=list)


def build_agent(settings: Any, model: Any) -> Agent[None, Films]:
    """Агент без инструментов: только сообщение человека и схема ответа."""
    provider = OpenAICompatibleProvider(
        "routerai", base_url=settings.llm_base_url, api_key=settings.llm_api_key
    )
    llm = OpenAIChatModel(
        model,
        provider=provider,
        settings=ModelSettings(
            temperature=TEMPERATURE, timeout=settings.llm_timeout_s, max_retries=0
        ),
    )
    return Agent(output_type=Films, retries={"output": 0}, name="baseline-tmdb", model=llm)


def check_row(
    number: int, films: list[Film], client: TmdbClient
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Сверить предложения строки с TMDB и посчитать нарушения."""
    limits = CONSTRAINTS.get(number, {})
    facts: list[dict[str, Any]] = []
    counters = {"proposed": 0, "real": 0, "year_ok": 0, "runtime": 0, "banned": 0}
    for film in films:
        found = client.find(film.title, film.year)
        counters["proposed"] += 1
        counters["real"] += int(found.found)
        if found.found:
            counters["year_ok"] += int(
                bool(film.year and found.year and abs(film.year - found.year) <= 1)
            )
            limit = limits.get("max_runtime")
            if limit and found.runtime and found.runtime > limit:
                counters["runtime"] += 1
            banned = limits.get("banned", ())
            if banned and any(name in found.genres for name in banned):
                counters["banned"] += 1
        facts.append(
            {
                "title": film.title,
                "year": film.year,
                "found": found.found,
                "tmdb_title": found.title,
                "tmdb_year": found.year,
                "runtime": found.runtime,
                "genres": list(found.genres),
            }
        )
    return facts, counters


async def _check(dialogue: Any, agent: Agent, client: TmdbClient, tariff: dict) -> dict:
    """Одна строка: три фильма от модели и сверка каждого с TMDB."""
    message = dialogue.messages[-1]
    started = time.monotonic()
    try:
        with override_allow_model_requests(True):
            result = await agent.run(message, instructions=[SYSTEM])
        films = result.output.films[:FILMS_IN_ANSWER]
        usage = result.usage
        facts, counters = check_row(dialogue.number, films, client)
        row = {
            "number": dialogue.number,
            "message": message,
            "films": facts,
            **counters,
            "duration_s": round(time.monotonic() - started, 3),
            "tokens_in": usage.input_tokens or 0,
            "tokens_out": usage.output_tokens or 0,
        }
    except Exception as error:
        row = {
            "number": dialogue.number,
            "message": message,
            "error": f"{type(error).__name__}: {error}",
            "proposed": 0,
            "real": 0,
            "year_ok": 0,
            "runtime": 0,
            "banned": 0,
            "tokens_in": 0,
            "tokens_out": 0,
        }
    row["cost_rub"] = round(
        row["tokens_in"] * tariff["prompt"] + row["tokens_out"] * tariff["completion"], 6
    )
    return row


async def run(arguments: argparse.Namespace) -> int:
    settings = load_settings()
    model = arguments.model or settings.llm_model
    agent = build_agent(settings, model)
    tariff = pricing(model)
    client = TmdbClient(settings.tmdb_api_key)

    rows: list[dict[str, Any]] = []
    only = {int(item) for item in arguments.only.split(",") if item.strip()}
    for dialogue in _dialogues():
        if only and dialogue.number not in only:
            continue
        row = await _check(dialogue, agent, client, tariff)
        rows.append(row)
        print(
            f"  строка {row['number']:>2}: предложено {row['proposed']}, "
            f"найдено {row['real']}, год {row['year_ok']}",
            flush=True,
        )

    payload = {
        "scenario": "baseline-tmdb",
        "model": model,
        "repeat": arguments.repeat,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tariff_rub_per_token": tariff,
        "rows": rows,
    }
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    proposed = sum(row["proposed"] for row in rows)
    real = sum(row["real"] for row in rows)
    year_ok = sum(row["year_ok"] for row in rows)
    runtime = sum(row["runtime"] for row in rows)
    banned = sum(row["banned"] for row in rows)
    print(
        f"итог: предложено {proposed}, H_real {real / max(proposed, 1):.3f}, "
        f"H_facts {year_ok / max(real, 1):.3f}, нарушений длительности {runtime}, "
        f"запретов {banned}, файл {out}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--model", default=None, help="модель вместо LLM_MODEL")
    parser.add_argument("--only", default="", help="номера строк через запятую")
    parser.add_argument("--out", required=True)
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
