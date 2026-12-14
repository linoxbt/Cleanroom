#!/usr/bin/env python3
"""package_check.py: is the submission repo complete? (spec §13 repo tree, R2, Sun Dec 20 exit criterion)

    package_check.py --repo <fresh clone of the submission repo> --stages N
                     [--mandates-from <factory repo>/mandates] [--banned factory/banned_words.txt ...]
                     [--allow-missing slides]

Run it on a FRESH clone (git clone, not your working copy), so it sees what judges see.

Checks, each reported as one line:
  files      README.md, FACTORY.md, LICENSE, room.json, usage.json, mandates/{foreman,builder,examiner}.md,
             factory/, design/DESIGN-1.md, rulings/RULINGS.md, reports/{audit.txt, clean_check.txt,
             ratchet.txt, metrics.json}, examiner-evidence/, docs/slides.pdf
  stages     stage-1 ... stage-N each have a Dockerfile and RUN.md; no stage beyond N
  templates  FACTORY.md and README.md are not still the heading-only templates
  mandates   lint clean with real model lines; byte-identical to --mandates-from when given
  secrets    secrets_scan finds nothing, including in room.json
  audit      reports/audit.txt starts with "AUDIT PASS"
  licence    LICENSE matches --licence (default MIT, as spec R1 step 1 requires)

Exit codes: 0 complete, 1 something is missing or wrong, 3 usage/IO error.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cleanroom_common as cc
import lint_mandates
import secrets_scan

HERE = Path(__file__).resolve().parent
REQUIRED = ["README.md", "FACTORY.md", "LICENSE", "room.json", "usage.json", "mandates/foreman.md", "mandates/builder.md",
            "mandates/examiner.md", "factory/warden.py", "design/DESIGN-1.md", "rulings/RULINGS.md",
            "reports/audit.txt", "reports/clean_check.txt", "reports/ratchet.txt", "reports/metrics.json",
            "examiner-evidence", "docs/slides.pdf"]
OPTIONAL_KEYS = {"slides": "docs/slides.pdf", "mutation": "reports/mutation.txt"}
TEMPLATE_MARK = "<!-- cleanroom:template -->"


LICENCE_MARKS = {"MIT": "MIT License", "Apache-2.0": "Apache License"}


def check(repo: Path, stages: int, mandates_from: Path | None, banned: list[Path],
          allow_missing: set[str], licence: str = "MIT") -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    skip = {OPTIONAL_KEYS[k] for k in allow_missing}
    missing = [r for r in REQUIRED if r not in skip and not (repo / r).exists()]
    results.append(("files", not missing, "all present" if not missing else "missing " + ", ".join(missing)))

    problems = []
    for n in range(1, stages + 1):
        for f in ("Dockerfile", "RUN.md"):
            if not (repo / f"stage-{n}" / f).is_file():
                problems.append(f"stage-{n}/{f}")
    extra = sorted(p.name for p in repo.glob("stage-*") if p.is_dir() and p.name.split("-", 1)[1].isdigit()
                   and int(p.name.split("-", 1)[1]) > stages)
    problems += [f"unexpected {e}" for e in extra]
    results.append(("stages", not problems, f"stage-1..{stages} complete" if not problems else "; ".join(problems)))

    still = [f for f in ("FACTORY.md", "README.md") if (repo / f).is_file() and TEMPLATE_MARK in (repo / f).read_text()]
    results.append(("templates", not still, "written" if not still else "still the template: " + ", ".join(still)))

    terms = [t for b in banned for t in lint_mandates.load_banned(b)]
    lint = []
    for role in ("foreman", "builder", "examiner"):
        m = repo / "mandates" / f"{role}.md"
        if not m.is_file():
            continue
        lint += lint_mandates.lint_file(m, terms, allow_placeholder=False)
        if mandates_from is not None:
            src = mandates_from / f"{role}.md"
            if not src.is_file() or src.read_bytes() != m.read_bytes():
                lint.append(f"{role}.md differs from {src}")
    results.append(("mandates", not lint, "lint clean" + (", identical to source" if mandates_from else "")
                    if not lint else "; ".join(lint[:5])))

    scan = subprocess.run([sys.executable, str(HERE / "secrets_scan.py"), str(repo), "--all"],
                          capture_output=True, text=True)
    first = scan.stdout.splitlines()[0] if scan.stdout else "no output"
    results.append(("secrets", scan.returncode == 0, first))

    audit = repo / "reports" / "audit.txt"
    ok = audit.is_file() and audit.read_text().startswith("AUDIT PASS")
    results.append(("audit", ok, "AUDIT PASS recorded" if ok else "reports/audit.txt missing or not a pass"))

    lic = repo / "LICENSE"
    ok = lic.is_file() and LICENCE_MARKS[licence] in lic.read_text()[:400]
    results.append(("licence", ok, licence if ok else f"LICENSE missing or not {licence}"))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="package_check.py", description="Check the submission package on a fresh clone.")
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--stages", required=True, type=int)
    parser.add_argument("--mandates-from", type=Path)
    parser.add_argument("--banned", type=Path, action="append", default=[])
    parser.add_argument("--allow-missing", action="append", default=[], choices=sorted(OPTIONAL_KEYS))
    parser.add_argument("--licence", default="MIT", choices=sorted(LICENCE_MARKS))
    args = parser.parse_args(argv)
    if not args.repo.is_dir():
        raise cc.CliError(f"{args.repo} is not a directory")
    if args.stages < 1:
        raise cc.CliError("--stages must be at least 1")
    banned = args.banned or [HERE / "banned_words.txt"]
    results = check(args.repo, args.stages, args.mandates_from, banned, set(args.allow_missing), args.licence)
    failed = [r for r in results if not r[1]]
    cc.summary(f"PACKAGE {'PASS' if not failed else 'FAIL'} checks={len(results)} failed={len(failed)}")
    for name, ok, detail in results:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}")
    return cc.EXIT_OK if not failed else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
