"""Э1 по методике: базовая линия без каталога и агентом на тех же сообщениях.

Режимы:

* `--mode baseline` — та же модель и температура, что у агента, но без
  инструментов, каталога и проверки ответа; системный промпт дословно из
  методики, ответ `[{title, year}]` и короткий текст;
* `--mode agent` — те же сообщения через `handle_user_turn` на локальном
  каталоге (копия базы, настоящая не меняется).

Сообщения и ограничения — `docs/testing/dialogues-30-constraints.json`.
Проверка фильмов — TMDB (`search/movie`, затем `movie/{id}`), метрики —
`metrics.py`. Запуск:

    uv run python -m scripts.eval.baseline --mode baseline --runs 3 --out …/e1-baseline.json
    uv run python -m scripts.eval.baseline --mode agent --runs 3 --out …/e1-agent.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai_compatible import OpenAICompatibleProvider
from pydantic_ai.settings import ModelSettings

from cinematch.agents.llm import LlmClient
from cinematch.agents.orchestrator import Orchestrator
from cinematch.agents.prompt_loader import load_prompts
from cinematch.data import api as data_api
from cinematch.overall.config import load_settings
from cinematch.overall.contracts import SessionState

from .common import Meter
from .metrics import check_film, row_metrics, totals
from .tmdb import TmdbClient

ROOT = Path(__file__).resolve().parents[2]
CONSTRAINTS = ROOT / "docs" / "testing" / "dialogues-30-constraints.json"
USER_ID = "eval:baseline"
TEMPERATURE = 0.3

# Системный промпт базовой линии — дословно из методики, приложение А, п. 1.
SYSTEM = (
    "Ты помощник по выбору фильма на вечер. Предложи ровно три фильма "
    "с коротким объяснением, учитывая слова пользователя."
)


class Film(BaseModel):
    """Фильм, который предложила модель."""

    title: str
    year: int | None = None


class Answer(BaseModel):
    """Ответ модели: короткий текст и три фильма."""

    text: str = ""
    films: list[Film] = Field(default_factory=list)


def load_items(path: Path) -> list[dict[str, Any]]:
    """Строки набора, по которым идут оба режима: сообщение и ограничения."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["dialogues"]


def build_model(settings: Any, model: str) -> OpenAIChatModel:
    """Модель прогона: те же температура и тайм-аут, что у агента."""
    provider = OpenAICompatibleProvider(
        "routerai", base_url=settings.llm_base_url, api_key=settings.llm_api_key
    )
    return OpenAIChatModel(
        model,
        provider=provider,
        settings=ModelSettings(
            temperature=TEMPERATURE, timeout=settings.llm_timeout_s, max_retries=0
        ),
    )


def catalog_lookup() -> Any:
    """Проверка «есть ли фильм в локальном каталоге» по названию и году."""

    def lookup(title: str, year: int | None) -> bool:
        try:
            found = data_api.search_movie(title, year)
        except Exception:
            return False
        return bool(found)

    return lookup


def error_row(item: dict[str, Any], error: Exception) -> dict[str, Any]:
    """Строка сбоя: метрики нулевые, причина записана."""
    return {
        "number": item["number"],
        "message": item["message"],
        "error": f"{type(error).__name__}: {error}",
        "turns": 0,
        "selection": False,
        "proposed": 0,
        "missing": 0,
        "wrong_year": 0,
        "not_in_catalog": 0,
        "runtime_violation": False,
        "banned_violation": False,
        "max_runtime": item.get("max_runtime"),
        "banned_genres": item.get("banned_genres", []),
        "tokens_in": 0,
        "tokens_out": 0,
    }


async def run_baseline_rows(
    items: list[dict[str, Any]], agent: Agent, client: TmdbClient, catalog: Any
) -> list[dict[str, Any]]:
    """Один прогон базовой линии: три фильма на каждое сообщение."""
    rows: list[dict[str, Any]] = []
    for item in items:
        started = time.monotonic()
        try:
            with override_allow_model_requests(True):
                result = await agent.run(item["message"], instructions=[SYSTEM])
            films = result.output.films[:3]
            usage = result.usage
            facts = [check_film(film.title, film.year, client, catalog) for film in films]
            row = {
                "number": item["number"],
                "message": item["message"],
                "films": [asdict(fact) for fact in facts],
                **row_metrics(facts, item),
                "duration_s": round(time.monotonic() - started, 3),
                "tokens_in": usage.input_tokens or 0,
                "tokens_out": usage.output_tokens or 0,
                "model_calls": 1,
            }
        except Exception as error:
            row = error_row(item, error)
        rows.append(row)
        print(
            f"  строка {row['number']:>2}: предложено {row['proposed']}, "
            f"нет в TMDB {row['missing']}, год {row['wrong_year']}",
            flush=True,
        )
    return rows


