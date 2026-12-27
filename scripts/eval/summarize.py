"""Сводка Э1: медиана и разброс по повторам для базовой линии и агента.

    uv run python -m scripts.eval.summarize --baseline e1-baseline.json \
        --agent e1-agent.json --manual-check e1-manual-check.json --out e1-summary.md

С `--manual-check` в таблицу добавляется строка про ручную проверку и список
названий, которых автоматика не нашла, а человек нашёл.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any


def _num(value: float, digits: int = 1) -> str:
    """Число с запятой: в документах проекта десятичный разделитель — запятая."""
    return f"{value:.{digits}f}".replace(".", ",")


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


def _spread(values: list[float], percent: bool = False) -> str:
    """Медиана и разброс: `12,3 % (11,5–13,0)`."""
    if not values:
        return "—"
    low, high = min(values), max(values)
    median = _median(values)
    if percent:
        return f"{_num(median * 100)} % ({_num(low * 100)}–{_num(high * 100)})"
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
        "runtime_violations": totals["runtime_violations"],
        "runtime_dialogues": totals["runtime_dialogues"],
        "runtime_with_selection": totals.get("runtime_with_selection", totals["runtime_dialogues"]),
        "banned_violations": totals["banned_violations"],
        "banned_dialogues": totals["banned_dialogues"],
        "banned_with_selection": totals.get("banned_with_selection", totals["banned_dialogues"]),
        "with_selection": totals.get("with_selection", totals["dialogues"]),
        "dialogues": totals["dialogues"],
        "turns_median": _median(
            [row.get("turns", 1) for row in rows if row.get("proposed", 0) > 0]
        ),
        "duration_median": _median(durations),
        "duration_p95": _p95(durations),
        "tokens_median": _median(tokens),
    }


def _mode(payload: dict[str, Any] | None) -> dict[str, list[float]] | None:
    if payload is None:
        return None
    metrics = [_run_metrics(run) for run in payload["runs"]]
    keys = list(metrics[0])
    return {key: [item[key] for item in metrics if item[key] is not None] for key in keys}


def _cell(values: list[float] | None, unit: str) -> str:
    if not values:
        return "—"
    if unit == "percent":
        return _spread(values, percent=True)
    if unit == "int":
        return f"{_median(values):g} ({min(values):g}–{max(values):g})"
    return f"{_num(_median(values))} ({_num(min(values))}–{_num(max(values))})"


def _row(label: str, baseline: list[float] | None, agent: list[float] | None, unit: str) -> str:
    return f"| {label} | {_cell(baseline, unit)} | {_cell(agent, unit)} |"


def _counts_row(
    label: str, baseline: tuple[list[float], list[float]], agent: tuple[list[float], list[float]]
) -> str:
    """Строка нарушений с числами по повторам: `3 / 4 / 4 из 5`."""

    def cell(pair: tuple[list[float], list[float]]) -> str:
        violations, totals = pair
        if not violations or not totals:
            return "—"
        if len(set(totals)) == 1:
            return f"{' / '.join(f'{v:g}' for v in violations)} из {totals[0]:g}"
        return " / ".join(f"{v:g} из {t:g}" for v, t in zip(violations, totals, strict=False))

    return f"| {label} | {cell(baseline)} | {cell(agent)} |"


def _manual_cell(payload: dict[str, Any], manual: dict[str, Any]) -> str:
    """Строка «после ручной проверки»: несовпадения, которых человек не подтвердил."""
    checked = manual.get("checked", [])
    checked_keys = {item["title"] for item in checked if item.get("real")}
    proposed = 0
    missing_instances = 0
    unique_missing: set[str] = set()
    left = 0
    for run in payload["runs"]:
        for row in run["rows"]:
            proposed += row.get("proposed", 0)
            for film in row.get("films", []):
                if film.get("found"):
                    continue
                key = film["title"]
                unique_missing.add(key)
                missing_instances += 1
                if key not in checked_keys:
                    left += 1
    share = round(left / proposed * 100, 1) if proposed else 0.0
    verified = len(unique_missing) - len(unique_missing - checked_keys)
    if left == 0:
        tail = (
            f"автоматических несовпадений {missing_instances} — все {verified} уникальных "
            f"названий оказались реальными фильмами под другими названиями"
        )
    else:
        tail = (
            f"автоматических несовпадений {missing_instances}, проверено {verified} из "
            f"{len(unique_missing)} уникальных названий"
        )
    return f"{_num(share)} % ({left} из {proposed}; {tail})"


def _manual_list(manual: dict[str, Any]) -> list[str]:
    checked = manual.get("checked", [])
    if not checked:
        return []
    lines = ["", "| Название от модели | Год | Что в TMDB |", "|---|---|---|"]
    lines += [
        f"| «{item['title']}» | {item.get('year') or '—'} | "
        f"{item.get('tmdb_title', '—')} ({item.get('tmdb_year', '—')}) |"
        for item in checked
    ]
    return lines


def _violation_rows(
    baseline: dict[str, list[float]] | None, agent: dict[str, list[float]] | None
) -> list[str]:
    """Строки про подборки: сколько их было и сколько среди них нарушений."""

    def pick(data: dict[str, list[float]] | None, key: str) -> list[float] | None:
        return data[key] if data else None

    def pair(data: dict[str, list[float]] | None, value: str, total: str) -> tuple[list, list]:
        return (pick(data, value) or [], pick(data, total) or [])

    return [
        _counts_row(
            "Диалогов с подборкой",
            pair(baseline, "with_selection", "dialogues"),
            pair(agent, "with_selection", "dialogues"),
        ),
        _counts_row(
            "Нарушения длительности, диалоги с подборкой",
            pair(baseline, "runtime_violations", "runtime_with_selection"),
            pair(agent, "runtime_violations", "runtime_with_selection"),
        ),
        _counts_row(
            "Нарушения запрета жанров, диалоги с подборкой",
            pair(baseline, "banned_violations", "banned_with_selection"),
            pair(agent, "banned_violations", "banned_with_selection"),
        ),
        _row(
            "Ходов до подборки, медиана",
            pick(baseline, "turns_median"),
            pick(agent, "turns_median"),
            "float",
        ),
    ]


def build_table(
    baseline: dict[str, list[float]] | None,
    agent: dict[str, list[float]] | None,
    manual_cell: str | None = None,
) -> str:
    """Таблица «метрика × режим» с медианой, разбросом и числами по повторам."""

    def pick(data: dict[str, list[float]] | None, key: str) -> list[float] | None:
        return data[key] if data else None

    rows = [
        ("Фильмов предложено", "proposed", "int"),
        ("Несуществующие фильмы (H_real)", "h_real", "percent"),
        ("Неверный год (H_facts)", "h_facts", "percent"),
        ("Вне локального каталога (H_catalog)", "h_catalog", "percent"),
        ("Время ответа, медиана, с", "duration_median", "float"),
        ("Время ответа, p95, с", "duration_p95", "float"),
        ("Входных токенов на ответ, медиана", "tokens_median", "float"),
    ]
    lines = ["| Метрика | Базовая линия | Агент CineMatch |", "|---|---|---|"]
    for label, key, unit in rows:
        lines.append(_row(label, pick(baseline, key), pick(agent, key), unit))
        if key == "h_real" and manual_cell:
            lines.append(f"| Несуществующие фильмы после ручной проверки | {manual_cell} | — |")
    lines += _violation_rows(baseline, agent)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Сводка Э1 по JSON прогонов")
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--manual-check", default=None)
    parser.add_argument("--out", required=True)
    parser.add_argument("--title", default="Э1. Агент против той же модели без инструментов")
    arguments = parser.parse_args()

    baseline_payload = (
        json.loads(Path(arguments.baseline).read_text(encoding="utf-8"))
        if arguments.baseline
        else None
    )
    agent_payload = (
        json.loads(Path(arguments.agent).read_text(encoding="utf-8")) if arguments.agent else None
    )
    manual = (
        json.loads(Path(arguments.manual_check).read_text(encoding="utf-8"))
        if arguments.manual_check
        else None
    )

    manual_cell = None
    if manual and baseline_payload:
        manual_cell = _manual_cell(baseline_payload, manual)
    parts = [
        "# " + arguments.title,
        "",
        build_table(_mode(baseline_payload), _mode(agent_payload), manual_cell),
    ]
    if manual and baseline_payload:
        parts += _manual_list(manual)
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
