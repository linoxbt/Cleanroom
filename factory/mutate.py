#!/usr/bin/env python3
"""mutate.py: how much of the product's behaviour do the probes actually pin down? (spec §12, A13)

POST-RUN ONLY. This tool reads product code and probes together, which is exactly what the
wall forbids during a run. Run it by hand after the deadline, or on a rehearsal, never
from a seat.

    mutate.py plan --folder <accepted folder> [--rules rules.json] [--max 20] [--seed 1]
    mutate.py run  --folder <accepted folder> --probes <probe dir> [--list ids.list]
                   [--rules rules.json] [--max 20] [--seed 1] [--port 18200] --out <dir>

A mutant is a copy of the folder with one edit at one site. Each mutant is served with
`svc.py up --dir` under a neutral id (mut-001, ...), and the probes run against it.

  killed     a probe that passed on the unmutated folder now fails
  survived   every baseline-passing probe still passes: a gap, or an equivalent mutant
             (review the diff in report.md)
  stillborn  the mutant did not build or start; it is not counted in the kill rate

Operators are generic edits on source text. They never name product concepts:

  flip-eq      == ↔ !=            flip-order   < ↔ >=, > ↔ <=
  flip-bool    True ↔ False, true ↔ false
  drop-not     `if not x` → `if x`, `if (!x` → `if (x`
  drop-guard   neutralise one line that guards a retry, a lock, a transaction or a
               uniqueness check (keywords below). Python lines become `pass`.

rules.json adds targeted mutants written AFTER acceptance, from the accepted code:
  [{"id": "r1", "class": "atomicity", "file": "*.py", "find": "<regex>", "replace": "<text>"}]
Each match site of each rule becomes one candidate mutant.

Exit codes: 0 done, 1 the baseline failed (no probe passes on the unmutated folder),
3 usage/IO error.
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import cleanroom_common as cc
import probe_runner

HERE = Path(__file__).resolve().parent
SKIP_NAMES = {"Dockerfile", "RUN.md", "README.md"}
SKIP_SUFFIXES = {".md", ".txt", ".lock", ".json", ".toml", ".cfg", ".ini", ".yml", ".yaml", ".svg",
                 ".png", ".jpg", ".ico", ".map"}
COMMENT = re.compile(r"^\s*(#|//|--|/\*|\*)")
GUARD_WORDS = re.compile(r"\b(retry|retries|idempot\w*|dedup\w*|seen|processed|lock|acquire|release|"
                         r"commit|rollback|begin|transaction|atomic|unique|exists|fsync|flush|"
                         r"rename|replace)\b", re.I)


@dataclass(frozen=True)
class Site:
    operator: str
    file: str       # relative to the folder
    line: int       # 1-based
    start: int      # column span of the edit within the line
    end: int
    replacement: str
    whole_line: bool = False

    @property
    def key(self) -> str:
        return f"{self.operator}:{self.file}:{self.line}:{self.start}"


OPS: list[tuple[str, re.Pattern, object]] = [
    ("flip-eq", re.compile(r"(?<![=!<>])(==|!=)(?!=)"), lambda m: "!=" if m.group(1) == "==" else "=="),
    ("flip-order", re.compile(r"(?<![<>=-])(<=|>=|<|>)(?![<>=])"),
     lambda m: {"<": ">=", ">=": "<", ">": "<=", "<=": ">"}[m.group(1)]),
    ("flip-bool", re.compile(r"\b(True|False|true|false)\b"),
     lambda m: {"True": "False", "False": "True", "true": "false", "false": "true"}[m.group(1)]),
    ("drop-not", re.compile(r"\bif\s+not\s+|\bif\s*\(\s*!(?!=)"),
     lambda m: "if " if "not" in m.group(0) else m.group(0).replace("!", "")),
]


def source_files(folder: Path) -> list[Path]:
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if not p.is_file() or p.is_symlink() or any(part.startswith(".") for part in rel.parts):
            continue
        if p.name in SKIP_NAMES or p.name.startswith("Dockerfile") or p.suffix.lower() in SKIP_SUFFIXES:
            continue
        data = p.read_bytes()
        if b"\x00" in data[:4096]:
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        out.append(p)
    return out


def load_rules(path: Path | None) -> list[dict]:
    if path is None:
        return []
    rules = cc.load_json_file(path)
    if not isinstance(rules, list):
        raise cc.CliError(f"{path}: expected a list of rules")
    for r in rules:
        if not isinstance(r, dict) or not {"id", "find", "replace"} <= set(r):
            raise cc.CliError(f"{path}: every rule needs id, find and replace")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", str(r["id"])):
            raise cc.CliError(f"{path}: rule id must be short and plain: {r['id']!r}")
        try:
            r["_rx"] = re.compile(r["find"])
        except re.error as exc:
            raise cc.CliError(f"{path}: rule {r['id']}: bad regex ({exc})") from exc
    return rules


def find_sites(folder: Path, rules: list[dict]) -> list[Site]:
    sites: list[Site] = []
    for path in source_files(folder):
        rel = path.relative_to(folder).as_posix()
        is_py = path.suffix == ".py"
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or COMMENT.match(line):
                continue
            for name, rx, repl in OPS:
                for m in rx.finditer(line):
                    sites.append(Site(name, rel, n, m.start(), m.end(), repl(m)))
            stripped = line.strip()
            if GUARD_WORDS.search(line) and not stripped.endswith((":", "{", "(", "[", ",", "\\")) \
                    and not stripped.startswith(("def ", "class ", "import ", "from ", "return", "}", ")")):
                indent = line[: len(line) - len(line.lstrip())]
                sites.append(Site("drop-guard", rel, n, 0, len(line), indent + ("pass" if is_py else ""), True))
            for r in rules:
                if not fnmatch.fnmatch(rel, r.get("file", "*")) and not fnmatch.fnmatch(path.name, r.get("file", "*")):
                    continue
                for m in r["_rx"].finditer(line):
                    sites.append(Site(f"rule-{r['id']}", rel, n, m.start(), m.end(), m.expand(r["replace"])))
    return sites


def choose(sites: list[Site], max_n: int, seed: int) -> list[Site]:
    """Deterministic sample: rule sites first (they were written on purpose), then by hash."""
    rank = lambda s: (not s.operator.startswith("rule-"),
                      hashlib.sha256(f"{seed}:{s.key}".encode()).hexdigest())
    return sorted(sites, key=rank)[:max_n]


def apply(folder: Path, dest: Path, site: Site) -> str:
    """Copy folder to dest with the one edit applied; return a unified diff of the edit."""
    shutil.copytree(folder, dest, ignore=shutil.ignore_patterns(".git"))
    target = dest / site.file
    text = target.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    old = lines[site.line - 1]
    body, nl = (old[:-1], "\n") if old.endswith("\n") else (old, "")
    new = (site.replacement if site.whole_line else body[: site.start] + site.replacement + body[site.end:]) + nl
    lines[site.line - 1] = new
    target.write_text("".join(lines), encoding="utf-8")
    return "".join(difflib.unified_diff([old], [new], f"a/{site.file}", f"b/{site.file}", n=0))


# ------------------------------------------------------------------ serving and probing

def svc(*args: str, timeout: float = 900) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HERE / "svc.py"), *args], capture_output=True, text=True,
                          timeout=timeout)


def serve(folder: Path, port: int, state: Path) -> tuple[str, str] | None:
    p = svc("up", "--dir", str(folder), "--port", str(port), "--use-cache", "--state-dir", str(state))
    if p.returncode != 0:
        svc("down", "--port", str(port), "--state-dir", str(state), "--rmi")
        return None
    vals = dict(line.split("=", 1) for line in p.stdout.splitlines() if re.match(r"^(url|reset)=", line))
    return vals.get("url", ""), vals.get("reset", "")


def probe(probes: Path, url: str, reset: str, id_list: Path | None) -> tuple[set[str], set[str]]:
    cmd = [sys.executable, str(HERE / "probe_runner.py"), "run", "--probes", str(probes), "--url", url]
    if reset:
        cmd += ["--reset", reset]
    if id_list:
        cmd += ["--list", str(id_list)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if p.returncode not in (0, 1):
        raise cc.CliError(f"probe runner failed: {p.stdout.splitlines()[:1]}")
    failed = {line.split(" | ", 1)[0].strip() for line in p.stdout.splitlines()[1:] if " | " in line}
    ran = set(probe_runner.read_id_list(id_list)) if id_list else set(probe_runner.discover(probes))
    return ran - failed, failed


def run(args) -> int:
    folder = args.folder.resolve()
    sites = choose(find_sites(folder, load_rules(args.rules)), args.max, args.seed)
    if not sites:
        raise cc.CliError("no mutation sites found")
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise cc.CliError(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    state = out / "logs"

    base = serve(folder, args.port, state)
    if base is None:
        cc.summary("MUTATE FAIL baseline folder did not build or start")
        return cc.EXIT_FAIL
    try:
        passed, _ = probe(args.probes, base[0], base[1], args.list)
    finally:
        svc("down", "--port", str(args.port), "--state-dir", str(state), "--rmi")
    if not passed:
        cc.summary("MUTATE FAIL no probe passes on the unmutated folder")
        return cc.EXIT_FAIL
    live = out / "baseline-pass.list"
    live.write_text("".join(f"{i}\n" for i in sorted(passed)))

    results = []
    for i, site in enumerate(sites, 1):
        mid = f"mut-{i:03d}"
        diff = apply(folder, out / mid, site)
        served = serve(out / mid, args.port, state)
        if served is None:
            results.append((mid, site, "stillborn", [], diff))
            continue
        try:
            _, failed = probe(args.probes, served[0], served[1], live)
        finally:
            svc("down", "--port", str(args.port), "--state-dir", str(state), "--rmi")
        results.append((mid, site, "killed" if failed else "survived", sorted(failed), diff))
        if not args.keep:
            shutil.rmtree(out / mid)

    counted = [r for r in results if r[2] != "stillborn"]
    killed = sum(r[2] == "killed" for r in counted)
    rate = f"{killed}/{len(counted)}" + (f" ({100 * killed / len(counted):.0f}%)" if counted else "")
    stillborn = len(results) - len(counted)
    cc.summary(f"MUTATE OK kill_rate={rate.replace(' ', '')} survived={len(counted) - killed} "
               f"stillborn={stillborn} baseline_pass={len(passed)} sites={len(sites)}")
    for mid, site, status, failed, _ in results:
        print(f"{mid} | {status} | {site.operator} | {site.file}:{site.line}"
              + (f" | killed by {len(failed)}" if failed else ""))
    report = [f"# Mutation report", "", f"Kill rate {rate}; {stillborn} stillborn; "
              f"{len(passed)} baseline-passing probes; seed {args.seed}.", "",
              "| Mutant | Result | Operator | Site | Killing probes |", "|---|---|---|---|---|"]
    report += [f"| {mid} | {status} | {site.operator} | {site.file}:{site.line} | {', '.join(failed) or '-'} |"
               for mid, site, status, failed, _ in results]
    report += ["", "## Survivors (review: a gap, or an equivalent mutant)", ""]
    for mid, site, status, _, diff in results:
        if status == "survived":
            report += [f"### {mid}", "", "```diff", diff.rstrip("\n"), "```", ""]
    (out / "report.md").write_text("\n".join(report) + "\n")
    (out / "results.json").write_text(json.dumps(
        [{"id": mid, "status": status, "operator": site.operator, "file": site.file, "line": site.line,
          "killed_by": failed} for mid, site, status, failed, _ in results], indent=2) + "\n")
    print(f"report: {out / 'report.md'}")
    return cc.EXIT_OK


def plan(args) -> int:
    folder = args.folder.resolve()
    all_sites = find_sites(folder, load_rules(args.rules))
    chosen = choose(all_sites, args.max, args.seed)
    cc.summary(f"MUTATE PLAN sites={len(all_sites)} chosen={len(chosen)} seed={args.seed}")
    for i, s in enumerate(chosen, 1):
        print(f"mut-{i:03d} | {s.operator} | {s.file}:{s.line}")
    return cc.EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="mutate.py", description="Post-run mutation testing of an accepted folder.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        sp = sub.add_parser(name)
        sp.add_argument("--folder", required=True, type=Path)
        sp.add_argument("--rules", type=Path)
        sp.add_argument("--max", type=int, default=20)
        sp.add_argument("--seed", type=int, default=1)
        if name == "run":
            sp.add_argument("--probes", required=True, type=Path)
            sp.add_argument("--list", type=Path)
            sp.add_argument("--port", type=int, default=18200)
            sp.add_argument("--out", required=True, type=Path)
            sp.add_argument("--keep", action="store_true", help="keep mutant copies on disk")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        raise cc.CliError(f"{args.folder} is not a directory")
    if args.max < 1:
        raise cc.CliError("--max must be at least 1")
    return plan(args) if args.cmd == "plan" else run(args)


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
