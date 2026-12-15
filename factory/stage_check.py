#!/usr/bin/env python3
"""stage_check.py: run the event's supplied checks for one milestone folder, results only.

    stage_check.py --stage N [--final] [--kit DIR] [--python PY] [--repo DIR] [--track NAME]
                   [--checks-dir DIR]

The event ships a check command (`python -m harness run`). Its logs quote test code and the
product's own output, so the Examiner, who knows the product only through its addresses,
must not read them. This wrapper runs the command for the Examiner, keeps the whole run in
the checks directory (readable by the Foreman, walled off from the Examiner), and prints
only results. It checks the committed tree at HEAD, exported beside the run, never the
working tree:

    STAGE CHECK stage=2 claimed=yes highest=2 mode=host run=s2-20261215T010203Z
      suite 1: pass  rate=100% files=1/1
      suite 2: pass  rate=67% files=2/3
      next suite: fail (expected: a folder must not pass the next milestone's suite)

No log line, test name, file path of the product or output of the product is printed.
Defaults come from the environment the command card sets: CLEANROOM_KIT,
CLEANROOM_KIT_PYTHON, CLEANROOM_RESULT_REPO, CLEANROOM_TRACK, CLEANROOM_CHECKS_DIR.

--final runs in the event's isolated mode (no network, limited CPU and memory), which is how
the folder is judged. Without it the faster host mode is used.

Exit codes: 0 the folder claims its milestone, 1 it does not (or the run could not finish),
3 usage/IO error.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cleanroom_common as cc

ENV = {"kit": "CLEANROOM_KIT", "python": "CLEANROOM_KIT_PYTHON", "repo": "CLEANROOM_RESULT_REPO",
       "track": "CLEANROOM_TRACK", "checks_dir": "CLEANROOM_CHECKS_DIR"}
TIMEOUT_S = 3 * 3600


def _rate(counts: dict | None) -> tuple[float, int, int]:
    """(weighted file pass rate, files fully passing, files) as the event's report defines it."""
    files = [f for f in ((counts or {}).get("files") or {}).values() if f.get("total")]
    weight = sum(f.get("weight", 1) for f in files)
    rate = sum(f.get("weight", 1) * f["passed"] / f["total"] for f in files) / weight if weight else 0.0
    return rate, sum(f["passed"] == f["total"] for f in files), len(files)


def summarise(report: dict, stage: int, mode: str, run_id: str) -> tuple[bool, list[str]]:
    """(claimed, lines) from the event's report.json. Only statuses and counts are read."""
    claimed = report.get("claimed_stage") in (stage, str(stage))
    lines = [f"STAGE CHECK stage={stage} claimed={'yes' if claimed else 'no'} "
             f"highest={report.get('highest_contiguous', '?')} mode={mode} run={run_id}"]
    statuses = report.get("stages") or {}
    checks = report.get("checks") or {}
    for key in sorted(statuses, key=lambda k: int(k)):
        n = int(key)
        status = statuses[key] if statuses[key] in ("pass", "fail", "error", "skip") else "other"
        if n > stage:
            lines.append(f"  next suite: {status} (expected: a folder must not pass the next "
                         f"milestone's suite)")
            continue
        rate, full, total = _rate(checks.get(key) or checks.get(n))
        lines.append(f"  suite {n}: {status}  rate={rate:.0%} files={full}/{total}")
    if report.get("overshoot"):
        lines.append("  overshoot: this folder also passes the next milestone's suite, so it claims "
                     "nothing")
    return claimed, lines


def _committed(repo: Path, folder: str) -> bool:
    with cc.repo_mirror(repo) as mirror:
        return cc.mirror_git(mirror, "cat-file", "-e", f"HEAD:{folder}").returncode == 0


def _export_head(repo: Path, dest: Path) -> str:
    """Write the committed tree at HEAD to dest; return the commit id (kept out of stdout).
    Reads a private mirror, so nothing in the Builder's git config runs here."""
    with cc.repo_mirror(repo) as mirror:
        head = cc.mirror_git(mirror, "rev-parse", "--verify", "HEAD")
        if head.returncode:
            raise cc.CliError("the result repository has no commit to check")
        tar = cc.mirror_git(mirror, "archive", "--format=tar", "HEAD", text=False)
        if tar.returncode:
            raise cc.CliError("could not export the committed tree")
    dest.mkdir(parents=True)
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar.stdout, check=True)
    return head.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    p = cc.Parser(description="Run the event's checks for one milestone folder; print results only.")
    p.add_argument("--stage", type=int, required=True, choices=range(1, 10), metavar="N")
    p.add_argument("--final", action="store_true", help="isolated mode, as judged")
    for name, var in ENV.items():
        p.add_argument("--" + name.replace("_", "-"), default=os.environ.get(var), help=f"default ${var}")
    args = p.parse_args(argv)
    missing = [f"--{n.replace('_', '-')} (${v})" for n, v in ENV.items() if not getattr(args, n)]
    if missing:
        raise cc.CliError("not configured: " + ", ".join(missing))
    kit, repo, checks = Path(args.kit), Path(args.repo), Path(args.checks_dir)
    if not (kit / "harness").is_dir():
        raise cc.CliError("the kit has no harness/ folder")
    if not (repo / f"stage-{args.stage}").is_dir() and not _committed(repo, f"stage-{args.stage}"):
        cc.summary(f"STAGE CHECK stage={args.stage} claimed=no reason=folder-missing")
        return cc.EXIT_FAIL
    mode = "isolated" if args.final else "host"
    run_id = f"s{args.stage}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    out = checks / run_id
    if out.exists():
        raise cc.CliError("a run with this id already exists; wait a second and retry")
    checks.mkdir(parents=True, exist_ok=True)
    # Check what was committed, not the Builder's working tree: export HEAD beside the run.
    export = checks / f"{run_id}.repo"
    head = _export_head(repo, export)
    cmd = [args.python, "-m", "harness", "run", "--track", args.track, "--repo", str(export),
           "--stage", str(args.stage), "--mode", mode, "--out", str(out)]
    try:
        # the checker runs the Builder's code: it never inherits the factory keys
        proc = subprocess.run(cmd, cwd=kit, capture_output=True, text=True, timeout=TIMEOUT_S,
                              env=cc.scrubbed_env())
        console, code = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        console, code = f"{exc.stdout or ''}{exc.stderr or ''}\ntimed out after {TIMEOUT_S}s\n", -1
    out.mkdir(parents=True, exist_ok=True)
    (out / "console.log").write_text(f"checked commit {head}\n" + str(console))
    try:
        report = json.loads((out / "report.json").read_text())
    except (OSError, ValueError):
        cc.summary(f"STAGE CHECK stage={args.stage} claimed=no mode={mode} run={run_id} "
                   f"reason=no-report exit={code}")
        print("  the build, start or run did not finish; the Foreman has the run's logs")
        return cc.EXIT_FAIL
    claimed, lines = summarise(report, args.stage, mode, run_id)
    cc.summary(lines[0])
    for line in lines[1:]:
        print(line)
    return cc.EXIT_OK if claimed else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
