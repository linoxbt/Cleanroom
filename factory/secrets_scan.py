#!/usr/bin/env python3
"""secrets_scan.py: credential patterns in the repo and room.json before any push.

Spec §7 and R2; acceptance A12.

    secrets_scan.py <path>... [--env-values FP_SALT,WARDEN_KEY,OPENROUTER_API_KEY,OSS_API_KEY]
                    [--redact]

Scans files and directories recursively. A directory that is a git work tree
root is scanned as git would push it: tracked files plus untracked files that
are not ignored. Use --all to scan ignored files too. Files named directly are
always scanned. It skips .git, binary files and files over 50 MiB. It reports `file:line pattern-name`, never the secret itself.

Besides the known credential shapes, every environment variable named in
--env-values that is set in this shell is searched for literally. This catches
keys that have no recognisable shape.

--redact rewrites each matched span to [REDACTED] in place, and touches nothing
else (R2: "Rotate and redact anything found"). Rotate the key first; redaction
does not un-leak it.

Exit codes: 0 clean (or everything redacted), 1 findings, 3 usage/IO error.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import cleanroom_common as cc

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openrouter-key", re.compile(r"\bsk-or-[A-Za-z0-9_-]{20,}")),
    ("openai-style-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}")),
    ("huggingface-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{24,}=*")),
    ("assigned-secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|passwd|password|warden_key|fp_salt)\b[\"']?\s*[:=]\s*[\"']?"
        r"(?!\[REDACTED\])(?![<$])(?![\w.]*\()(?=[A-Za-z_+/=.-]*\d)[A-Za-z0-9_+/=.-]{16,}")),
]
DEFAULT_ENV = "FP_SALT,WARDEN_KEY,OPENROUTER_API_KEY,OSS_API_KEY"
MAX_BYTES = 50 * 1024 * 1024
REDACTED = "[REDACTED]"


def git_pushable(directory: Path) -> list[Path] | None:
    """Tracked plus untracked-not-ignored files when `directory` is a git work tree root."""
    if not (directory / ".git").exists():
        return None
    p = subprocess.run(["git", "-C", str(directory), "ls-files", "-z", "--cached", "--others",
                        "--exclude-standard"], capture_output=True)
    if p.returncode != 0:
        return None
    names = sorted({n for n in p.stdout.decode("utf-8", "replace").split("\0") if n})
    return [directory / n for n in names if (directory / n).is_file() and not (directory / n).is_symlink()]


def iter_files(paths: list[Path], scan_all: bool = False):
    for p in paths:
        if p.is_file():
            yield p
        elif p.is_dir():
            pushable = None if scan_all else git_pushable(p)
            if pushable is not None:
                yield from pushable
                continue
            for f in sorted(p.rglob("*")):
                if ".git" in f.relative_to(p).parts or not f.is_file() or f.is_symlink():
                    continue
                yield f
        else:
            raise cc.CliError(f"not found: {p}")


def env_patterns(names: str) -> list[tuple[str, re.Pattern]]:
    out = []
    for name in filter(None, (n.strip() for n in names.split(","))):
        value = os.environ.get(name, "")
        if len(value) >= 8:
            out.append((f"env:{name}", re.compile(re.escape(value))))
    return out


def scan_text(text: str, patterns) -> list[tuple[int, str, int, int]]:
    """(line, pattern name, start, end) for every match, earliest first."""
    hits = []
    for name, rx in patterns:
        for m in rx.finditer(text):
            hits.append((text.count("\n", 0, m.start()) + 1, name, m.start(), m.end()))
    return sorted(hits, key=lambda h: (h[2], -h[3]))


def redact(text: str, hits) -> str:
    out, pos = [], 0
    for _, _, start, end in hits:
        if start < pos:
            continue  # overlapping match already covered
        out.append(text[pos:start])
        out.append(REDACTED)
        pos = end
    out.append(text[pos:])
    return "".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="secrets_scan.py", description="Scan for credentials before pushing.")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--env-values", default=DEFAULT_ENV)
    parser.add_argument("--redact", action="store_true")
    parser.add_argument("--all", action="store_true", help="in a git work tree, also scan ignored files")
    args = parser.parse_args(argv)

    patterns = PATTERNS + env_patterns(args.env_values)
    findings: list[str] = []
    files = redacted_files = 0
    for f in iter_files(args.paths, args.all):
        if f.stat().st_size > MAX_BYTES:
            continue
        data = f.read_bytes()
        if b"\x00" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        files += 1
        hits = scan_text(text, patterns)
        if not hits:
            continue
        if args.redact:
            f.write_text(redact(text, hits), encoding="utf-8")
            redacted_files += 1
        for line, name, _, _ in hits:
            findings.append(f"{f}:{line} {name}")

    remaining = 0 if args.redact else len(findings)
    verdict = "CLEAN" if not findings else ("REDACTED" if args.redact else "FOUND")
    cc.summary(f"SECRETS {verdict} files={files} findings={len(findings)}"
               f"{f' redacted_files={redacted_files}' if args.redact else ''}")
    for line in findings:
        print(line)
    return cc.EXIT_OK if remaining == 0 else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
