#!/usr/bin/env python3
"""envelope.py: sealed split, commit-reveal hash, one-time open (spec §6–§7, AM-11, AM-12).

    envelope.py split  --probes ./probes --milestone N --ratio 0.30 [--state ./envelope]
    envelope.py commit --probes ./probes --milestone N [--state ./envelope]
    envelope.py open   --probes ./probes --milestone N --expect <sha256> --url <base>
                       [--reset <addr>] [--runner "<cmd with {url} {list} {reset}>"]
                       [--working-pass x/y] [--state ./envelope]
    envelope.py verify --probes ./probes --milestone N --expect <sha256> [--state ./envelope]

State directory (in the Examiner's workspace, committed to the probe repo):
    mN.working  mN.sealed   probe ids, one per line, sorted
    mN.split                JSON: the ratio and seed used by split
    mN.commit               JSON: milestone, ratio, seed, sha256, counts
    mN.opened               created when the sealed set is opened; blocks a second open

split   assigns every probe not yet assigned to an earlier milestone. A probe is
        sealed when it is among the first k ids ordered by
        sha256("<seed>:<id>"), with k = round(ratio * n), clamped to 1..n-1 when n >= 2.
        The seed is the milestone number, never a choice. commit, verify and open
        re-derive the split from the two lists and refuse a hand-edited one, so anyone
        can check the choice from the posted ratio and ids. Re-splitting is allowed
        only until the commit exists.
        Helper files under --probes (fixtures, shared modules: anything without a probe
        header that is not hidden, cached or a .md note) that exist at commit time are
        hashed too and must not change until the set is opened. A helper added after the
        commit is refused unless it sits in a later milestone's folder, m<k>/.
commit  prints the summary, then the exact [SEALED-HASH] line to post. It refuses to
        run twice for the same milestone.
open    recomputes the hash from the files, compares it with --expect and with the
        stored commit, writes mN.opened BEFORE running anything (so a crash still
        counts as the one open), runs the sealed set, and prints the [SEALED-OPEN] line.
verify  recomputes and compares. Used after the run on examiner-evidence/.

Exit codes: 0 ok, 1 refused (tamper, mismatch, double open, recommit), 3 usage/IO error.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

import cleanroom_common as cc
import probe_runner

_LIST_FILE = re.compile(r"^m(\d+)\.(working|sealed)$")


# ---------------------------------------------------------------------- state


def _p(state: Path, m: int, kind: str) -> Path:
    return state / f"m{m}.{kind}"


def _write_list(path: Path, ids: list[str]) -> None:
    path.write_text("".join(f"{i}\n" for i in sorted(ids, key=lambda s: s.encode("ascii"))))


def _assigned(state: Path, exclude_milestone: int) -> set[str]:
    out: set[str] = set()
    if not state.is_dir():
        return out
    for f in state.iterdir():
        m = _LIST_FILE.match(f.name)
        if m and int(m.group(1)) != exclude_milestone:
            out.update(probe_runner.read_id_list(f))
    return out


def sealed_choice(ids: list[str], ratio: float, seed: int) -> set[str]:
    n = len(ids)
    k = int(ratio * n + 0.5)
    if n >= 2:
        k = min(max(k, 1), n - 1)
    else:
        k = 0
    order = sorted(ids, key=lambda i: hashlib.sha256(f"{seed}:{i}".encode()).hexdigest())
    return set(order[:k])


def _sealed_entries(probes: Path, state: Path, m: int, ratio: float, seed: int) -> list[tuple[str, bytes]]:
    sealed_path = _p(state, m, "sealed")
    if not sealed_path.is_file():
        raise cc.CliError(f"no sealed list for milestone {m}; run split first")
    sealed = probe_runner.read_id_list(sealed_path)
    working = probe_runner.read_id_list(_p(state, m, "working"))
    if set(sealed) != sealed_choice(sorted(set(sealed) | set(working)), ratio, seed):
        raise _Refused("the sealed list is not the one the split rule gives for these probes")
    catalog = probe_runner.discover(probes)
    entries = []
    for pid in sealed:
        if pid not in catalog:
            raise _Refused(f"sealed probe {pid} is missing from the probe directory")
        entries.append((pid, catalog[pid].path.read_bytes()))
    return entries


def _is_helper(rel: Path) -> bool:
    """Code and data a probe can use. Hidden files, caches and notes (.md) are not helpers:
    the suite index and editor droppings may change after a commit without effect."""
    if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
        return False
    return rel.suffix not in (".pyc", ".md")


def helper_files(probes: Path) -> dict[str, str]:
    """sha256 of every helper under probes/: files a probe can use that are not probes."""
    probe_paths = {p.path.resolve() for p in probe_runner.discover(probes).values()}
    out = {}
    for f in sorted(probes.rglob("*")):
        rel = f.relative_to(probes)
        if not f.is_file() or f.resolve() in probe_paths or not _is_helper(rel):
            continue
        out[rel.as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def _helpers_now(probes: Path, recorded: dict[str, str], milestone: int) -> dict[str, str]:
    now = {}
    for rel in recorded:
        f = probes / rel
        if not f.is_file():
            raise _Refused(f"helper file {rel} was removed after the commit")
        now[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    # A helper that appeared after the commit could change what a sealed probe does. Probes are
    # not helpers, and a later milestone's helpers live in its own folder (m<k>/, k > milestone),
    # which no earlier sealed probe can have used.
    def later(rel: str) -> bool:
        m = re.fullmatch(r"m(\d+)", rel.split("/", 1)[0])
        return bool(m) and "/" in rel and int(m.group(1)) > milestone

    added = sorted(r for r in set(helper_files(probes)) - set(recorded) if not later(r))
    if added:
        raise _Refused(f"helper file {added[0]} was added after the commit; a later milestone's "
                       "helpers go in its own folder, m<k>/")
    return now


class _Refused(Exception):
    pass


def _load_commit(state: Path, m: int) -> dict:
    path = _p(state, m, "commit")
    if not path.is_file():
        raise cc.CliError(f"no commit for milestone {m}")
    return cc.load_json_file(path)


# ------------------------------------------------------------------- commands


def cmd_split(args) -> int:
    m, state = args.milestone, args.state
    seed = m  # fixed by protocol (the dispatch says so): the Examiner never picks it
    cc.format_ratio(args.ratio)
    if _p(state, m, "commit").exists():
        cc.summary(f"ENVELOPE REFUSED milestone={m} already committed; the split is final")
        return cc.EXIT_FAIL
    taken = _assigned(state, exclude_milestone=m)
    candidates = sorted(set(probe_runner.discover(args.probes)) - taken)
    if not candidates:
        raise cc.CliError("no unassigned probes to split")
    sealed = sealed_choice(candidates, args.ratio, seed)
    working = [i for i in candidates if i not in sealed]
    state.mkdir(parents=True, exist_ok=True)
    _write_list(_p(state, m, "working"), working)
    _write_list(_p(state, m, "sealed"), list(sealed))
    _p(state, m, "split").write_text(json.dumps({"ratio": cc.format_ratio(args.ratio), "seed": seed}) + "\n")
    cc.summary(f"ENVELOPE SPLIT milestone={m} working={len(working)} sealed={len(sealed)} "
               f"ratio={cc.format_ratio(args.ratio)} seed={seed}")
    return cc.EXIT_OK


def cmd_commit(args) -> int:
    m, state = args.milestone, args.state
    if _p(state, m, "commit").exists():
        cc.summary(f"ENVELOPE REFUSED milestone={m} already committed")
        return cc.EXIT_FAIL
    split_path = _p(state, m, "split")
    if not split_path.is_file():
        raise cc.CliError(f"no split for milestone {m}; run split first")
    # Ratio and seed come from the split that produced the lists, never from flags.
    split = cc.load_json_file(split_path)
    ratio, seed = float(split["ratio"]), int(split["seed"])
    if seed != m:
        cc.summary(f"ENVELOPE REFUSED milestone={m} split seed {seed} is not the milestone number")
        return cc.EXIT_FAIL
    try:
        entries = _sealed_entries(args.probes, state, m, ratio, seed)
    except _Refused as exc:
        cc.summary(f"ENVELOPE REFUSED milestone={m} {exc}")
        return cc.EXIT_FAIL
    helpers = helper_files(args.probes)
    working_count = len(probe_runner.read_id_list(_p(state, m, "working")))
    digest = cc.sealed_commit_hash(m, ratio, seed, entries, helpers)
    record = {"milestone": m, "ratio": cc.format_ratio(ratio), "seed": seed, "sha256": digest,
              "count": len(entries), "working_count": working_count, "helpers": helpers,
              "format": cc.FORMAT_VERSION, "committed_at": int(time.time())}
    _p(state, m, "commit").write_text(json.dumps(record, indent=2) + "\n")
    cc.summary(f"ENVELOPE COMMIT milestone={m} sha256={digest} count={len(entries)}")
    print(f"[SEALED-HASH] milestone={m}  sha256={digest}  count={len(entries)}  "
          f"working_count={working_count}  ratio={cc.format_ratio(ratio)}  seed={seed}")
    return cc.EXIT_OK


def _recompute(args) -> tuple[str, dict]:
    try:
        return _recompute_inner(args)
    except _Refused:
        raise
    except cc.CliError as exc:
        # after a commit, probe files that no longer parse are a change to the sealed set
        if _p(args.state, args.milestone, "commit").exists():
            raise _Refused(str(exc)) from exc
        raise


def _recompute_inner(args) -> tuple[str, dict]:
    commit = _load_commit(args.state, args.milestone)
    ratio, seed = float(commit["ratio"]), int(commit["seed"])
    if seed != args.milestone:
        raise _Refused(f"commit seed {seed} is not the milestone number")
    entries = _sealed_entries(args.probes, args.state, args.milestone, ratio, seed)
    helpers = _helpers_now(args.probes, commit.get("helpers", {}), args.milestone)
    digest = cc.sealed_commit_hash(args.milestone, ratio, seed, entries, helpers)
    return digest, commit


def cmd_verify(args) -> int:
    try:
        digest, commit = _recompute(args)
    except _Refused as exc:
        cc.summary(f"ENVELOPE VERIFY FAIL milestone={args.milestone} {exc}")
        return cc.EXIT_FAIL
    ok = digest == args.expect == commit["sha256"]
    cc.summary(f"ENVELOPE VERIFY {'OK' if ok else 'FAIL'} milestone={args.milestone} "
               f"computed={digest} expected={args.expect}")
    return cc.EXIT_OK if ok else cc.EXIT_FAIL


def cmd_open(args) -> int:
    m, state = args.milestone, args.state
    if _p(state, m, "opened").exists():
        cc.summary(f"ENVELOPE REFUSED milestone={m} sealed set already opened")
        return cc.EXIT_FAIL
    try:
        digest, commit = _recompute(args)
    except _Refused as exc:
        cc.summary(f"ENVELOPE REFUSED milestone={m} TAMPERED {exc}")
        return cc.EXIT_FAIL
    if digest != args.expect or digest != commit["sha256"]:
        cc.summary(f"ENVELOPE REFUSED milestone={m} TAMPERED computed={digest} expected={args.expect}")
        return cc.EXIT_FAIL

    # One-time: the marker is written before anything runs.
    _p(state, m, "opened").write_text(json.dumps({"sha256": digest, "opened_at": int(time.time())}) + "\n")
    sealed_list = _p(state, m, "sealed")
    if args.runner:
        cmd = args.runner.format(url=args.url, list=str(sealed_list), reset=args.reset or "",
                                 probes=str(args.probes))
        proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True)
        out = proc.stdout
        match = re.search(r"pass=(\d+)/(\d+)", out)
        if not match:
            cc.summary(f"ENVELOPE OPEN milestone={m} verified=yes runner produced no pass=x/y line")
            return cc.EXIT_FAIL
        sealed_pass = f"{match.group(1)}/{match.group(2)}"
        details = [ln for ln in out.splitlines()[1:] if ln.strip()]
    else:
        ids = probe_runner.read_id_list(sealed_list)
        results = probe_runner.run(args.probes, args.url, args.reset or None, ids, None, args.timeout)
        sealed_pass, _ = probe_runner.format_counts(results)
        details = [f"{r.probe.pid} | {r.probe.requirement} | {r.probe.pclass} | {r.sentence}"
                   for r in results if not r.passed]
    working = f"  working_pass={args.working_pass}" if args.working_pass else ""
    cc.summary(f"ENVELOPE OPEN milestone={m} verified=yes sealed_pass={sealed_pass}")
    print(f"[SEALED-OPEN] milestone={m}  sha256={digest}  verified=yes  sealed_pass={sealed_pass}{working}")
    for d in details:
        print(d)
    return cc.EXIT_OK


# ------------------------------------------------------------------------ CLI


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="envelope.py", description="Sealed probe sets with commit-reveal.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--probes", required=True, type=Path)
        sp.add_argument("--milestone", required=True, type=int)
        sp.add_argument("--state", type=Path, default=Path("envelope"))

    sp = sub.add_parser("split")
    common(sp)
    sp.add_argument("--ratio", required=True, type=float)
    cm = sub.add_parser("commit")
    common(cm)
    op = sub.add_parser("open")
    common(op)
    op.add_argument("--expect", required=True)
    op.add_argument("--url", required=True)
    op.add_argument("--reset", default="")
    op.add_argument("--runner", help='command template; placeholders {url} {list} {reset} {probes}')
    op.add_argument("--working-pass", help="the latest working-set count, x/y, for the report line")
    op.add_argument("--timeout", type=float, default=30.0)
    vf = sub.add_parser("verify")
    common(vf)
    vf.add_argument("--expect", required=True)
    args = parser.parse_args(argv)

    if args.milestone < 1:
        raise cc.CliError("--milestone must be >= 1")
    if args.cmd in ("open", "verify") and not re.fullmatch(r"[0-9a-f]{64}", args.expect):
        raise cc.CliError("--expect must be a 64-character lower-case hex sha256")
    return {"split": cmd_split, "commit": cmd_commit, "open": cmd_open, "verify": cmd_verify}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
