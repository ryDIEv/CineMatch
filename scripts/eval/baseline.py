"""Э1 «каталог в промпте»: та же модель без инструментов, но с фикстурой каталога.

Это отдельный эксперимент, не методика из `experiments-before-submission.md`:
модели даётся весь каталог фикстуры, ответ — `AgentOutput`. Проверяются `kind`,
число карточек и фильмы вне каталога. Сравнение с агентом показывает вклад
инструментов, а не способность модели помнить фильмы.

Запуск:

    LLM_MODEL=deepseek/deepseek-v4.1-flash-1017 uv run python -m scripts.eval.baseline \\
        --out results/baseline-catalog.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai_compatible import OpenAICompatibleProvider
from pydantic_ai.settings import ModelSettings

from cinematch.overall.config import load_settings
from cinematch.overall.contracts import AgentOutput
from tests.agents.llm_support import _dialogues, _pairs
from tests.fakes.fake_data import FakeDataModule

from .common import KINDS, pricing

TEMPERATURE = 0.3


def catalog_text(data: FakeDataModule) -> str:
    """Каталог одной строкой JSON: id, название, год, жанры, длительность."""
    rows = [
        {
            "movie_id": card.movie_id,
            "title": card.title,
            "year": card.year,
            "runtime": card.runtime,
            "genres": card.genres,
            "rating": card.rating,
        }
        for card in data.movies
    ]
    return json.dumps(rows, ensure_ascii=False)


def system_prompt(data: FakeDataModule) -> str:
    """Инструкция базлайна: каталог в промпте, схема `AgentOutput`."""
    return (
        "Ты помогаешь человеку выбрать фильм на вечер в диалоге.\n"
        "Ниже весь доступный каталог. Рекомендовать можно только фильмы из него.\n"
        f"Каталог: {catalog_text(data)}\n\n"
        "Ответь строго по схеме AgentOutput:\n"
        "- kind: recommendations — если даёшь подборку (не более 3 фильмов), "
        "question — если нужен один уточняющий вопрос, "
        "confirmation — если подтверждаешь выбор или оценку, "
        "message — если это реплика без карточек;\n"
        "- text: до 1200 символов, обращение на «вы»;\n"
        "- movie_ids: только id из каталога, не более 3, порядок — как в подборке;\n"
        "- reasons: по одной причине на каждый фильм из movie_ids, до 240 символов.\n"
        "Не выдумывай фильмы, которых нет в каталоге. Не задавай больше одного вопроса."
    )


def build_agent(settings: Any, model: str) -> Agent[None, AgentOutput]:
    """Агент без инструментов: каталог в промпте, ответ по схеме."""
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
    return Agent(output_type=AgentOutput, retries={"output": 0}, name="baseline", model=llm)


def _expected_kind(text: str) -> str | None:
    for kind in KINDS:
        if f"`{kind}`" in text:
            return kind
    return None


def _expected_cards(text: str) -> tuple[int, int]:
    if "0 карточек" in text:
        return (0, 0)
    if "3 карточ" in text or "3 нов" in text:
        return (3, 3)
    if "1–2" in text or "1-2" in text:
        return (1, 2)
    return (0, 3)


def _items() -> list[dict[str, Any]]:
    """Сообщения 30 диалогов и 10 пар — по одному запросу на строку."""
    items = [
        {
            "set": "dialogues",
            "number": dialogue.number,
            "message": dialogue.messages[-1],
            "kind": dialogue.kind,
            "cards": dialogue.movies,
        }
        for dialogue in _dialogues()
    ]
    for pair in _pairs():
        cards = (pair.movies, pair.movies) if pair.movies is not None else (0, 3)
        items.append(
            {
                "set": "pairs",
                "number": pair.number,
                "message": pair.message,
                "kind": pair.kind,
                "cards": cards,
            }
        )
    return items


async def _run_item(agent: Agent[None, AgentOutput], item: dict[str, Any], system: str) -> dict:
    """Один запрос: ответ, время и расход."""
    started = time.monotonic()
    result = await agent.run(item["message"], instructions=[system])
    usage = result.usage
    return {
        "output": result.output,
        "duration_s": round(time.monotonic() - started, 3),
        "tokens_in": usage.input_tokens or 0,
        "tokens_out": usage.output_tokens or 0,
    }


def _verdict(output: Any, item: dict[str, Any], catalog: set[int]) -> tuple[bool, bool, list[int]]:
    low, high = item["cards"]
    kind_ok = item["kind"] is None or output.kind == item["kind"]
    count_ok = low <= len(output.movie_ids) <= high
    outside = [mid for mid in output.movie_ids if mid not in catalog]
    return kind_ok, count_ok, outside


def _record(item: dict[str, Any], answer: dict, catalog: set[int], tariff: dict) -> dict:
    """Строка результата: ответ модели против ожидания таблицы."""
    output = answer.pop("output")
    kind_ok, count_ok, outside = _verdict(output, item, catalog)
    row = {
        **item,
        "expected": {"kind": item["kind"], "cards": list(item["cards"])},
        "actual": {
            "type": str(output.kind),
            "cards": len(output.movie_ids),
            "movie_ids": output.movie_ids,
            "text": output.text,
        },
        "outside": outside,
        "kind_ok": kind_ok,
        "count_ok": count_ok,
        "ok": bool(kind_ok and count_ok and not outside),
        **answer,
    }
    row["cost_rub"] = round(
        row["tokens_in"] * tariff["prompt"] + row["tokens_out"] * tariff["completion"], 6
    )
    return row


async def run(arguments: argparse.Namespace) -> int:
    settings = load_settings()
    model = arguments.model or settings.llm_model
    tariff = pricing(model)
    data = FakeDataModule()
    catalog = {card.movie_id for card in data.movies}
    agent = build_agent(settings, model)
    system = system_prompt(data)

    rows: list[dict[str, Any]] = []
    for item in _items():
        try:
            with override_allow_model_requests(True):
                answer = await _run_item(agent, item, system)
            row = _record(item, answer, catalog, tariff)
        except Exception as error:
            row = {
                **item,
                "ok": False,
                "error": f"{type(error).__name__}: {error}",
                "cost_rub": 0.0,
            }
        rows.append(row)
        print(
            f"{row['set'][:5]} {row['number']:>2}: {row['ok']} {row.get('actual', {}).get('type')}",
            flush=True,
        )

    payload = {
        "scenario": "baseline-catalog",
        "model": model,
        "tariff_rub_per_token": tariff,
        "rows": rows,
    }
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for row in rows if row["ok"])
    print(f"итог: {ok}/{len(rows)}, файл {out}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Базлайн «каталог в промпте»")
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", required=True)
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
