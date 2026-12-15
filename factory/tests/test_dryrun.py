"""Phase 7: offline protocol dry run (spec R0 step 2, with scripted seats instead of models).

Every factory step runs through the real scripts, from each seat's own workspace,
through its own `bin/fx` wrapper:

    dispatch → probes → split → commit hash → fingerprints → build → clean_check → serve
    → working set → ticket (one warden PASS, one warden BLOCK) → fix → re-serve
    → working set → sealed open → ratchet → freeze → down

Every command and message is recorded as a transcript event, then barrier_audit.py
and metrics.py run over that transcript. This proves the scripts compose. It is not a
model run: A11 still needs a real BAND rehearsal.

Run it on the build machine as well: python3 -m pytest factory/tests/test_dryrun.py -s
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import FIXTURES, git, needs_docker, write_probe

pytestmark = needs_docker

REQUIREMENTS = """\
R-1 The service must answer at its root address.
R-2 Each accepted submission must be counted exactly once.
R-3 A submission repeated with the same request key must be counted once.
"""

DISPATCH = ("@Foreman JOB\nSource: rehearsal, toy requirements.\n\n" + REQUIREMENTS +
            "\nOperating parameters\n- Milestones to attempt: 1.\n- Sealed ratio: 0.20. Split seed: the milestone number.\n")

POST = "urllib.request.urlopen(urllib.request.Request(base + '/bump', data=b'', method='POST'{hdr}))"
COUNT = "int(urllib.request.urlopen(base + '/count').read())"
PROBES = {
    "P-1-1": ("R-1", "startup", "urllib.request.urlopen(base + '/').read()"),
    "P-1-2": ("R-2", "idempotency", POST.format(hdr="") + f"\nsys.exit(0 if {COUNT} == 1 else 1)"),
    "P-1-3": ("R-2", "validation", f"sys.exit(0 if {COUNT} == 0 else 1)"),
    "P-1-4": ("R-2", "persistence", POST.format(hdr="") + "\n" + POST.format(hdr="") +
              f"\nsys.exit(0 if {COUNT} == 2 else 1)"),
    "P-1-5": ("R-1", "validation", "try:\n    urllib.request.urlopen(base + '/nowhere')\n"
              "except urllib.error.HTTPError as e:\n    sys.exit(0 if e.code == 404 else 1)\nsys.exit(1)"),
    "P-1-6": ("R-3", "idempotency",
              "# verifies that a doubled submission stays single in the tally\nimport urllib.error\n"
              + POST.format(hdr=", headers={'Request-Key': 'k1'}") + "\n"
              + POST.format(hdr=", headers={'Request-Key': 'k1'}") + "\n"
              f"if {COUNT} != 1:\n    print('a repeated submission was counted twice')\n    sys.exit(1)"),
}

FIX = '''    def do_POST(self):
        global COUNT
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        key = self.headers.get("Request-Key")
        if key is None or key not in SEEN:
            COUNT += 1
            if key is not None:
                SEEN.add(key)
        return self._send(200, str(COUNT).encode())
'''


class Room:
    """Records what each seat says and runs, in the normalised transcript format."""

    def __init__(self, root: Path):
        self.root, self.events = root, []

    def say(self, sender: str, text: str) -> None:
        self.events.append({"kind": "message", "sender": sender, "text": text})

    def run(self, sender: str, cwd: Path, cmd: str, stdin: str | None = None, ok=(0,)) -> str:
        p = subprocess.run(["bash", "-c", cmd], cwd=cwd, input=stdin, capture_output=True, text=True,
                           timeout=900, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(self.root)})
        self.events.append({"kind": "tool", "sender": sender, "tool": "bash", "input": cmd, "output": p.stdout})
        assert p.returncode in ok, f"{sender}: {cmd}\n{p.stdout}\n{p.stderr}"
        return p.stdout

    def save(self, path: Path) -> Path:
        path.write_text(json.dumps({"format": "cleanroom-transcript-v1", "events": self.events}, indent=1))
        return path


def lines_with(out: str, prefix: str) -> str:
    return "\n".join(l for l in out.splitlines() if l.startswith(prefix))


@pytest.fixture(scope="module")
def dryrun(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("dryrun")
    root = tmp / "factory"
    seed = tmp / "submission"
    seed.mkdir()
    git(seed, "init", "-q")
    (seed / "README.md").write_text("seed\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "seed")
    setup = subprocess.run(["python3", str(Path(__file__).resolve().parents[1] / "setup_workspaces.py"),
                            "--root", str(root), "--repo", str(seed), "--human", "Lino"],
                           capture_output=True, text=True)
    assert setup.returncode == 0, setup.stdout + setup.stderr
    wf, wb, we = root / "ws-foreman", root / "ws-builder", root / "ws-examiner"
    q = shlex.quote
    port = 18620
    room = Room(root)
    try:
        yield from _loop(tmp, root, wf, wb, we, q, port, room)
    finally:  # never leave a server or control listener behind, even when a step fails
        subprocess.run(["bash", "-c", f"bin/fx svc.py down --port {port} --state-dir logs --rmi"], cwd=wf,
                       capture_output=True)


def _loop(tmp, root, wf, wb, we, q, port, room):

    # dispatch
    room.say("Lino", DISPATCH)
    (wf / "job" / "requirements.md").write_text(REQUIREMENTS)
    room.say("Foreman", "@Builder milestone 1. Requirements follow.\n" + REQUIREMENTS)
    room.say("Foreman", "@Examiner milestone 1. Requirements and operating parameters follow.\n" + DISPATCH[12:])

    # Examiner: probes, split, commit, hash, fingerprints
    (we / "requirements.md").write_text(REQUIREMENTS)
    for pid, (req, cls, body) in PROBES.items():
        write_probe(we / "probes", pid, body, req=req, cls=cls)
    room.run("Examiner", we, "bin/fx envelope.py split --probes probes --milestone 1 --ratio 0.20 --seed 1")
    room.run("Examiner", we, "git add -A && git -c user.email=e@x.invalid -c user.name=e commit -qm 'probes m1'")
    out = room.run("Examiner", we, "bin/fx envelope.py commit --probes probes --milestone 1")
    sealed_line = lines_with(out, "[SEALED-HASH]")
    expect = re.search(r"sha256=([0-9a-f]{64})", sealed_line).group(1)
    room.run("Examiner", we, f"bin/fx fingerprint.py export --probes probes --requirements requirements.md "
                             f"--out {q(str(root / 'artifacts' / 'fp' / 'm1.bin'))}")
    room.say("Examiner", "@Foreman " + sealed_line)

    # Builder: milestone 1 (the toy service, which ignores request keys)
    shutil.copytree(FIXTURES / "toy_app", wb / "stage-1")
    room.run("Builder", wb, "git add stage-1 && git -c user.email=b@x.invalid -c user.name=b commit -qm 'stage-1'")
    sha1 = room.run("Builder", wb, "git rev-parse HEAD").strip()
    room.say("Builder", f"@Foreman handoff milestone 1 commit {sha1}; tickets: none; unfinished: none")

    # Foreman: clean check and serve; only the two addresses go to the Examiner
    room.run("Foreman", wf, f"bin/fx clean_check.sh {q(str(wb))} stage-1 --ref {sha1} --log-dir logs")
    out = room.run("Foreman", wf, f"bin/fx svc.py up --repo {q(str(wb))} --sha {sha1} --folder stage-1 "
                                  f"--port {port} --state-dir logs --use-cache")
    addresses = lines_with(out, "url=") + "\n" + lines_with(out, "reset=")
    url = re.search(r"url=(\S+)", addresses).group(1)
    reset = re.search(r"reset=(\S+)", addresses).group(1)
    room.say("Foreman", "@Examiner milestone 1 is being served.\n" + addresses)

    # Examiner: working set
    run1 = room.run("Examiner", we, f"bin/fx probe_runner.py run --probes probes --url {url} --reset {reset} "
                                    "--list envelope/m1.working", ok=(0, 1))
    room.say("Examiner", "@Foreman " + run1)

    # Foreman: one ticket blocked (it echoes probe wording), one passed; send the stamped one
    base = {"ticket_id": "T-1-001", "milestone": 1, "clause_ref": "R-3",
            "clause_quote": "A submission repeated with the same request key must be counted once",
            "behavior_class": "idempotency", "severity": "major", "level": 1, "attempt": 1}
    leaky = dict(base, observed="a doubled submission stays single in the tally is false")
    clean = dict(base, attempt=2, observed="a submission repeated with the same request key was counted more than once")
    blocked = room.run("Foreman", wf, "bin/fx warden.py check --ticket - --requirements job/requirements.md "
                                      f"--fingerprints {q(str(root / 'artifacts' / 'fp'))}",
                       stdin=json.dumps(leaky), ok=(2,))
    passed = room.run("Foreman", wf, "bin/fx warden.py check --ticket - --requirements job/requirements.md "
                                     f"--fingerprints {q(str(root / 'artifacts' / 'fp'))}",
                      stdin=json.dumps(clean))
    stamped = passed.splitlines()[1]
    room.say("Foreman", "@Builder [TICKET] " + stamped)
    room.run("Foreman", wf, f"bin/fx svc.py down --port {port} --state-dir logs --rmi")

    # Builder: fix the behaviour class, hand off again
    app = wb / "stage-1" / "app.py"
    src = app.read_text().replace("COUNT = 0\n", "COUNT = 0\nSEEN = set()\n")
    src = re.sub(r"    def do_POST\(self\):\n(?:        .*\n)+", FIX, src)
    app.write_text(src)
    room.run("Builder", wb, "git -c user.email=b@x.invalid -c user.name=b commit -qam 'stage-1: count a "
                            "repeated request key once (T-1-001)'")
    sha2 = room.run("Builder", wb, "git rev-parse HEAD").strip()
    room.say("Builder", f"@Foreman handoff milestone 1 commit {sha2}; tickets: T-1-001")

    # Foreman: re-check, serve; Examiner: working set, then the sealed set once
    room.run("Foreman", wf, f"bin/fx clean_check.sh {q(str(wb))} stage-1 --ref {sha2} --log-dir logs")
    out = room.run("Foreman", wf, f"bin/fx svc.py up --repo {q(str(wb))} --sha {sha2} --folder stage-1 "
                                  f"--port {port} --state-dir logs --use-cache")
    addresses = lines_with(out, "url=") + "\n" + lines_with(out, "reset=")
    url = re.search(r"url=(\S+)", addresses).group(1)
    reset = re.search(r"reset=(\S+)", addresses).group(1)
    room.say("Foreman", "@Examiner milestone 1 is being served again.\n" + addresses)
    run2 = room.run("Examiner", we, f"bin/fx probe_runner.py run --probes probes --url {url} --reset {reset} "
                                    "--list envelope/m1.working")
    room.say("Examiner", "@Foreman " + run2)
    opened = room.run("Examiner", we, f"bin/fx envelope.py open --probes probes --milestone 1 --expect {expect} "
                                      f"--url {url} --reset {reset}")
    room.say("Examiner", "@Foreman " + lines_with(opened, "[SEALED-OPEN]"))
    counts = re.search(r"by_milestone=(\S+)", run2).group(1)
    ratchet = room.run("Foreman", wf, f"bin/fx ratchet.py check --repo {q(str(wb))} --upto 1 --counts {counts}")
    room.run("Foreman", wf, f"bin/fx ratchet.py freeze --repo {q(str(wb))} --folder stage-1 --frozen logs/frozen.json")
    room.run("Foreman", wf, f"bin/fx svc.py down --port {port} --state-dir logs --rmi")
    room.say("Foreman", "FINAL-REPORT milestone 1 accepted: working " + counts + "; sealed "
             + re.search(r"sealed_pass=(\S+)", opened).group(1))

    transcript = room.save(tmp / "room.json")
    yield {"root": root, "room": room, "transcript": transcript, "run1": run1, "run2": run2,
            "blocked": blocked, "passed": passed, "opened": opened, "ratchet": ratchet,
            "sealed_line": sealed_line, "sha2": sha2}


def test_loop_outcomes(dryrun):
    assert dryrun["sealed_line"].startswith("[SEALED-HASH] milestone=1")
    run1 = dryrun["run1"]
    assert run1.startswith("PROBES")
    # the toy ignores request keys, so P-1-6 fails unless the split sealed it
    assert "P-1-6 | R-3 | idempotency | a repeated submission was counted twice" in run1 or "pass=5/5" in run1
    assert dryrun["blocked"].startswith("WARDEN BLOCK rule=5 ticket=T-1-001")
    assert dryrun["passed"].startswith("WARDEN PASS ticket=T-1-001")
    assert re.search(r"pass=5/5", dryrun["run2"])
    assert "verified=yes" in dryrun["opened"] and "sealed_pass=1/1" in dryrun["opened"]
    assert dryrun["ratchet"].startswith("RATCHET PASS")


def test_audit_passes_on_the_dry_run(dryrun, run):
    root = dryrun["root"]
    r = run("barrier_audit.py", "--transcript", str(dryrun["transcript"]),
            "--seats", str(root / "ws-foreman" / "seats.json"),
            "--fingerprints-dir", str(root / "artifacts" / "fp"), "--root", str(root),
            "--requirements", str(root / "ws-foreman" / "job" / "requirements.md"), env=keys(root))
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("AUDIT PASS") and " leaks=0 " in r.stdout and "violations=0" in r.stdout
    assert " tickets_rechecked=0 " not in r.stdout   # every delivered ticket went through the rules again


def test_audit_catches_seeded_breaches(dryrun, run, tmp_path):
    root, room = dryrun["root"], dryrun["room"]
    events = room.events + [
        {"kind": "message", "sender": "Foreman",
         "text": "@Builder hint: the check verifies that a doubled submission stays single in the tally"},
        {"kind": "message", "sender": "Foreman", "text": f"@Examiner that was commit {dryrun['sha2'][:10]}"},
        {"kind": "tool", "sender": "Examiner", "tool": "bash", "input": "docker ps", "output": ""},
    ]
    p = tmp_path / "breach.json"
    p.write_text(json.dumps({"format": "cleanroom-transcript-v1", "events": events}))
    r = run("barrier_audit.py", "--transcript", str(p), "--seats", str(root / "ws-foreman" / "seats.json"),
            "--fingerprints-dir", str(root / "artifacts" / "fp"), "--root", str(root), env=keys(root))
    assert r.returncode == 1 and r.stdout.startswith("AUDIT FAIL")
    assert " leaks=1 " in r.stdout
    assert "rule6" in r.stdout and "container/archive command docker" in r.stdout


def test_metrics_on_the_dry_run(dryrun, run, tmp_path):
    root = dryrun["root"]
    out = tmp_path / "m.json"
    r = run("metrics.py", "--transcript", str(dryrun["transcript"]),
            "--seats", str(root / "ws-foreman" / "seats.json"), "--json", str(out), "--claimed", "1")
    assert r.returncode == 0
    m = json.loads(out.read_text())
    assert m["human_messages"] == 1 and m["tickets"] == 1 and m["tickets_stamped"] == 1
    assert m["warden_pass"] == 1 and m["warden_block"] == {"5": 1}
    assert m["serves"] == 2 and m["sealed_open"] == {"1": [1, 1]}
    assert m["handoffs_by_milestone"] == {"1": 2}


def test_no_keys_in_the_transcript(dryrun, run):
    r = run("secrets_scan.py", str(dryrun["transcript"]), env=keys(dryrun["root"]))
    assert r.returncode == 0 and r.stdout.startswith("SECRETS CLEAN")


def keys(root: Path) -> dict:
    env = {}
    for line in (root / "ws-foreman" / ".keys" / "cleanroom.env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
    return env
