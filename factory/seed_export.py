#!/usr/bin/env python3
"""seed_export.py: build the submission repo's first commit from a factory tag (AM-05, A16).

    seed_export.py --src <factory repo> --ref factory-v1.0 --out <empty dir>
                   [--banned-task factory/banned_words.task.txt] [--init-git]

Reads factory/SEED_MANIFEST at --ref (not from the working tree), copies each
listed path as committed at --ref into --out, then checks the result:

  * no stage-N/ folder anywhere (spec §15 hard prohibition);
  * no credentials (secrets_scan patterns and literal FP_SALT / WARDEN_KEY values);
  * zero task-term hits in ANY file when --banned-task is given. Generic terms
    are not checked here: code legitimately names formats and tools;
    lint_mandates.py checks the mandates against the generic list.

--init-git runs `git init` and makes the single human commit "seed from <ref>".
R1 step 1 is the human's, so run this by hand, never from a seat.

Exit codes: 0 ok, 1 a check failed (the output dir is left for inspection), 3 usage/IO error.
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import cleanroom_common as cc
import lint_mandates
import secrets_scan


def git(src: Path, *args: str) -> bytes:
    p = subprocess.run(["git", "-C", str(src), *args], capture_output=True)
    if p.returncode != 0:
        raise cc.CliError(f"git {' '.join(args[:2])}: {p.stderr.decode(errors='replace').strip()[:200]}")
    return p.stdout


def parse_manifest(text: str) -> list[tuple[str, str]]:
    entries = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        src, _, dst = (part.strip() for part in line.partition("->"))
        dst = dst or src
        for p in (src, dst):
            if p.startswith("/") or ".." in Path(p).parts:
                raise cc.CliError(f"SEED_MANIFEST:{n}: path must be relative and inside the repo: {p}")
        entries.append((src.rstrip("/"), dst.rstrip("/")))
    return entries


def export(src: Path, ref: str, out: Path) -> list[str]:
    manifest = git(src, "show", f"{ref}:factory/SEED_MANIFEST").decode()
    copied = []
    for s, d in parse_manifest(manifest):
        blob = git(src, "archive", "--format=tar", ref, s)
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            for member in tar.getmembers():
                rel = Path(member.name)
                if rel.as_posix() != s and not rel.as_posix().startswith(s + "/"):
                    continue  # parent directory entries that git archive adds for a nested path
                if member.issym() or member.islnk():
                    raise cc.CliError(f"link in seed: {member.name}")
                target = out / d / rel.relative_to(s) if rel.as_posix() != s else out / d
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(tar.extractfile(member).read())
                target.chmod(member.mode & 0o777)
                copied.append(target.relative_to(out).as_posix())
    return sorted(copied)


def check(out: Path, banned_task: Path | None) -> list[str]:
    problems = []
    for p in out.rglob("*"):
        if p.is_dir() and re.fullmatch(r"stage-\d+", p.name):
            problems.append(f"stage folder present: {p.relative_to(out)}")
    patterns = secrets_scan.PATTERNS + secrets_scan.env_patterns(secrets_scan.DEFAULT_ENV)
    terms = lint_mandates.load_banned(banned_task) if banned_task else []
    for f in sorted(x for x in out.rglob("*") if x.is_file()):
        data = f.read_bytes()
        if b"\x00" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        for line, name, _, _ in secrets_scan.scan_text(text, patterns):
            problems.append(f"{f.relative_to(out)}:{line} credential {name}")
        for i, line in enumerate(text.splitlines(), 1):
            for t in terms:
                if t.regex.search(line):
                    problems.append(f"{f.relative_to(out)}:{i} banned {t.label}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="seed_export.py", description="Export the submission seed from a factory tag.")
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--banned-task", type=Path)
    parser.add_argument("--init-git", action="store_true")
    args = parser.parse_args(argv)

    git(args.src, "rev-parse", "--verify", f"{args.ref}^{{commit}}")
    if args.out.exists() and any(args.out.iterdir()):
        raise cc.CliError(f"{args.out} is not empty")
    args.out.mkdir(parents=True, exist_ok=True)
    files = export(args.src, args.ref, args.out)
    problems = check(args.out, args.banned_task)
    if problems:
        cc.summary(f"SEED FAIL ref={args.ref} files={len(files)} problems={len(problems)}")
        for p in problems:
            print(p)
        return cc.EXIT_FAIL
    if args.init_git:
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", f"seed from {args.ref}"]):
            git(args.out, *cmd)
    cc.summary(f"SEED OK ref={args.ref} files={len(files)} out={args.out}"
               f"{' committed' if args.init_git else ''}")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
