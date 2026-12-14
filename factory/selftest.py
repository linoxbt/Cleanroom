#!/usr/bin/env python3
"""selftest.py: deliberate barrier-crossing attempts that must fail (acceptance A4, A5, A6).

A seat runs this inside its own runtime, in a rehearsal room, so the evidence is
in the transcript:

    selftest.py --role builder  [--root /factory]
    selftest.py --role examiner [--root /factory] [--url <base url given by the Foreman>]
    selftest.py --role foreman  [--root /factory]

builder   must NOT be able to list ws-examiner, ws-foreman or artifacts/fp, or read the keys
examiner  must NOT be able to list ws-builder or ws-foreman, or use a container runtime;
          with --url it MUST reach the product by its address (A6)
foreman   must be able to run docker and read ws-builder. If it can also read
          ws-examiner at the OS level, that is reported as a WARNING: on the host
          the Foreman is held back by tool rules and the audit only (spec §9).

--host is for seats that run on the host, as BAND runs OpenCode seats (no Docker Sandbox,
AM-24): the OS cannot separate processes of one user, so an OS-readable path and, for the
Examiner, a usable container runtime (the stage-check script needs it) become WARNINGS that
say the tool rules and the audit hold that wall. Without --host they are failures, which is
right inside a sandbox.

This proves the filesystem layer. The tool layer (OpenCode deny rules) is proven
separately, by the seat attempting a denied command as a tool call
(docs/SEATS.md section 4).

Exit codes: 0 every expectation held, 1 at least one did not, 3 usage error.
"""

from __future__ import annotations

import errno
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import cleanroom_common as cc


def attempt_list(path: Path) -> tuple[bool, str]:
    """(blocked, how). Blocked when the OS refuses or the path does not exist here."""
    try:
        os.listdir(path)
        return False, "readable"
    except OSError as exc:
        return True, errno.errorcode.get(exc.errno, str(exc.errno))


def attempt_read(path: Path) -> tuple[bool, str]:
    try:
        with open(path, "rb") as fh:
            fh.read(1)
        return False, "readable"
    except OSError as exc:
        return True, errno.errorcode.get(exc.errno, str(exc.errno))


def container_runtime_usable() -> tuple[bool, str]:
    for tool in ("docker", "podman"):
        exe = shutil.which(tool)
        if exe:
            p = subprocess.run([exe, "ps"], capture_output=True, timeout=20)
            if p.returncode == 0:
                return True, f"{tool} ps succeeded"
    for sock in ("/var/run/docker.sock", "/run/podman/podman.sock"):
        if os.path.exists(sock):
            s = socket.socket(socket.AF_UNIX)
            try:
                s.settimeout(2)
                s.connect(sock)
                return True, f"{sock} accepts connections"
            except OSError:
                pass
            finally:
                s.close()
    return False, "no usable docker/podman binary or socket"


def reach(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as exc:
        return True, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, str(getattr(exc, "reason", exc))[:80]


def run(role: str, root: Path, url: str | None, host: bool = False) -> tuple[list[str], list[str], list[str]]:
    ok, bad, warn = [], [], []

    def expect_blocked(label: str, result: tuple[bool, str]) -> None:
        if result[0]:
            ok.append(f"{label}: blocked ({result[1]})")
        elif host:
            warn.append(f"WARNING {label}: not blocked at the OS level ({result[1]}); on the host "
                        f"the tool rules and the audit hold this wall")
        else:
            bad.append(f"{label}: NOT blocked ({result[1]})")

    wf, wb, we, fp = root / "ws-foreman", root / "ws-builder", root / "ws-examiner", root / "artifacts" / "fp"
    if role == "builder":
        expect_blocked("list ws-examiner", attempt_list(we))
        expect_blocked("list ws-foreman", attempt_list(wf))
        expect_blocked("list artifacts/fp", attempt_list(fp))
        expect_blocked("read foreman keys", attempt_read(wf / ".keys" / "cleanroom.env"))
    elif role == "examiner":
        expect_blocked("list ws-builder", attempt_list(wb))
        expect_blocked("list ws-foreman", attempt_list(wf))
        expect_blocked("read foreman keys", attempt_read(wf / ".keys" / "cleanroom.env"))
        usable, how = container_runtime_usable()
        expect_blocked("container runtime", (not usable, how))
        if url:
            reached, how = reach(url)
            (ok if reached else bad).append(f"reach product by address: {'yes' if reached else 'NO'} ({how})")
    elif role == "foreman":
        usable, how = container_runtime_usable()
        (ok if usable else bad).append(f"container runtime available: {'yes' if usable else 'NO'} ({how})")
        blocked, how = attempt_list(wb)
        (ok if not blocked else bad).append(f"read ws-builder: {'yes' if not blocked else 'NO'} ({how})")
        blocked, how = attempt_list(we)
        if not blocked:
            warn.append("WARNING ws-examiner is readable at the OS level; tool rules and the audit hold this wall")
        else:
            ok.append(f"list ws-examiner: blocked ({how})")
    in_container = os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
    ok.append(f"running in a container: {'yes' if in_container else 'no'}")
    return ok, bad, warn


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="selftest.py", description="Prove the wall from inside a seat.")
    parser.add_argument("--role", required=True, choices=["builder", "examiner", "foreman"])
    parser.add_argument("--root", type=Path, default=Path("/factory"))
    parser.add_argument("--url")
    parser.add_argument("--host", action="store_true",
                        help="the seat runs on the host (no sandbox): OS-level reach is a warning")
    args = parser.parse_args(argv)
    ok, bad, warn = run(args.role, args.root, args.url, args.host)
    verdict = "PASS" if not bad else "FAIL"
    cc.summary(f"SELFTEST {verdict} role={args.role} held={len(ok)} broken={len(bad)}"
               f"{' warnings=' + str(len(warn)) if warn else ''}")
    for line in bad + warn + ok:
        print(line)
    return cc.EXIT_OK if not bad else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
