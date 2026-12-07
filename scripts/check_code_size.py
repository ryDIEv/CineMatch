#!/usr/bin/env python3
"""Проверка размеров файлов и функций (этап 2, refactor/split-modules).

Ограничения: файл — не длиннее 400 строк, функция или метод — не длиннее 50.
Считаются все Python-файлы кода и тестов; пустые строки входят в длину, как в
редакторе. Вложенные функции считаются отдельно: они тоже видны на защите.

Запуск из корня репозитория:

    python scripts/check_code_size.py

Код возврата 1 — есть нарушения, 0 — их нет. Параметр `--all` печатает полную
таблицу, а не только нарушения.
"""

from __future__ import annotations

import argparse
import ast
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# Миграции не входят: `upgrade()` — исторический снимок схемы Alembic,
# его длина не относится к коду приложения и не показывается на защите.
TARGETS = ("cinematch", "tests", "scripts")
MAX_FILE_LINES = 400
MAX_FUNCTION_LINES = 50


def python_files() -> list[str]:
    """Python-файлы проверяемых каталогов, без кэшей."""
    paths: list[str] = []
    for folder in TARGETS:
        for base, dirs, files in os.walk(os.path.join(ROOT, folder)):
            dirs[:] = [name for name in dirs if name != "__pycache__"]
            paths += [os.path.join(base, name) for name in files if name.endswith(".py")]
    return sorted(paths)


def functions(tree: ast.AST) -> list[tuple[str, int, int]]:
    """Все функции и методы: имя, первая и последняя строка."""
    result: list[tuple[str, int, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = min([node.lineno, *[item.lineno for item in node.decorator_list]])
        result.append((node.name, start, node.end_lineno or node.lineno))
    return result


def _print_largest(longest: list[tuple[int, str, str]], count: int) -> None:
    """Напечатать самые длинные функции: размер, имя, файл."""
    print()
    print(f"Самые длинные функции (топ-{count}):")
    for size, relative, name in sorted(longest, reverse=True)[:count]:
        print(f"    {size:3}  {name}  ({relative})")


def _parser() -> argparse.ArgumentParser:
    """Аргументы командной строки проверки размеров."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all", action="store_true", help="печатать все файлы, не только нарушения"
    )
    parser.add_argument(
        "--largest",
        type=int,
        default=0,
        metavar="N",
        help="показать N самых длинных функций",
    )
    return parser


def main() -> int:
    args = _parser().parse_args()

    violations = 0
    longest: list[tuple[int, str, str]] = []
    print(f"Пределы: файл ≤ {MAX_FILE_LINES} строк, функция ≤ {MAX_FUNCTION_LINES} строк")
    print()
    for path in python_files():
        relative = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        length = len(source.splitlines())
        try:
            tree = ast.parse(source)
        except SyntaxError as error:
            print(f"[!] {relative}: не разобран ({error.msg})")
            violations += 1
            continue
        measured = [(name, end - start + 1) for name, start, end in functions(tree)]
        longest += [(size, relative, name) for name, size in measured]
        long_functions = [(name, size) for name, size in measured if size > MAX_FUNCTION_LINES]
        file_bad = length > MAX_FILE_LINES
        if file_bad or long_functions:
            violations += 1
            mark = "!" if file_bad else "+"
            print(f"[{mark}] {relative}: {length} строк")
            for name, size in sorted(long_functions, key=lambda item: -item[1]):
                print(f"    {name}: {size} строк")
        elif args.all:
            print(f"[+] {relative}: {length} строк")

    if args.largest:
        _print_largest(longest, args.largest)

    if violations:
        print()
        print(f"Нарушений: {violations}")
        return 1
    print("Нарушений нет.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
