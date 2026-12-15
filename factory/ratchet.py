#!/usr/bin/env python3
"""ratchet.py: folder freeze, structural re-check, and count thresholds (spec §7, AM-13).

    ratchet.py check  --repo <repo> --upto N [--ref HEAD] [--frozen frozen.json]
                      [--counts "1:9/10,2:8/9"] [--bar 0.90] [--earlier 0.50]
                      [--recheck "N+1:x/y"]
    ratchet.py freeze --repo <repo> --folder stage-N [--ref HEAD] [--frozen frozen.json]

Everything is read from the committed tree at --ref (default HEAD), never from the
working tree, so what is checked is what the judges clone.

check, structural (always):
  * stage-1 .. stage-N exist, each with a Dockerfile and RUN.md at its root;
  * no symlinks, no submodules, no nested .git anywhere in a stage folder;
  * every folder in frozen.json still has its recorded tree hash;
  * diff stats stage-(k-1) -> stage-k (informational).
check, counts (when --counts is given; from the Examiner's FINDINGS line):
  * milestone N meets --bar; every earlier milestone meets --earlier (the previous
    edition's "at least half of each suite").
check, claims-nothing (when --recheck is given, AM-13): the previous frozen folder
  passing the next milestone's working set in full is reported as a WARNING. It does
  not change the exit code, because a frozen folder is never thawed; the Foreman
  records it as a gap.

freeze records the folder's tree hash. Re-freezing with the same hash is a no-op;
a different hash is refused.

Exit codes: 0 pass, 1 fail, 3 usage/IO error.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from pathlib import Path

import cleanroom_common as cc

_COUNT = re.compile(r"^(\d+):(\d+)/(\d+)$")
STAGE = "stage-{}"


def git(repo: Path, *args: str, check: bool = True) -> str:
    """git on a mirror from cc.repo_mirror, never on the Builder's own repository."""
    p = cc.mirror_git(repo, *args)
    if check and p.returncode != 0:
        raise cc.CliError(f"git {' '.join(args[:2])} failed: {p.stderr.strip()[:200]}")
    return p.stdout


def tree_hash(repo: Path, ref: str, folder: str) -> str | None:
    p = cc.mirror_git(repo, "rev-parse", "--verify", "--quiet", f"{ref}:{folder}")
    return p.stdout.strip() or None


def structural_problems(repo: Path, ref: str, folder: str) -> list[str]:
    problems = []
    listing = git(repo, "ls-tree", "-r", "--full-tree", ref, "--", folder)
    names = set()
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        mode = meta.split()[0]
        names.add(path)
        if mode == "120000":
            problems.append(f"{folder}: symlink {path}")
        elif mode == "160000":
            problems.append(f"{folder}: submodule {path}")
        if "/.git/" in f"/{path}/" or path.endswith("/.git"):
            problems.append(f"{folder}: nested .git at {path}")
    for required in ("Dockerfile", "RUN.md"):
        if f"{folder}/{required}" not in names:
            problems.append(f"{folder}: missing {required}")
    return problems


def diff_stat(repo: Path, a: str, b: str) -> str:
    out = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--shortstat", a, b, check=False).strip()
    return out or "no changes"


def parse_counts(text: str) -> dict[int, tuple[int, int]]:
    out: dict[int, tuple[int, int]] = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        m = _COUNT.match(part)
        if not m:
            raise cc.CliError(f"bad count {part!r}; expected milestone:passed/total")
        k, x, y = (int(g) for g in m.groups())
        if y == 0 or x > y:
            raise cc.CliError(f"bad count {part!r}")
        out[k] = (x, y)
    return out


def load_frozen(path: Path) -> dict:
    return cc.load_json_file(path) if path.is_file() else {}


def dirty_files(worktree: Path, mirror: Path, ref: str, folder: str) -> list[str]:
    """Tracked files under folder whose bytes differ from the commit, found without running git
    in the Builder's worktree (its config could name filters or a monitor that run code)."""
    listing = git(mirror, "ls-tree", "-r", "--full-tree", ref, "--", folder)
    out = []
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind != "blob":
            continue
        data = _worktree_bytes(worktree, path, symlink=(mode == "120000"))
        if data is None or cc.git_blob_id(data) != blob:
            out.append(path)
    return out


MAX_FILE = 64 * 1024 * 1024


def _worktree_bytes(worktree: Path, rel: str, symlink: bool) -> bytes | None:
    """The bytes git would hash for rel, read without following a link out of the worktree,
    without blocking on a FIFO and without reading a device. None: changed, or not a plain file."""
    parts = rel.split("/")
    for i in range(1, len(parts)):       # a folder on the way swapped for a link leads elsewhere
        if (worktree.joinpath(*parts[:i])).is_symlink():
            return None
    f = worktree.joinpath(*parts)
    try:
        st = os.lstat(f)
        if stat.S_ISLNK(st.st_mode):
            return os.readlink(f).encode() if symlink else None
        if symlink or not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE:
            return None
        fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            chunks, size = [], 0
            while chunk := os.read(fd, 1 << 20):
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_FILE:
                    return None
            return b"".join(chunks)
        finally:
            os.close(fd)
    except OSError:
        return None


