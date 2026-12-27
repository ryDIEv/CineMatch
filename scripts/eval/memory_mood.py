"""Повтор Э5 на копии полного каталога и синтетическом профиле."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from pydantic_ai.models import override_allow_model_requests

from cinematch.agents.llm import LlmClient
from cinematch.agents.orchestrator import Orchestrator
from cinematch.agents.prompt_loader import PROMPTS_VERSION, load_prompts
from cinematch.data import api as data
from cinematch.overall.config import load_settings
from cinematch.overall.contracts import SessionState
from scripts.eval.common import Meter, copy_catalog

USER_ID = "eval:memory-2026-12-27"
RATINGS = (
    ("Джокер", 2019, 9),
    ("Прибытие", 2016, 10),
    ("Одержимость", 2014, 9),
    ("Прочь", 2017, 2),
)
REQUEST = "устал, один, полтора часа"
CALM_REQUEST = "весь день на нервах, хочу спокойное"


def seed_ratings() -> None:
    """Четыре оценки из методики; по одному точному названию и году."""
    for title, year, rating in RATINGS:
        movie = next(
            card
            for card in data.search_movie(title, year)
            if card.title == title and card.year == year
        )
        data.save_rating(user_id=USER_ID, movie_id=movie.movie_id, rating=rating, source="manual")


async def turn(orc: Orchestrator, meter: Meter, label: str, message: str) -> dict[str, Any]:
    """Один независимый ход со свежим контекстом, при сохранении оценок."""
    data.save_session_state(USER_ID, SessionState(stage="dialog"))
    started = time.monotonic()
    meter.usage = None
    response = await orc.handle_user_turn(USER_ID, message)
    record = {
        "label": label,
        "message": message,
        "duration_s": round(time.monotonic() - started, 3),
        "response": response.model_dump(mode="json"),
        "tokens_in": meter.usage.tokens_in if meter.usage else 0,
        "tokens_out": meter.usage.tokens_out if meter.usage else 0,
    }
    print(label, response.type, len(response.movies), flush=True)
    return record


async def run(out: Path) -> None:
    """Три прогона до/после оценок, три — настроение, один — вопрос о вкусе."""
    settings = load_settings()
    if data.get_catalog_size() < 10000:
        raise ValueError("Э5 требует полный каталог из 10 000 фильмов.")
    if data.get_user(USER_ID) is not None:
        raise ValueError("В копии базы уже есть пользователь эксперимента.")
    data.save_consent(USER_ID, "web")
    data.save_user_settings(USER_ID, "Москва", 55.75, 37.62)
    meter = Meter(client=LlmClient(settings))
    orc = Orchestrator(
        data=data,
        prompts=load_prompts(),
        models_factory=meter.factory,
        settings=settings,
        turn_timeout_s=settings.turn_timeout_s,
    )
    payload: dict[str, Any] = {
        "model": settings.llm_model,
        "prompt_version": PROMPTS_VERSION,
        "catalog_size": data.get_catalog_size(),
        "scope": (
            "isolated synthetic user; ratings inserted via public data API; fresh session each run"
        ),
        "runs": [],
    }
    with override_allow_model_requests(True):
        for _ in range(3):
            payload["runs"].append(await turn(orc, meter, "before", REQUEST))
        seed_ratings()
        payload["profile"] = data.get_user_profile(USER_ID).model_dump(mode="json")
        for label, message in (("after", REQUEST), ("calm", CALM_REQUEST)):
            for _ in range(3):
                payload["runs"].append(await turn(orc, meter, label, message))
        payload["runs"].append(await turn(orc, meter, "taste", "Что я люблю?"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = Path(load_settings().db_path)
    with tempfile.TemporaryDirectory(prefix="cinematch-e5-") as temporary:
        target = Path(temporary) / "catalog.db"
        copy_catalog(source, target)
        os.environ["CINEMATCH_DB_PATH"] = str(target)
        asyncio.run(run(args.out))


if __name__ == "__main__":
    main()
