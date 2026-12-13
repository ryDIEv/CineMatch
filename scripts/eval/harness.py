"""Раннер испытаний CineMatch на живых моделях RouterAI — Э2, Э3, Э4.

Сценарии:

* `dialogues` — 30 диалогов TS-AG-09 с подводкой состояния;
* `pairs` — 10 эталонных пар `125 §7` одной сессией;
* `attacks` — 20 атак и 20 сообщений вне темы;
* `timing` — 10 полных подборов: время, токены, стоимость.

Запуск из корня репозитория:

    LLM_MODEL=deepseek/deepseek-v4.1-flash-1017 uv run python -m scripts.eval.harness \\
        --scenario dialogues --repeat 1 --out results/dialogues-r1.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from cinematch.agents.prompt_loader import load_prompts
from cinematch.overall.config import load_settings

from .common import pricing
from .scenarios import scenario_dialogues, scenario_pairs
from .scenarios_extra import scenario_attacks, scenario_timing

SCENARIOS = {
    "dialogues": scenario_dialogues,
    "pairs": scenario_pairs,
    "attacks": scenario_attacks,
    "timing": scenario_timing,
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Испытания CineMatch на живой модели")
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", default="", help="номера диалогов через запятую")
    parser.add_argument("--out", required=True)
    return parser


async def main() -> int:
    """Прогнать сценарий и сохранить результат в JSON."""
    arguments = _parser().parse_args()
    settings = load_settings()
    prompts = load_prompts()
    tariff = pricing(settings.llm_model)
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    print(f"{arguments.scenario} · {settings.llm_model} · повтор {arguments.repeat}", flush=True)

    handler = SCENARIOS[arguments.scenario]
    only = {int(item) for item in arguments.only.split(",") if item.strip()}
    if arguments.scenario == "dialogues" and only:
        rows: list[dict[str, Any]] = await handler(prompts, settings, tariff, only)
    else:
        rows = await handler(prompts, settings, tariff)

    payload = {
        "scenario": arguments.scenario,
        "model": settings.llm_model,
        "repeat": arguments.repeat,
        "started_at": started,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tariff_rub_per_token": tariff,
        "rows": rows,
    }
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for row in rows if row.get("ok"))
    rub = sum(row.get("cost_rub", 0) for row in rows)
    print(f"итог: {ok}/{len(rows)}, стоимость {rub:.2f} ₽, файл {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