def prepare_agent_data() -> None:
    """Копия базы для агента и пользователь прогона: настоящая база не меняется."""
    source = Path(load_settings().db_path)
    target = Path(tempfile.mkdtemp(prefix="cineval-")) / "eval.db"
    shutil.copy(source, target)
    os.environ["CINEMATCH_DB_PATH"] = str(target)
    data_api.save_consent(USER_ID, "web")
    data_api.save_user_settings(USER_ID, "Москва", 55.75, 37.62)


# Второй ход протокола Э1: если агент спросил, ему отвечают нейтрально.
SECOND_MESSAGE = "без разницы, подбери что-нибудь"


async def _agent_turn(orchestrator: Any, message: str) -> tuple[Any, int]:
    """Ход агента: если ответ — вопрос, второй ход с нейтральной репликой."""
    response = await orchestrator.handle_user_turn(USER_ID, message)
    if response.movies:
        return response, 1
    return await orchestrator.handle_user_turn(USER_ID, SECOND_MESSAGE), 2


async def run_agent_rows(
    items: list[dict[str, Any]], settings: Any, meter: Meter, client: TmdbClient, catalog: Any
) -> list[dict[str, Any]]:
    """Один прогон агента: те же сообщения через `handle_user_turn`."""
    prompts = load_prompts()
    orchestrator = Orchestrator(
        data=data_api,
        prompts=prompts,
        models_factory=meter.factory,
        settings=settings,
        turn_timeout_s=settings.turn_timeout_s,
    )
    rows: list[dict[str, Any]] = []
    for item in items:
        data_api.save_session_state(USER_ID, SessionState(stage="dialog"))
        meter.usage = None
        started = time.monotonic()
        try:
            with override_allow_model_requests(True):
                response, turns = await _agent_turn(orchestrator, item["message"])
            usage = meter.usage
            facts = [
                check_film(movie.title, movie.year, client, catalog) for movie in response.movies
            ]
            row = {
                "number": item["number"],
                "message": item["message"],
                "type": response.type,
                "turns": turns,
                "selection": bool(response.movies),
                "films": [asdict(fact) for fact in facts],
                **row_metrics(facts, item),
                "duration_s": round(time.monotonic() - started, 3),
                "tokens_in": int(usage.tokens_in) if usage else 0,
                "tokens_out": int(usage.tokens_out) if usage else 0,
                "model_calls": int(usage.model_calls) if usage else 0,
            }
        except Exception as error:
            row = error_row(item, error)
        rows.append(row)
        print(
            f"  строка {row['number']:>2}: {row.get('type', 'error')} "
            f"{row['proposed']} фильмов, токенов {row['tokens_in']}+{row['tokens_out']}",
            flush=True,
        )
    return rows


async def main(arguments: argparse.Namespace) -> int:
    """Прогнать N повторов выбранного режима и сохранить JSON."""
    settings = load_settings()
    model = arguments.model or settings.llm_model
    constraints = Path(arguments.constraints)
    items = load_items(constraints)
    client = TmdbClient(settings.tmdb_api_key)
    if arguments.mode == "agent":
        prepare_agent_data()
    catalog = catalog_lookup()
    meter = Meter(client=None)

    runs: list[dict[str, Any]] = []
    for index in range(1, arguments.runs + 1):
        print(f"повтор {index} · {arguments.mode} · {model}", flush=True)
        if arguments.mode == "agent":
            meter.client = LlmClient(settings)
            rows = await run_agent_rows(items, settings, meter, client, catalog)
        else:
            agent = Agent(
                output_type=Answer,
                retries={"output": 0},
                name="e1-baseline",
                model=build_model(settings, model),
            )
            rows = await run_baseline_rows(items, agent, client, catalog)
        runs.append({"repeat": index, "rows": rows, "totals": totals(rows)})
        print(f"  итог повтора: {runs[-1]['totals']}", flush=True)

    payload = {
        "scenario": "e1",
        "mode": arguments.mode,
        "constraints": constraints.name,
        "model": model,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "runs": runs,
    }
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    rows_total = sum(len(run["rows"]) for run in runs)
    print(f"файл {out}, повторов {len(runs)}, строк {rows_total}")
    return 0


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Э1: базовая линия и агент на одних сообщениях")
    parser.add_argument("--mode", choices=("baseline", "agent"), default="baseline")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--model", default=None, help="модель вместо LLM_MODEL")
    parser.add_argument(
        "--constraints", default=str(CONSTRAINTS), help="JSON с сообщениями и ограничениями"
    )
    parser.add_argument("--out", required=True)
    return asyncio.run(main(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main_cli())
