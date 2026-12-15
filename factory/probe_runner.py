#!/usr/bin/env python3
"""probe_runner.py: the Examiner's generic probe runner (spec §8, probe guide).

    probe_runner.py run --probes ./probes --url http://host:port \
        [--reset http://host:port/<token>/reset] [--list ids.list] [--milestone N] [--timeout 30]

A probe is one file with the probe-guide header. Files ending in .py run with
this interpreter; other files must be executable. A probe gets its environment from:
    CLEANROOM_URL     the product's base address
    CLEANROOM_RESET   the reset address, or empty
and passes by exiting 0. On failure, its last line of standard output is the one
plain sentence the Examiner reports, so a probe must never print expected values.
Tracebacks are never quoted: a crash is reported by exception type only.

Before each probe, the runner calls the reset address if one was given.

Output: the summary line first, with counts overall and per milestone (AM-13):
    PROBES pass=7/9 by_milestone=1:4/5,2:3/4
followed by one line per failure:
    <probe id> | <requirement> | <class> | <sentence>[ (interpretation: ...)]

Exit codes: 0 every selected probe passed, 1 at least one failed, 3 usage/IO error.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cleanroom_common as cc

_MILESTONE = re.compile(r"^[A-Za-z]+-(\d+)-")


@dataclass
class Probe:
    pid: str
    path: Path
    requirement: str
    pclass: str
    interpretation: str

    @property
    def milestone(self) -> int:
        m = _MILESTONE.match(self.pid)
        return int(m.group(1)) if m else 0


@dataclass
class Result:
    probe: Probe
    passed: bool
    sentence: str


def discover(probes_dir: Path) -> dict[str, Probe]:
    out: dict[str, Probe] = {}
    for f in cc.iter_probe_files(probes_dir):
        text = f.read_bytes().decode("utf-8", errors="replace")
        try:
            h = cc.parse_probe_header(text)
        except cc.NoProbeHeader:
            continue  # helper modules, fixtures and data files carry no header
        except cc.CliError as exc:
            # an `id:` line in the wrong form is a probe with a typo, not a helper: never skip it
            raise cc.CliError(f"{f.relative_to(probes_dir)}: {exc}") from exc
        if h["id"] in out:
            raise cc.CliError(f"duplicate probe id {h['id']} in {f} and {out[h['id']].path}")
        out[h["id"]] = Probe(h["id"], f.resolve(), h.get("requirement", "?"), h.get("class", "?"),
                             h.get("interpretation", "none") or "none")
    return out


def read_id_list(path: Path) -> list[str]:
    ids = [ln.strip() for ln in cc.read_text(path).splitlines()]
    return [i for i in ids if i and not i.startswith("#")]


def reset(reset_url: str, timeout: float) -> None:
    req = urllib.request.Request(reset_url, data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status >= 300:
                raise cc.CliError(f"reset returned {resp.status}")
    except urllib.error.HTTPError as exc:
        raise cc.CliError(f"reset failed with {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise cc.CliError(f"reset address unreachable: {exc.reason}") from exc


def run_probe(p: Probe, url: str, reset_url: str, timeout: float) -> Result:
    if p.path.suffix == ".py":
        cmd = [sys.executable, str(p.path)]
    elif os.access(p.path, os.X_OK):
        cmd = [str(p.path)]
    else:
        return Result(p, False, "probe file is neither .py nor executable")
    env = dict(os.environ, CLEANROOM_URL=url, CLEANROOM_RESET=reset_url or "")
    env.pop("FP_SALT", None)
    env.pop("WARDEN_KEY", None)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                              cwd=p.path.parent)
    except subprocess.TimeoutExpired:
        return Result(p, False, f"probe timed out after {timeout:g} seconds")
    if proc.returncode == 0:
        return Result(p, True, "")
    return Result(p, False, failure_sentence(proc.stdout, proc.stderr, proc.returncode))


_EXC_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))\b")


def failure_sentence(stdout: str, stderr: str, code: int) -> str:
    """The one plain sentence for a failed probe.

    Only the probe's own last stdout line is used: the probe author wrote it to be
    safe to share. Tracebacks and stderr are never quoted, because an assertion
    message can contain expected values (Examiner mandate). A crash is reported by
    exception type only.
    """
    out = [ln.strip() for ln in stdout.splitlines() if ln.strip()]
    if out:
        return out[-1][:200]
    for ln in reversed([ln.strip() for ln in stderr.splitlines() if ln.strip()]):
        m = _EXC_LINE.match(ln)
        if m:
            return f"probe raised {m.group(1).rsplit('.', 1)[-1]}"
    return f"probe failed with exit code {code}"


def format_counts(results: list[Result]) -> tuple[str, str]:
    total = f"{sum(r.passed for r in results)}/{len(results)}"
    by: dict[int, list[bool]] = {}
    for r in results:
        by.setdefault(r.probe.milestone, []).append(r.passed)
    per = ",".join(f"{m}:{sum(v)}/{len(v)}" for m, v in sorted(by.items()))
    return total, per


def run(probes_dir: Path, url: str, reset_url: str | None, ids: list[str] | None,
        milestone: int | None, timeout: float) -> list[Result]:
    catalog = discover(probes_dir)
    if ids is not None:
        missing = [i for i in ids if i not in catalog]
        if missing:
            raise cc.CliError(f"probe ids not found: {', '.join(missing[:5])}")
        selected = [catalog[i] for i in ids]
    else:
        selected = sorted(catalog.values(), key=lambda p: p.pid)
    if milestone is not None:
        selected = [p for p in selected if p.milestone <= milestone]
    results = []
    for p in selected:
        if reset_url:
            reset(reset_url, timeout)
        results.append(run_probe(p, url, reset_url or "", timeout))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="probe_runner.py", description="Run black-box probes against an address.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--probes", required=True, type=Path)
    r.add_argument("--url", required=True)
    r.add_argument("--reset", default="")
    r.add_argument("--list", type=Path, help="file of probe ids to run (default: all)")
    r.add_argument("--milestone", type=int, help="only probes for this milestone and earlier")
    r.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)

    ids = read_id_list(args.list) if args.list else None
    results = run(args.probes, args.url, args.reset or None, ids, args.milestone, args.timeout)
    if not results:
        raise cc.CliError("no probes selected")
    total, per = format_counts(results)
    cc.summary(f"PROBES pass={total} by_milestone={per}")
    for res in results:
        if not res.passed:
            p = res.probe
            note = "" if p.interpretation.lower() == "none" else f" (interpretation: {p.interpretation})"
            print(f"{p.pid} | {p.requirement} | {p.pclass} | {res.sentence}{note}")
    return cc.EXIT_OK if all(r.passed for r in results) else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
