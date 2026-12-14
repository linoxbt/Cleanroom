#!/usr/bin/env python3
"""lint_mandates.py: mandate header check and banned-vocabulary scan (spec §5, §7, AM-09).

    lint_mandates.py mandates/*.md --banned factory/banned_words.txt \
        [--banned factory/banned_words.task.txt] [--allow-placeholder]

Each mandate must:
  * start with "Harness: <name>" on line 1 and "Model: <id>" on line 2, optionally followed by
    "Provider: <...>" and "Effort: <...>" lines (also placeholders until Day 0). A "<...>"
    placeholder model is an error unless --allow-placeholder is given (CI before Day 0);
  * contain no banned term from line 3 on.

Banned-list format: see factory/banned_words.txt. A list whose file name contains
".task." is a task list. Its hits are reported as "task-term#<n>", so task
words never appear in lint output or committed reports (AM-09).

Exit codes: 0 clean, 1 violations, 3 usage/IO error.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import cleanroom_common as cc


@dataclass
class Term:
    label: str
    regex: re.Pattern


def load_banned(path: Path) -> list[Term]:
    is_task = ".task." in path.name
    terms: list[Term] = []
    for n, raw in enumerate(cc.read_text(path).splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        label = f"task-term#{len(terms) + 1}" if is_task else line
        try:
            if line.startswith("re:"):
                rx = re.compile(line[3:], re.IGNORECASE)
            elif line.startswith("="):
                rx = re.compile(r"(?<![\w])" + re.escape(line[1:]) + r"(?![\w])")
            else:
                rx = re.compile(r"(?<![\w])" + re.escape(line) + r"(?![\w])", re.IGNORECASE)
        except re.error as exc:
            raise cc.CliError(f"{path}:{n}: bad regex ({exc})") from exc
        terms.append(Term(label, rx))
    return terms


def lint_file(path: Path, terms: list[Term], allow_placeholder: bool) -> list[str]:
    problems = []
    lines = cc.read_text(path).splitlines()
    if len(lines) < 2:
        return [f"{path}: fewer than two lines"]
    m1 = re.fullmatch(r"Harness: (\S.*)", lines[0])
    m2 = re.fullmatch(r"Model: (\S.*)", lines[1])
    if not m1:
        problems.append(f"{path}:1: first line must be 'Harness: <name>'")
    if not m2:
        problems.append(f"{path}:2: second line must be 'Model: <id>'")
    elif re.search(r"<[^>]*>", m2.group(1)) and not allow_placeholder:
        problems.append(f"{path}:2: model is still a placeholder")
    # Optional header lines the event guide recommends: they name the seat's setup, not the task.
    body = 2
    while body < len(lines) and (h := re.fullmatch(r"(Provider|Effort): (\S.*)", lines[body])):
        if re.search(r"<[^>]*>", h.group(2)) and not allow_placeholder:
            problems.append(f"{path}:{body + 1}: {h.group(1).lower()} is still a placeholder")
        body += 1
    for i, line in enumerate(lines[body:], body + 1):
        for term in terms:
            if term.regex.search(line):
                problems.append(f"{path}:{i}: banned {term.label}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="lint_mandates.py", description="Lint seat mandates.")
    parser.add_argument("mandates", nargs="+", type=Path)
    parser.add_argument("--banned", action="append", type=Path, required=True)
    parser.add_argument("--allow-placeholder", action="store_true")
    args = parser.parse_args(argv)

    generic, task = [], []
    for b in args.banned:
        (task if ".task." in b.name else generic).extend(load_banned(b))
    problems = []
    for m in args.mandates:
        problems += lint_file(m, generic + task, args.allow_placeholder)
    verdict = "PASS" if not problems else "FAIL"
    cc.summary(f"LINT {verdict} files={len(args.mandates)} generic_terms={len(generic)} "
               f"task_terms={len(task)} hits={len(problems)}")
    for p in problems:
        print(p)
    return cc.EXIT_OK if not problems else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