def cmd_check(args) -> int:
    with cc.repo_mirror(args.repo) as mirror:
        return _check(args, mirror)


def _check(args, repo: Path) -> int:
    ref, n = args.ref, args.upto
    if n < 1:
        raise cc.CliError("--upto must be >= 1")
    git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    problems: list[str] = []
    notes: list[str] = []
    frozen = load_frozen(args.frozen)

    for k in range(1, n + 1):
        folder = STAGE.format(k)
        th = tree_hash(repo, ref, folder)
        if th is None:
            problems.append(f"{folder}: missing at {ref}")
            continue
        problems += structural_problems(repo, ref, folder)
        if folder in frozen and frozen[folder]["tree"] != th:
            problems.append(f"{folder}: changed after freeze (tree {th[:12]} != {frozen[folder]['tree'][:12]})")
        if k > 1 and tree_hash(repo, ref, STAGE.format(k - 1)):
            notes.append(f"diff {STAGE.format(k - 1)} -> {folder}: "
                         f"{diff_stat(repo, f'{ref}:{STAGE.format(k - 1)}', f'{ref}:{folder}')}")
    # Folders beyond N must not exist yet (they would be graded and may claim nothing).
    extra = tree_hash(repo, ref, STAGE.format(n + 1))
    if extra:
        notes.append(f"{STAGE.format(n + 1)} exists already (only up to {n} is being claimed)")

    counts_note = "counts=not-provided"
    if args.counts:
        counts = parse_counts(args.counts)
        for k in range(1, n + 1):
            if k not in counts:
                problems.append(f"counts: milestone {k} missing")
                continue
            x, y = counts[k]
            need = args.bar if k == n else args.earlier
            if x / y < need:
                problems.append(f"counts: milestone {k} {x}/{y} below {need:.0%}")
        counts_note = "counts=" + ",".join(f"{k}:{x}/{y}" for k, (x, y) in sorted(counts.items()))

    warnings = []
    if args.recheck:
        for k, (x, y) in parse_counts(args.recheck).items():
            if x == y:
                warnings.append(f"WARNING claims-nothing risk: {STAGE.format(k - 1)} passes milestone {k} "
                                f"working set in full ({x}/{y})")

    verdict = "PASS" if not problems else "FAIL"
    cc.summary(f"RATCHET {verdict} upto={n} ref={ref} problems={len(problems)} {counts_note}"
               f"{' warnings=' + str(len(warnings)) if warnings else ''}")
    for line in problems + warnings + notes:
        print(line)
    return cc.EXIT_OK if not problems else cc.EXIT_FAIL


def cmd_freeze(args) -> int:
    if not re.fullmatch(r"stage-\d+", args.folder):
        raise cc.CliError("--folder must look like stage-N")
    with cc.repo_mirror(args.repo) as mirror:
        return _freeze(args, mirror)


def _freeze(args, repo: Path) -> int:
    ref, folder = args.ref, args.folder
    th = tree_hash(repo, ref, folder)
    if th is None:
        raise cc.CliError(f"{folder} not found at {ref}")
    problems = structural_problems(repo, ref, folder)
    if problems:
        cc.summary(f"RATCHET FREEZE REFUSED {folder} {problems[0]}")
        return cc.EXIT_FAIL
    dirty = dirty_files(Path(args.repo), repo, ref, folder) if ref == "HEAD" else []
    frozen = load_frozen(args.frozen)
    if folder in frozen:
        if frozen[folder]["tree"] == th:
            cc.summary(f"RATCHET FREEZE OK {folder} tree={th[:12]} (already frozen)")
            return cc.EXIT_OK
        cc.summary(f"RATCHET FREEZE REFUSED {folder} already frozen at a different tree")
        return cc.EXIT_FAIL
    commit = git(repo, "rev-parse", f"{ref}^{{commit}}").strip()
    frozen[folder] = {"tree": th, "commit": commit, "frozen_at": int(time.time())}
    args.frozen.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.frozen.with_name(args.frozen.name + ".tmp")
    tmp.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n")
    tmp.replace(args.frozen)
    cc.summary(f"RATCHET FREEZE OK {folder} tree={th[:12]}")
    if dirty:
        print(f"note: {folder} has uncommitted changes; the committed tree was frozen")
    return cc.EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="ratchet.py", description="Freeze and re-check stage folders.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check")
    ck.add_argument("--upto", required=True, type=int)
    ck.add_argument("--counts")
    ck.add_argument("--bar", type=float, default=0.90)
    ck.add_argument("--earlier", type=float, default=0.50)
    ck.add_argument("--recheck")
    fz = sub.add_parser("freeze")
    fz.add_argument("--folder", required=True)
    for sp in (ck, fz):
        sp.add_argument("--repo", required=True)
        sp.add_argument("--ref", default="HEAD")
        sp.add_argument("--frozen", type=Path, default=Path("frozen.json"))
    args = parser.parse_args(argv)
    return cmd_check(args) if args.cmd == "check" else cmd_freeze(args)


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
