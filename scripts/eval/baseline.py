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
import tempfile
import time
from dataclasses import asdict, replace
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
from cinematch.data import db
from cinematch.overall.config import load_settings
from cinematch.overall.contracts import SessionState

from .common import Meter, copy_catalog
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
        return bool(data_api.search_movie(title, year))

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


def prepare_agent_data(source: Path, target: Path) -> None:
    """Копия базы для агента и пользователь прогона: настоящая база не меняется."""
    copy_catalog(source, target)
    os.environ["CINEMATCH_DB_PATH"] = str(target)
    db.configure(target)
    data_api.save_consent(USER_ID, "web")
    data_api.save_user_settings(USER_ID, "Москва", 55.75, 37.62)


# Второй ход протокола Э1: если агент спросил, ему отвечают нейтрально.
SECOND_MESSAGE = "жанр любой, смотрю один"


def _context_snapshot() -> dict[str, Any]:
    """Контекст вечера после хода: что осталось от ограничений человека."""
    state = data_api.get_session_state(USER_ID)
    context = state.context if state else None
    if context is None:
        return {"available_minutes": None, "genre_avoid": None, "genre_wishes": None}
    return {
        "available_minutes": context.available_minutes,
        "genre_avoid": context.genre_avoid,
        "genre_wishes": context.genre_wishes,
    }


def _trace(response: Any) -> list[dict[str, str]]:
    """Трасса хода: шаг, действие и краткое описание."""
    return [
        {"step": str(step.step), "action": step.action, "summary": step.summary}
        for step in response.trace
    ]


async def _agent_turn(orchestrator: Any, message: str, second: str) -> dict[str, Any]:
    """Ходы строки: первый, при вопросе — второй; контекст и трасса после каждого."""
    log: list[dict[str, Any]] = []
    response = await orchestrator.handle_user_turn(USER_ID, message)
    log.append(
        {
            "text": message,
            "type": response.type,
            "context": _context_snapshot(),
            "trace": _trace(response),
        }
    )
    if not response.movies:
        response = await orchestrator.handle_user_turn(USER_ID, second)
        log.append(
            {
                "text": second,
                "type": response.type,
                "context": _context_snapshot(),
                "trace": _trace(response),
            }
        )
    return {"response": response, "log": log, "turns": len(log)}


def _agent_row(
    item: dict[str, Any],
    result: dict[str, Any],
    usage: Any,
    duration: float,
    client: TmdbClient,
    catalog: Any,
) -> dict[str, Any]:
    """Строка прогона агента: ходы, трасса, контекст, фильмы и метрики."""
    response = result["response"]
    facts = [check_film(movie.title, movie.year, client, catalog) for movie in response.movies]
    return {
        "number": item["number"],
        "message": item["message"],
        "type": response.type,
        "turns": result["turns"],
        "selection": bool(response.movies),
        "turn_log": result["log"],
        "films": [asdict(fact) for fact in facts],
        **row_metrics(facts, item),
        "duration_s": round(duration, 3),
        "tokens_in": int(usage.tokens_in) if usage else 0,
        "tokens_out": int(usage.tokens_out) if usage else 0,
        "model_calls": int(usage.model_calls) if usage else 0,
    }


async def run_agent_rows(
    items: list[dict[str, Any]],
    settings: Any,
    meter: Meter,
    client: TmdbClient,
    catalog: Any,
    second_message: str = SECOND_MESSAGE,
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
                result = await _agent_turn(orchestrator, item["message"], second_message)
            row = _agent_row(item, result, meter.usage, time.monotonic() - started, client, catalog)
        except Exception as error:
            row = error_row(item, error)
        rows.append(row)
        print(
            f"  строка {row['number']:>2}: {row.get('type', 'error')} "
            f"{row['proposed']} фильмов, токенов {row['tokens_in']}+{row['tokens_out']}",
            flush=True,
        )
    return rows


async def run_experiment(arguments: argparse.Namespace, settings: Any) -> int:
    """Прогнать N повторов выбранного режима и сохранить JSON."""
    model = settings.llm_model
    constraints = Path(arguments.constraints)
    only = {int(item) for item in arguments.only.split(",") if item.strip()}
    items = [item for item in load_items(constraints) if not only or item["number"] in only]
    client = TmdbClient(settings.tmdb_api_key)
    if data_api.get_catalog_size() == 0:
        raise ValueError("Каталог для прогона пуст.")
    catalog = catalog_lookup()
    meter = Meter(client=None)

    runs: list[dict[str, Any]] = []
    for index in range(1, arguments.runs + 1):
        print(f"повтор {index} · {arguments.mode} · {model}", flush=True)
        if arguments.mode == "agent":
            meter.client = LlmClient(settings)
            rows = await run_agent_rows(
                items, settings, meter, client, catalog, second_message=arguments.second_message
            )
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


async def main(arguments: argparse.Namespace) -> int:
    """Подготовить каталог и изолировать агентный режим во временной базе."""
    settings = load_settings()
    model = arguments.model or settings.llm_model
    if arguments.model:
        settings = replace(settings, llm_model=model, llm_classifier_model=model)
    source = Path(settings.db_path)
    if not source.is_file():
        raise ValueError("Для прогона нужен загруженный каталог (CINEMATCH_DB_PATH).")
    if arguments.mode == "baseline":
        return await run_experiment(arguments, settings)

    previous_path = os.environ.get("CINEMATCH_DB_PATH")
    with tempfile.TemporaryDirectory(prefix="cineval-") as temporary:
        try:
            target = Path(temporary) / "eval.db"
            prepare_agent_data(source, target)
            return await run_experiment(arguments, replace(settings, db_path=str(target)))
        finally:
            if previous_path is None:
                os.environ.pop("CINEMATCH_DB_PATH", None)
            else:
                os.environ["CINEMATCH_DB_PATH"] = previous_path
            db.configure(source)


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Э1: базовая линия и агент на одних сообщениях")
    parser.add_argument("--mode", choices=("baseline", "agent"), default="baseline")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--model", default=None, help="модель вместо LLM_MODEL")
    parser.add_argument("--only", default="", help="номера строк через запятую")
    parser.add_argument("--second-message", default=SECOND_MESSAGE, help="второй ход агента")
    parser.add_argument(
        "--constraints", default=str(CONSTRAINTS), help="JSON с сообщениями и ограничениями"
    )
    parser.add_argument("--out", required=True)
    return asyncio.run(main(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main_cli())
