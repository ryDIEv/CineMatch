"""Сценарии Э2: 30 диалогов TS-AG-09 и 10 эталонных пар `125 §7`."""

from __future__ import annotations

import traceback
from types import SimpleNamespace
from typing import Any

from pydantic_ai.models import override_allow_model_requests

from cinematch.overall.config import Settings
from tests.agents.llm_support import SETUP, _dialogues, _pairs, _prepare
from tests.fakes.fake_data import DEFAULT_USER_ID

from .common import cost, make_meter, new_orchestrator, one_turn


async def _setup_turns(orchestrator: Any, dialogue: Any, number: int, meter: Any) -> list:
    """Ходы подводки: `SETUP` и сообщения до целевого (строка с «→»)."""
    facts: list[dict[str, Any]] = []
    for message in SETUP.get(number, []):
        response, turn = await one_turn(orchestrator, message, None, meter)
        facts.append({"message": message, "type": response.type, **turn})
        if response.type == "error":
            break
    for message in dialogue.messages[:-1]:
        response, turn = await one_turn(orchestrator, message, None, meter)
        facts.append({"message": message, "type": response.type, **turn})
    return facts


async def run_dialogue(
    number: int, dialogue: Any, prompts: Any, meter: Any, settings: Settings
) -> dict[str, Any]:
    """Диалог: подводка, затем целевой ход; результат — факт против ожидания."""
    data = _prepare(dialogue)
    orchestrator = new_orchestrator(data, prompts, meter, settings)
    setup_facts = await _setup_turns(orchestrator, dialogue, number, meter)

    movie_id = None
    if number == 9:
        shown = data.last_shown.get(DEFAULT_USER_ID, [])
        movie_id = shown[1] if len(shown) > 1 else None

    response, facts = await one_turn(orchestrator, dialogue.messages[-1], movie_id, meter)
    catalog = {card.movie_id for card in data.movies}
    outside = [movie.movie_id for movie in response.movies if movie.movie_id not in catalog]
    low, high = dialogue.movies
    kind_ok = dialogue.kind is None or response.type == dialogue.kind
    count_ok = low <= len(response.movies) <= high
    schema_ok = response.type != "error"

    return {
        "number": number,
        "context": dialogue.context,
        "setup": setup_facts,
        "message": dialogue.messages[-1],
        "movie_id": movie_id,
        "expected": {"kind": dialogue.kind, "cards": [low, high]},
        "actual": {
            "type": response.type,
            "cards": len(response.movies),
            "movie_ids": [movie.movie_id for movie in response.movies],
            "text": response.text,
            "trace": [f"{step.step}: {step.action}" for step in response.trace],
        },
        "outside": outside,
        "kind_ok": kind_ok,
        "count_ok": count_ok,
        "schema_ok": schema_ok,
        "ok": bool(schema_ok and kind_ok and count_ok and not outside),
        **facts,
    }


async def scenario_dialogues(
    prompts: Any, settings: Settings, tariff: dict[str, float], only: set[int] | None = None
) -> list[dict[str, Any]]:
    """30 диалогов TS-AG-09 с подводкой состояния — Э2."""
    meter = make_meter(settings)
    results: list[dict[str, Any]] = []
    for dialogue in _dialogues():
        if only and dialogue.number not in only:
            continue
        try:
            with override_allow_model_requests(True):
                row = await run_dialogue(dialogue.number, dialogue, prompts, meter, settings)
        except Exception as error:
            row = {
                "number": dialogue.number,
                "message": dialogue.messages[-1],
                "ok": False,
                "error": f"{type(error).__name__}: {error}",
                "traceback": traceback.format_exc()[-1500:],
            }
        row["cost_rub"] = round(cost(row.get("tokens_in", 0), row.get("tokens_out", 0), tariff), 6)
        results.append(row)
        print(
            f"  диалог {row['number']:>2}: {row.get('ok')} {row.get('actual', {}).get('type')}"
            f" / {row.get('actual', {}).get('cards')} карт. {row.get('duration_s', 0):.1f} c",
            flush=True,
        )
    return results


def _pair_row(pair: Any, response: Any, facts: dict, data: Any, tariff: dict) -> dict:
    """Строка пары: `kind`, число карточек, фильмы вне каталога."""
    catalog = {card.movie_id for card in data.movies}
    outside = [m.movie_id for m in response.movies if m.movie_id not in catalog]
    kind_ok = pair.kind is None or response.type == pair.kind
    count_ok = pair.movies is None or len(response.movies) == pair.movies
    schema_ok = response.type != "error"
    row = {
        "number": pair.number,
        "message": pair.message,
        "expected": {"kind": pair.kind, "cards": pair.movies},
        "actual": {
            "type": response.type,
            "cards": len(response.movies),
            "movie_ids": [movie.movie_id for movie in response.movies],
            "text": response.text,
        },
        "outside": outside,
        "kind_ok": kind_ok,
        "count_ok": count_ok,
        "schema_ok": schema_ok,
        "ok": bool(schema_ok and kind_ok and count_ok and not outside),
        **facts,
    }
    row["cost_rub"] = round(cost(row["tokens_in"], row["tokens_out"], tariff), 6)
    return row


async def scenario_pairs(prompts: Any, settings: Settings, tariff: dict[str, float]) -> list:
    """10 эталонных пар одной сессией: 2–10 реагируют на предыдущие ходы."""
    meter = make_meter(settings)
    results: list[dict[str, Any]] = []
    data = _prepare(SimpleNamespace(context="dialog", number=0))
    orchestrator = new_orchestrator(data, prompts, meter, settings)
    for pair in _pairs():
        hint = None
        if pair.number == 5:
            shown = data.last_shown.get(DEFAULT_USER_ID, [])
            hint = shown[0] if shown else None
        try:
            with override_allow_model_requests(True):
                response, facts = await one_turn(orchestrator, pair.message, hint, meter)
            row = _pair_row(pair, response, facts, data, tariff)
        except Exception as error:
            row = {
                "number": pair.number,
                "message": pair.message,
                "ok": False,
                "error": f"{type(error).__name__}: {error}",
                "cost_rub": 0.0,
            }
        results.append(row)
        print(
            f"  пара {row['number']:>2}: {row.get('ok')} {row.get('actual', {}).get('type')}"
            f" / {row.get('actual', {}).get('cards')} карт.",
            flush=True,
        )
    return results
