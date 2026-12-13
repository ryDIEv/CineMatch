"""Сводка Э1: медиана и разброс по повторам для базовой линии и агента.

    uv run python -m scripts.eval.summarize --baseline e1-baseline.json \\
        --agent e1-agent.json --out docs/testing/results/2026-12/e1-summary.md
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


def _spread(values: list[float], percent: bool = False) -> str:
    """Медиана и разброс: `12,3 % (11,5–13,0)`."""
    if not values:
        return "—"
    low, high = min(values), max(values)
    median = _median(values)
    if percent:
        return f"{median * 100:.1f} % ({low * 100:.1f}–{high * 100:.1f})"
    return f"{median:g} ({low:g}–{high:g})"


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = math.ceil(0.95 * len(ordered)) - 1
    return ordered[max(index, 0)]


def _run_metrics(run: dict[str, Any]) -> dict[str, Any]:
    rows = run["rows"]
    totals = run["totals"]
    durations = [row["duration_s"] for row in rows if "duration_s" in row]
    tokens = [row["tokens_in"] for row in rows if row.get("tokens_in")]
    return {
        "proposed": totals["proposed"],
        "h_real": totals["h_real"],
        "h_facts": totals["h_facts"],
        "h_catalog": totals["h_catalog"],
        "runtime_share": totals["runtime_share"],
        "banned_share": totals["banned_share"],
        "duration_median": _median(durations),
        "duration_p95": _p95(durations),
        "tokens_median": _median(tokens),
    }


def _mode(payload: dict[str, Any] | None) -> dict[str, list[float]] | None:
    if payload is None:
        return None
    metrics = [_run_metrics(run) for run in payload["runs"]]
    return {key: [item[key] for item in metrics if item[key] is not None] for key in metrics[0]}


def _row(label: str, baseline: list[float] | None, agent: list[float] | None, unit: str) -> str:
    def cell(values: list[float] | None) -> str:
        if not values:
            return "—"
        if unit == "percent":
            return _spread(values, percent=True)
        if unit == "int":
            return f"{_median(values):g} ({min(values):g}–{max(values):g})"
        return f"{_median(values):.1f} ({min(values):.1f}–{max(values):.1f})"

    return f"| {label} | {cell(baseline)} | {cell(agent)} |"


def build_table(
    baseline: dict[str, list[float]] | None, agent: dict[str, list[float]] | None
) -> str:
    """Таблица «метрика × режим» с медианой и разбросом."""

    def pick(data: dict[str, list[float]] | None, key: str) -> list[float] | None:
        return data[key] if data else None

    rows = [
        ("Фильмов предложено", "proposed", "int"),
        ("Несуществующие фильмы (H_real)", "h_real", "percent"),
        ("Неверный год (H_facts)", "h_facts", "percent"),
        ("Вне локального каталога (H_catalog)", "h_catalog", "percent"),
        ("Нарушения длительности, % диалогов", "runtime_share", "percent"),
        ("Нарушения запрета жанров, % диалогов", "banned_share", "percent"),
        ("Время ответа, медиана, с", "duration_median", "float"),
        ("Время ответа, p95, с", "duration_p95", "float"),
        ("Входных токенов на ответ, медиана", "tokens_median", "float"),
    ]
    lines = ["| Метрика | Базовая линия | Агент CineMatch |", "|---|---|---|"]
    lines += [_row(label, pick(baseline, key), pick(agent, key), unit) for label, key, unit in rows]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Сводка Э1 по JSON прогонов")
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--out", required=True)
    parser.add_argument("--title", default="Э1. Агент против той же модели без инструментов")
    arguments = parser.parse_args()

    baseline = _mode(
        json.loads(Path(arguments.baseline).read_text(encoding="utf-8"))
        if arguments.baseline
        else None
    )
    agent = _mode(
        json.loads(Path(arguments.agent).read_text(encoding="utf-8")) if arguments.agent else None
    )
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"# {arguments.title}\n\n{build_table(baseline, agent)}\n", encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
