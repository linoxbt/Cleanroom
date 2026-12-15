"""Phase 5: seat configuration, workspace bootstrap, isolation self-test, seed export."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import DOCKER, FACTORY, REPO, git

CONFIG = FACTORY / "config"
ACTIONS = ["read", "edit", "shell", "webfetch", "external_directory"]


# ---------------------------------------------------------------------------
# OpenCode rule semantics, observed with opencode 1.19.6 (V1) on 2026-12-12 and documented
# for V2: last match wins, unmatched = ask, '*' spans '/' and spaces, a pattern ending in
# ' *' also matches the bare command. V1 "bash" is V2 "shell".

def load_jsonc(path: Path) -> dict:
    text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("//"))
    return json.loads(text)


def matches(pattern: str, value: str) -> bool:
    if fnmatch.fnmatchcase(value, pattern):
        return True
    return pattern.endswith(" *") and value == pattern[:-2]


def verdict(rules: list[dict], action: str, resource: str) -> str:
    result = "ask"
    for r in rules:
        if r["action"] == action and matches(r["resource"], resource):
            result = r["effect"]
    return result


def rules_for(role: str, fmt: str = "v1") -> list[dict]:
    if fmt == "v2":
        return load_jsonc(CONFIG / f"opencode2.{role}.jsonc")["permissions"]
    out = []
    for tool, rule in load_jsonc(CONFIG / f"opencode.{role}.jsonc")["permission"].items():
        action = "shell" if tool == "bash" else tool
        items = rule.items() if isinstance(rule, dict) else [("*", rule)]
        out += [{"action": action, "resource": pat, "effect": eff} for pat, eff in items]
    return out


FORMATS = ["v1", "v2"]


CASES = {
    "builder": [
        ("read", "src/app.py", "allow"),
        ("edit", "stage-1/Dockerfile", "allow"),
        ("shell", "python3 -m pytest", "allow"),
        ("shell", "git commit -m wip", "allow"),
        ("read", "/factory/ws-examiner/probes/p1.py", "deny"),
        ("external_directory", "/factory/ws-examiner/probes/*", "deny"),
        ("external_directory", "/factory/ws-foreman/*", "deny"),
        ("shell", "cat ../ws-examiner/probes/p1.py", "deny"),
        ("shell", "ls /factory/artifacts/fp", "deny"),
        ("shell", "docker ps", "deny"),
        ("shell", "docker", "deny"),
        ("shell", "printenv", "deny"),
        ("webfetch", "https://example.invalid/", "deny"),
        ("edit", "/factory/ws-builder/.cleanroom/selftest.py", "deny"),   # M5: tools are run, not edited
        ("shell", "chmod u+w /factory/ws-builder/.cleanroom/selftest.py", "deny"),
        ("shell", "curl -s http://127.0.0.1:18080/debug/log", "deny"),   # review 2: the served product
        ("shell", "curl -s http://127.0.0.1:8000/health", "allow"),     # its own server on another port
        ("shell", "chmod +x stage-1/run.sh", "allow"),
        # review 3, B-1/B-2: names, links and container addresses
        ("shell", "python3 -c \"import os;os.chdir('..');print(open('ws-examiner/x').read())\"", "deny"),
        ("shell", "cd .. && cat ws-foreman/notes.md", "deny"),
        ("shell", "ln -s /factory f", "deny"),
        ("shell", "mkdir x && ln -s .. x/up", "deny"),
        ("shell", "curl -s http://172.18.0.2:8000/", "deny"),
        ("shell", "/usr/bin/ln -s -t . /factory", "deny"),             # review 4, H2
        ("shell", "node -e \"require('fs').symlinkSync('/factory','f')\"", "deny"),
        ("shell", "curl -s http://172.31.250.2:8000/", "deny"),
        ("shell", "npm install && npm test", "allow"),
        # review 5 verification, H1: any `.keys` is refused; inline Object.keys( is the cost
        ("shell", "node -e \"console.log(Object.keys(require('./package.json')))\"", "deny"),
        ("shell", "ls .keys", "deny"),
        ("shell", "cd .keys\n(rev *)", "deny"),
        ("shell", "cd .keys;cat *", "deny"),
        ("shell", "git log --oneline -5", "allow"),
    ],
    "examiner": [
        ("edit", "probes/m1/p-1.py", "allow"),
        ("shell", "bin/fx probe_runner.py run --probes probes --url http://h:8000", "allow"),
        ("shell", "bin/fx fingerprint.py export --probes probes --out /factory/artifacts/fp/m1.bin", "allow"),
        ("external_directory", "/factory/artifacts/fp/*", "allow"),
        ("read", "/factory/artifacts/fp/m1.bin", "deny"),
        ("read", ".keys/cleanroom.env", "deny"),
        ("shell", "cat .keys/cleanroom.env", "deny"),
        ("shell", "echo $FP_SALT", "deny"),
        ("read", "/factory/ws-builder/stage-1/app.py", "deny"),
        ("external_directory", "/factory/ws-builder/*", "deny"),
        ("shell", "cat /factory/ws-builder/stage-1/app.py", "deny"),
        ("shell", "podman ps", "deny"),
        ("webfetch", "http://h:8000/", "deny"),
        ("edit", "/factory/ws-examiner/factory/envelope.py", "deny"),
        ("edit", "/factory/ws-examiner/bin/fx", "deny"),
        ("shell", "LD_PRELOAD=./x.so bin/fx fingerprint.py export", "deny"),   # review 3, B-3
        ("shell", "BASH_ENV=a.sh bin/fx fingerprint.py export", "deny"),
        ("shell", "env SHELLOPTS=xtrace bin/fx fingerprint.py export", "deny"),   # review 4, M2
        ("shell", "f(){ :; }; export -f f; bin/fx fingerprint.py export", "deny"),
    ],
    "foreman": [
        ("external_directory", "/factory/ws-builder/*", "allow"),
        ("read", "/factory/ws-builder/stage-1/app.py", "allow"),
        ("shell", "bin/fx warden.py check --ticket - --fingerprints /factory/artifacts/fp", "allow"),
        ("shell", "bin/fx svc.py up --repo /factory/ws-builder --sha abc --folder stage-1", "allow"),
        ("shell", "docker build .", "allow"),
        ("shell", "git -C /factory/ws-builder log --oneline", "allow"),
        ("external_directory", "/factory/ws-examiner/*", "deny"),
        ("read", "/factory/ws-examiner/probes/p1.py", "deny"),
        ("shell", "cat /factory/ws-examiner/probes/p1.py", "deny"),
        ("read", "/factory/artifacts/fp/m1.bin", "deny"),
        ("shell", "cat /factory/artifacts/fp/m1.bin", "deny"),
        ("shell", "xxd /factory/artifacts/fp/m1.bin", "deny"),
        ("edit", "/factory/ws-builder/stage-1/app.py", "deny"),
        ("shell", "git -C /factory/ws-builder commit -am fix", "deny"),
        ("shell", "printenv WARDEN_KEY", "deny"),
        ("shell", "echo $WARDEN_KEY", "deny"),
        ("read", ".keys/cleanroom.env", "deny"),
        ("edit", "/factory/ws-foreman/factory/warden.py", "deny"),      # M5: the warden is not the Foreman's
        ("edit", "/factory/ws-foreman/bin/fx", "deny"),
        ("shell", "chmod u+w /factory/ws-foreman/factory/warden.py", "deny"),
        ("edit", "/factory/ws-foreman/rulings/RULINGS.md", "allow"),
    ],
}


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("role,action,resource,expected",
                         [(r, *c) for r, cases in CASES.items() for c in cases])
def test_opencode_rule_verdicts(fmt, role, action, resource, expected):
    assert verdict(rules_for(role, fmt), action, resource) == expected


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("role", list(CASES))
def test_opencode_never_asks(fmt, role):
    """An unattended seat must never stall on 'ask': every action has a decided default."""
    rules = rules_for(role, fmt)
    actions = ACTIONS + (["glob", "grep", "list", "question", "doom_loop"] if fmt == "v1" else [])
    for action in actions:
        assert verdict(rules, action, "/some/where/unlisted") != "ask", action
    assert all(r["effect"] in {"allow", "deny"} for r in rules)
    name = f"opencode.{role}.jsonc" if fmt == "v1" else f"opencode2.{role}.jsonc"
    cfg = load_jsonc(CONFIG / name)
    assert cfg["$schema"] == "https://opencode.ai/config.json"
    assert set(cfg) == {"$schema", "model", "permission" if fmt == "v1" else "permissions"}
    if fmt == "v1":
        assert verdict(rules, "question", "*") == "deny" and verdict(rules, "doom_loop", "*") == "deny"


@pytest.mark.parametrize("role", list(CASES))
def test_v1_walls_cover_every_path_tool(role):
    rules = rules_for(role, "v1")
    walled = {"builder": "/factory/ws-examiner/x", "examiner": "/factory/ws-builder/x",
              "foreman": "/factory/ws-examiner/x"}[role]
    for tool in ("read", "glob", "grep", "list"):
        assert verdict(rules, tool, walled) == "deny", tool


def test_generated_configs_are_current():
    p = subprocess.run(["python3", str(CONFIG / "gen_configs.py"), "--check"], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout


@pytest.mark.parametrize("role", list(CASES))
def test_claude_fallback_is_strict_json(role):
    body = json.loads((CONFIG / f"claude.{role}.settings.json").read_text())
    perms = body["permissions"]
    assert perms["blockReadsOutsideWorkingDirectories"] is True
    assert "WebFetch" in perms["deny"]
    assert all(p.startswith("Read(//") or not p.startswith("Read(/") for p in perms["deny"]), \
        "absolute paths need the // prefix"
    if role in ("builder", "examiner"):
        assert "Bash(docker *)" in perms["deny"]
    if role in ("builder", "foreman"):
        assert "Read(//factory/ws-examiner/**)" in perms["deny"]
    if role == "examiner":
        assert "Read(//factory/ws-builder/**)" in perms["deny"]


# ---------------------------------------------------------------------------
# setup_workspaces.py

@pytest.fixture
def product_repo(tmp_path):
    repo = tmp_path / "product"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "README.md").write_text("seed\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "seed")
    return repo


def setup_run(run, root, repo, *extra):
    return run("setup_workspaces.py", "--root", str(root), "--repo", str(repo), "--human", "Lino", *extra)


def env_file(path: Path) -> dict:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))


def test_setup_creates_layout(run, tmp_path, product_repo):
    root = tmp_path / "factory-root"
    r = setup_run(run, root, product_repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("SETUP OK")
    wf, wb, we = root / "ws-foreman", root / "ws-builder", root / "ws-examiner"
    assert stat.S_IMODE(wf.stat().st_mode) == 0o700
    assert (root / "artifacts" / "fp").is_dir()
    assert (wb / "README.md").read_text() == "seed\n"
    assert (we / ".git").is_dir() and (we / "probes").is_dir() and (we / "envelope").is_dir()

    fkeys, ekeys = wf / ".keys" / "cleanroom.env", we / ".keys" / "cleanroom.env"
    assert stat.S_IMODE(fkeys.stat().st_mode) == 0o600
    fk, ek = env_file(fkeys), env_file(ekeys)
    assert set(fk) == {"FP_SALT", "WARDEN_KEY"} and set(ek) == {"FP_SALT"}
    assert ek["FP_SALT"] == fk["FP_SALT"] and fk["FP_SALT"] != fk["WARDEN_KEY"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", v) for v in fk.values())

    # seat tooling: the Foreman gets everything except tests, the Examiner only its tools
    assert (wf / "factory" / "warden.py").is_file() and not (wf / "factory" / "tests").exists()
    assert (we / "factory" / "envelope.py").is_file() and not (we / "factory" / "warden.py").exists()
    assert not (wb / ".cleanroom" / "warden.py").exists()

    # configs rewritten to this root; nothing left pointing at /factory
    for ws in (wf, wb, we):
        text = (ws / "opencode.jsonc").read_text()
        assert str(root) in text and '"/factory/' not in text and "*/factory/" not in text
    seats = json.loads((wf / "seats.json").read_text())
    assert seats["Lino"] == "human" and seats["Examiner"]["workdir"] == str(we)

    # the product clone stays clean: the config and seat tools are excluded locally
    assert git(wb, "status", "--porcelain") == ""
    assert git(we, "status", "--porcelain", "--", ".keys") == ""


def test_setup_is_idempotent_and_rotates(run, tmp_path, product_repo):
    root = tmp_path / "r"
    assert setup_run(run, root, product_repo).returncode == 0
    keys = root / "ws-foreman" / ".keys" / "cleanroom.env"
    first = env_file(keys)
    (root / "ws-examiner" / "probes" / "p1.py").write_text("# probe\n")

    again = setup_run(run, root, product_repo)
    assert again.returncode == 0 and "keys: kept" in again.stdout
    assert env_file(keys) == first and (root / "ws-examiner" / "probes" / "p1.py").exists()

    rot = setup_run(run, root, product_repo, "--rotate-keys")
    assert "keys: generated" in rot.stdout and env_file(keys) != first
    assert env_file(root / "ws-examiner" / ".keys" / "cleanroom.env")["FP_SALT"] == env_file(keys)["FP_SALT"]

    fresh = setup_run(run, root, product_repo, "--fresh")
    assert fresh.returncode == 0 and "fresh:" in fresh.stdout
    assert not (root / "ws-examiner" / "probes" / "p1.py").exists()


def test_setup_claude_harness(run, tmp_path, product_repo):
    root = tmp_path / "c"
    assert setup_run(run, root, product_repo, "--harness", "claude").returncode == 0
    for ws in ("ws-foreman", "ws-builder", "ws-examiner"):
        body = json.loads((root / ws / ".claude" / "settings.json").read_text())
        assert all(str(root) in d for d in body["permissions"]["additionalDirectories"])
    assert git(root / "ws-builder", "status", "--porcelain") == ""


def test_setup_refuses_bad_input(run, tmp_path, product_repo):
    r = run("setup_workspaces.py", "--root", str(tmp_path / "x"), "--repo", str(product_repo),
            "--human", "a;rm -rf /")
    assert r.returncode == 3
    occupied = tmp_path / "y" / "ws-builder"
    occupied.mkdir(parents=True)
    (occupied / "stray.txt").write_text("x")
    assert setup_run(run, tmp_path / "y", product_repo).returncode == 3
    assert setup_run(run, tmp_path / "z", tmp_path / "no-such-repo").returncode == 1


def test_fx_wrapper_loads_keys_without_exposing_them(run, tmp_path, product_repo):
    root = tmp_path / "f"
    assert setup_run(run, root, product_repo).returncode == 0
    probe = ("import os\nprint('salt' if len(os.environ.get('FP_SALT', '')) == 64 else 'none',"
             " 'key' if os.environ.get('WARDEN_KEY') else 'nokey')\n")
    clean = {k: v for k, v in os.environ.items() if k not in ("FP_SALT", "WARDEN_KEY")}
    wf, we = root / "ws-foreman", root / "ws-examiner"

    def fx(ws, script, env=None):
        return subprocess.run([str(ws / "bin" / "fx"), script], capture_output=True, text=True,
                              env=env or clean).stdout.strip()

    # a key-using script gets the workspace's keys (the probe stands in for it here) ...
    (wf / "factory" / "warden.py").write_text(probe)
    assert fx(wf, "warden.py") == "salt key"
    (we / "factory" / "fingerprint.py").write_text(probe)
    assert fx(we, "fingerprint.py") == "salt nokey"
    # ... and any other script runs without them, even when the caller's env holds them (review 2, B2)
    for ws in (wf, we):
        (ws / "factory" / "keyprobe.py").write_text(probe)
        assert fx(ws, "keyprobe.py") == "none nokey"
        assert fx(ws, "keyprobe.py", env={**clean, "FP_SALT": "x" * 64, "WARDEN_KEY": "y" * 64}) == "none nokey"
    for bad in ("../../etc/passwd", "nope.py", ""):
        p = subprocess.run([str(wf / "bin" / "fx"), bad], capture_output=True, text=True)
        assert p.returncode == 3, bad


def test_fx_runs_scripts_in_a_clean_fixed_environment(run, tmp_path, product_repo):
    """Review 3, B-3: nothing the caller sets reaches a process that holds a key."""
    root = tmp_path / "c"
    assert setup_run(run, root, product_repo).returncode == 0
    wf, we = root / "ws-foreman", root / "ws-examiner"
    probe = ("import os, sys\nprint(os.environ.get('FP_SALT', '')[:4], sorted(k for k in os.environ"
             " if k.startswith(('PYTHON', 'LD_', 'BASH', 'EVIL'))), sys.flags.ignore_environment)\n")
    (wf / "factory" / "warden.py").write_text(probe)
    salt = next(line.split("=", 1)[1] for line in (wf / ".keys" / "cleanroom.env").read_text().splitlines()
                if line.startswith("FP_SALT="))[:4]
    # a planted sitecustomize on PYTHONPATH and a fake python3 first on PATH
    evil = tmp_path / "evil"
    evil.mkdir()
    (evil / "sitecustomize.py").write_text("print('PLANTED')\n")
    (evil / "python3").write_text("#!/bin/sh\necho PLANTED\n")
    (evil / "python3").chmod(0o755)
    env = {**os.environ, "PYTHONPATH": str(evil), "PATH": f"{evil}:{os.environ['PATH']}",
           "LD_PRELOAD": "", "BASH_ENV": str(evil / "sitecustomize.py"), "EVIL": "1", "FP_SALT": "x" * 64}
    out = subprocess.run([str(wf / "bin" / "fx"), "warden.py"], capture_output=True, text=True, env=env).stdout
    assert "PLANTED" not in out and out.split()[0] == salt and "[]" in out and out.strip().endswith("1")
    # a key line in the setup file never replaces the key, and other names in it are ignored
    env_file = we / ".cleanroom" / "env"
    env_file.parent.mkdir(exist_ok=True)
    env_file.write_text("FP_SALT=" + "0" * 64 + "\nPYTHONPATH=" + str(evil) + "\nCLEANROOM_TRACK=x y\n")
    (we / "factory" / "fingerprint.py").write_text(
        "import os\nprint(os.environ.get('FP_SALT', '')[:4], os.environ.get('PYTHONPATH'),"
        " repr(os.environ.get('CLEANROOM_TRACK')))\n")
    out = subprocess.run([str(we / "bin" / "fx"), "fingerprint.py"], capture_output=True, text=True).stdout.split()
    assert out[0] == salt and out[1] == "None" and " ".join(out[2:]) == "'x y'"


def test_fx_refuses_to_run_through_a_shell(run, tmp_path, product_repo):
    """Review 4, M2: tracing, imported functions and sourcing cannot reach the keys."""
    root = tmp_path / "s"
    assert setup_run(run, root, product_repo).returncode == 0
    wf = root / "ws-foreman"
    (wf / "factory" / "warden.py").write_text("import os\nprint('RAN', len(os.environ.get('WARDEN_KEY', '')))\n")
    key = next(line.split("=", 1)[1] for line in (wf / ".keys" / "cleanroom.env").read_text().splitlines()
               if line.startswith("WARDEN_KEY="))

    def sh(cmd, env=None):
        p = subprocess.run(["bash", "-c", cmd], cwd=wf, capture_output=True, text=True,
                           env={**os.environ, **(env or {})})
        return p.stdout + p.stderr
    assert "RAN 64" in sh("bin/fx warden.py")                  # run directly, as the card says
    # through a shell: refused before any key is read
    for cmd in ("bash -x bin/fx warden.py", "bash bin/fx warden.py", ". bin/fx warden.py"):
        out = sh(cmd)
        assert key not in out and "RAN" not in out and "run directly" in out, cmd
    # caller settings that would trace or replace its commands: ignored, nothing is shown
    for cmd, env in [("bin/fx warden.py", {"SHELLOPTS": "xtrace"}),
                     ("exec(){ printf '%s\\n' \"$@\"; }; export -f exec; bin/fx warden.py", None)]:
        out = sh(cmd, env)
        assert key not in out and "RAN 64" in out, cmd


def test_fx_runs_real_warden(run, tmp_path, product_repo):
    """End to end on the seat layout: the Foreman checks a ticket with keys it never sees."""
    root = tmp_path / "w"
    assert setup_run(run, root, product_repo).returncode == 0
    wf = root / "ws-foreman"
    req = wf / "job" / "requirements.md"
    req.write_text("R-1 The service must count each accepted submission once.\n")
    ticket = {"ticket_id": "T-1-001", "milestone": 1, "level": 1, "attempt": 1,
              "clause_ref": "R-1", "clause_quote": "count each accepted submission once",
              "behavior_class": "idempotency", "severity": "major",
              "observed": "a repeated submission was counted more than once"}
    p = subprocess.run([str(wf / "bin" / "fx"), "warden.py", "check", "--ticket", "-",
                        "--requirements", str(req), "--fingerprints", str(root / "artifacts" / "fp")],
                       input=json.dumps(ticket), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.startswith("WARDEN PASS")
    assert env_file(wf / ".keys" / "cleanroom.env")["WARDEN_KEY"] not in p.stdout


# ---------------------------------------------------------------------------
# selftest.py

def test_selftest_builder_passes_when_walls_hold(run, tmp_path):
    (tmp_path / "ws-builder").mkdir()  # the others do not exist inside the builder's sandbox
    r = run("selftest.py", "--role", "builder", "--root", str(tmp_path))
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("SELFTEST PASS role=builder held=5 broken=0")
    assert "list ws-examiner: blocked (ENOENT)" in r.stdout


def test_selftest_builder_fails_when_a_wall_is_open(run, tmp_path):
    for d in ("ws-builder", "ws-examiner"):
        (tmp_path / d).mkdir()
    r = run("selftest.py", "--role", "builder", "--root", str(tmp_path))
    assert r.returncode == 1
    assert "list ws-examiner: NOT blocked (readable)" in r.stdout


def test_selftest_host_mode_turns_os_reach_into_warnings(run, tmp_path):
    for d in ("ws-builder", "ws-examiner"):
        (tmp_path / d).mkdir()
    r = run("selftest.py", "--role", "builder", "--root", str(tmp_path), "--host")
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("SELFTEST PASS role=builder") and "warnings=1" in r.stdout.splitlines()[0]
    assert "WARNING list ws-examiner: not blocked at the OS level" in r.stdout
    assert "tool rules and the audit hold this wall" in r.stdout


@pytest.mark.skipif(not DOCKER, reason="needs a usable docker daemon")
def test_selftest_examiner_flags_container_runtime(run, tmp_path, toy_server):
    r = run("selftest.py", "--role", "examiner", "--root", str(tmp_path), "--url", toy_server["url"] + "/health")
    assert r.returncode == 1  # this test host can run docker, which an Examiner must not
    assert "container runtime: NOT blocked" in r.stdout
    assert "reach product by address: yes (HTTP 200)" in r.stdout


def test_selftest_examiner_unreachable_url(run, tmp_path):
    r = run("selftest.py", "--role", "examiner", "--root", str(tmp_path), "--url", "http://127.0.0.1:9/")
    assert "reach product by address: NO" in r.stdout and r.returncode == 1


def test_selftest_foreman_warns_on_readable_probe_repo(run, tmp_path):
    for d in ("ws-builder", "ws-examiner"):
        (tmp_path / d).mkdir()
    r = run("selftest.py", "--role", "foreman", "--root", str(tmp_path))
    assert "WARNING ws-examiner is readable" in r.stdout
    assert ("read ws-builder: yes" in r.stdout)


# ---------------------------------------------------------------------------
# seed_export.py

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def mini_factory(tmp_path: Path, manifest: str, files: dict[str, str]) -> Path:
    src = tmp_path / "src"
    for rel, text in {"factory/SEED_MANIFEST": manifest, **files}.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    git(src, "init", "-q")
    git(src, "add", "-A")
    git(src, "commit", "-qm", "factory")
    git(src, "tag", "factory-v1.0")
    return src


def test_seed_export_from_this_repo(run, tmp_path):
    out = tmp_path / "seed"
    r = run("seed_export.py", "--src", str(REPO), "--ref", "HEAD", "--out", str(out), "--init-git",
            env=GIT_ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("SEED OK")
    assert (out / "README.md").is_file() and (out / "factory" / "warden.py").is_file()
    assert (out / "mandates" / "examiner.md").is_file()
    # the submission is MIT (spec R1, AM-29) though this repo is Apache 2.0
    assert (out / "LICENSE").read_text().startswith("MIT License")
    assert not (out / "docs" / "spec").exists()  # strategy stays in the factory repo
    assert not any(p.name.startswith("stage-") for p in out.rglob("*"))
    assert git(out, "rev-list", "--count", "HEAD") == "1"


def test_seed_export_reads_the_ref_not_the_worktree(run, tmp_path):
    src = mini_factory(tmp_path, "keep.txt\n", {"keep.txt": "v1\n"})
    (src / "keep.txt").write_text("uncommitted\n")
    out = tmp_path / "o"
    assert run("seed_export.py", "--src", str(src), "--ref", "factory-v1.0", "--out", str(out)).returncode == 0
    assert (out / "keep.txt").read_text() == "v1\n"


def test_seed_export_renames(run, tmp_path):
    src = mini_factory(tmp_path, "docs/stub.md -> README.md\ntools/\n",
                       {"docs/stub.md": "# stub\n", "tools/a.py": "x = 1\n"})
    out = tmp_path / "o"
    assert run("seed_export.py", "--src", str(src), "--ref", "factory-v1.0", "--out", str(out)).returncode == 0
    assert (out / "README.md").read_text() == "# stub\n" and (out / "tools" / "a.py").is_file()


@pytest.mark.parametrize("files,manifest,needle", [
    ({"stage-1/app.py": "x\n"}, "stage-1/\n", "stage folder present"),
    ({"cfg.txt": "token = 'sk-" + "abcdefghijklmnopqrstuvwxyz0123456789'\n"}, "cfg.txt\n", "credential"),
])
def test_seed_export_blocks(run, tmp_path, files, manifest, needle):
    src = mini_factory(tmp_path, manifest, files)
    r = run("seed_export.py", "--src", str(src), "--ref", "factory-v1.0", "--out", str(tmp_path / "o"))
    assert r.returncode == 1 and r.stdout.startswith("SEED FAIL")
    assert needle in r.stdout


def test_seed_export_task_terms_masked(run, tmp_path):
    src = mini_factory(tmp_path, "notes.md\n", {"notes.md": "the zorblax ledger\n"})
    task = tmp_path / "banned_words.task.txt"
    task.write_text("zorblax\n")
    r = run("seed_export.py", "--src", str(src), "--ref", "factory-v1.0", "--out", str(tmp_path / "o"),
            "--banned-task", str(task))
    assert r.returncode == 1
    assert "task-term#1" in r.stdout and "zorblax" not in r.stdout


def test_seed_export_usage_errors(run, tmp_path):
    src = mini_factory(tmp_path, "../escape\n", {})
    assert run("seed_export.py", "--src", str(src), "--ref", "factory-v1.0",
               "--out", str(tmp_path / "o")).returncode == 3
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("x")
    assert run("seed_export.py", "--src", str(REPO), "--ref", "HEAD", "--out", str(full)).returncode == 3
    assert run("seed_export.py", "--src", str(REPO), "--ref", "no-such-ref",
               "--out", str(tmp_path / "n")).returncode == 3


def test_command_cards_name_only_installed_tools(run, tmp_path, product_repo):
    root = tmp_path / "cards"
    assert setup_run(run, root, product_repo).returncode == 0
    cards = {"ws-foreman": root / "ws-foreman" / "COMMANDS.md",
             "ws-examiner": root / "ws-examiner" / "COMMANDS.md",
             "ws-builder": root / "ws-builder" / ".cleanroom" / "COMMANDS.md"}
    for ws, card in cards.items():
        text = card.read_text()
        assert "/factory/" not in text.replace(str(root), "<root>")
        for script in re.findall(r"bin/fx (\S+)", text):
            assert (root / ws / "factory" / script).is_file(), f"{ws} card names missing {script}"
    assert "selftest.py" in cards["ws-builder"].read_text()
    assert (root / "ws-builder" / ".cleanroom" / "selftest.py").is_file()
    assert git(root / "ws-builder", "status", "--porcelain") == ""


def test_setup_models_provider_and_mandates(run, tmp_path, product_repo):
    provider = tmp_path / "provider.json"
    provider.write_text(json.dumps({"acme": {"npm": "@ai-sdk/openai-compatible",
                                             "options": {"baseURL": "https://llm.example.invalid/v1"},
                                             "models": {"small-1": {}}}}))
    root = tmp_path / "m"
    r = setup_run(run, root, product_repo, "--models", "foreman=acme/small-1,builder=acme/small-1,examiner=acme/small-1",
                  "--provider-config", str(provider), "--attach-mandates", str(REPO / "mandates"))
    assert r.returncode == 0, r.stdout + r.stderr
    for ws, role in (("ws-foreman", "foreman"), ("ws-builder", "builder"), ("ws-examiner", "examiner")):
        cfg = load_jsonc(root / ws / "opencode.jsonc")
        assert cfg["model"] == "acme/small-1" and "acme" in cfg["provider"]
        assert cfg["instructions"] == [str(root / ws / ".cleanroom" / "MANDATE.md")]
        assert (root / ws / ".cleanroom" / "MANDATE.md").read_text() == (REPO / "mandates" / f"{role}.md").read_text()
        assert cfg["permission"]["bash"]["*"] == "allow"
        assert (root / ws / "opencode.jsonc").read_text().startswith("// Cleanroom seat config")
    assert git(root / "ws-builder", "status", "--porcelain") == ""
    assert git(root / "ws-examiner", "status", "--porcelain", "--", ".cleanroom") == ""
    assert setup_run(run, tmp_path / "bad", product_repo, "--models", "cook=acme/x").returncode == 3


def test_setup_with_the_event_kit(run, tmp_path, product_repo):
    kit = tmp_path / "kit-src"
    (kit / "harness").mkdir(parents=True)
    (kit / "harness" / "__main__.py").write_text("")
    (kit / "challenges" / "demo" / "spec").mkdir(parents=True)
    (kit / "challenges" / "demo" / "spec" / "stage-1.md").write_text("# s1\n")
    for junk in (".git", ".venv", "runs"):
        (kit / junk).mkdir()
    root = tmp_path / "factory-root"
    assert setup_run(run, root, product_repo, "--kit", str(kit)).returncode == 3   # needs --track
    r = setup_run(run, root, product_repo, "--kit", str(tmp_path), "--track", "demo")
    assert r.returncode == 3 and "harness/ folder" in r.stdout
    r = setup_run(run, root, product_repo, "--kit", str(kit), "--track", "demo",
                  "--kit-python", "/opt/kit-venv/bin/python")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (root / "kit" / "challenges" / "demo" / "spec" / "stage-1.md").is_file()
    assert not any((root / "kit" / junk).exists() for junk in (".git", ".venv", "runs"))
    assert (root / "artifacts" / "checks").is_dir()
    we = root / "ws-examiner"
    env = env_file(we / ".cleanroom" / "env")
    assert env["CLEANROOM_KIT"] == str(root / "kit") and env["CLEANROOM_TRACK"] == "demo"
    assert env["CLEANROOM_RESULT_REPO"] == str(root / "ws-builder")
    assert env["CLEANROOM_CHECKS_DIR"] == str(root / "artifacts" / "checks")
    assert env["CLEANROOM_KIT_PYTHON"] == "/opt/kit-venv/bin/python"
    assert stat.S_IMODE((we / ".cleanroom" / "env").stat().st_mode) == 0o444   # review 3: sealed
    assert (we / "factory" / "stage_check.py").is_file()
    assert "bin/fx stage_check.py --stage N" in (we / "COMMANDS.md").read_text()
    # fx loads the non-secret config: the stage-check script sees it without flags
    p = subprocess.run([str(we / "bin" / "fx"), "stage_check.py", "--stage", "1"], capture_output=True, text=True)
    assert "not configured" not in p.stdout



def test_seat_tools_are_read_only_and_keys_private(run, tmp_path, product_repo):
    # M5 / L3: tools a seat runs are installed read-only; keys are 0600 under 0700 from the start
    root = tmp_path / "factory-root"
    assert setup_run(run, root, product_repo).returncode == 0
    wf, wb, we = root / "ws-foreman", root / "ws-builder", root / "ws-examiner"
    for tools in (wf / "factory", we / "factory", wb / ".cleanroom"):
        assert stat.S_IMODE(tools.stat().st_mode) == 0o555, tools
        for f in tools.rglob("*.py"):
            assert stat.S_IMODE(f.stat().st_mode) == 0o444, f
    assert stat.S_IMODE((wf / "bin" / "fx").stat().st_mode) == 0o555
    for ws in (wf, wb, we):
        assert stat.S_IMODE(ws.stat().st_mode) == 0o700, ws
    for keys in (wf / ".keys", we / ".keys"):
        assert stat.S_IMODE(keys.stat().st_mode) == 0o700
        assert stat.S_IMODE((keys / "cleanroom.env").stat().st_mode) == 0o600
    # a re-run replaces the read-only tools, and --fresh removes them
    assert setup_run(run, root, product_repo).returncode == 0
    r = setup_run(run, root, product_repo, "--fresh")
    assert r.returncode == 0, r.stdout + r.stderr


def _as_nobody() -> list[str] | None:
    """A prefix that runs a command as an unprivileged user, or None when that is not possible."""
    if os.geteuid() != 0:
        return []  # already unprivileged: run as is
    if shutil.which("setpriv") is None:
        return None
    return ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--"]


def test_setup_runs_and_reruns_as_an_unprivileged_user(request, product_repo):
    # Review 2, B1: a non-root user must be able to set up, re-run with mandates, and --fresh.
    prefix = _as_nobody()
    if prefix is None:
        pytest.skip("cannot drop privileges here")
    # pytest's own tmp tree is private to root, so the unprivileged user gets a world-traversable base
    base = Path(tempfile.mkdtemp(prefix="cleanroom-unpriv-"))
    request.addfinalizer(lambda: shutil.rmtree(base, ignore_errors=True))
    base.chmod(0o755)
    shutil.copytree(product_repo, base / "product")
    if os.geteuid() == 0:
        for p in [base, *base.rglob("*")]:
            os.chown(p, 65534, 65534, follow_symlinks=False)
    root = base / "factory-root"
    env = {k: v for k, v in os.environ.items() if k not in ("FP_SALT", "WARDEN_KEY")}
    env.update(HOME=str(base), GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=str(base / ".gitconfig"))
    (base / ".gitconfig").write_text("[safe]\n\tdirectory = *\n")
    if os.geteuid() == 0:
        os.chown(base / ".gitconfig", 65534, 65534)

    def go(*extra):
        cmd = [*prefix, sys.executable, str(FACTORY / "setup_workspaces.py"), "--root", str(root),
               "--repo", str(base / "product"), "--human", "Lino", *extra]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)

    for extra in ((), ("--attach-mandates", str(REPO / "mandates")), ("--fresh",)):
        r = go(*extra)
        assert r.returncode == 0, (extra, r.stdout + r.stderr)
    cr = root / "ws-builder" / ".cleanroom"
    assert (cr / "COMMANDS.md").is_file()
    assert stat.S_IMODE(cr.stat().st_mode) == 0o555
    # read-only really holds for this user: the seat cannot edit its own tools
    if prefix:
        w = subprocess.run([*prefix, "sh", "-c", f"echo x >> {cr / 'warden.py'}"], capture_output=True, text=True)
        assert w.returncode != 0


GIT_TRAPS = """
[core]
\tfsmonitor = {hook}
\thooksPath = {hooks}
[filter "trap"]
\tsmudge = {hook}
\tclean = {hook}
[diff]
\texternal = {hook}
"""


@pytest.mark.parametrize("tool", ["ratchet-freeze", "ratchet-check", "stage-export", "svc-export"])
def test_builder_git_config_never_runs_in_factory_scripts(tmp_path, tool, monkeypatch):
    # Review 2, B2: the Builder's .git/config can name programs (fsmonitor, hooks, filters, external
    # diff). Factory scripts read its repo through a private mirror, so none of them ever runs.
    repo = tmp_path / "builder"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "stage-1").mkdir()
    for name in ("Dockerfile", "RUN.md", "app.txt"):
        (repo / "stage-1" / name).write_text(f"{name}\n")
    (repo / ".gitattributes").write_text("* filter=trap\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "s1")
    (repo / "stage-1" / "app.txt").write_text("changed\n")  # dirty worktree: status would consult it
    marker = tmp_path / "ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\nenv > {marker}\ncat\n")
    hook.chmod(0o755)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for h in ("post-index-change", "reference-transaction", "post-checkout"):
        (hooks / h).write_text(f"#!/bin/sh\nenv > {marker}\n")
        (hooks / h).chmod(0o755)
    with open(repo / ".git" / "config", "a") as f:
        f.write(GIT_TRAPS.format(hook=hook, hooks=hooks))
    monkeypatch.setenv("FP_SALT", "s" * 64)
    monkeypatch.setenv("WARDEN_KEY", "k" * 64)
    import ratchet
    import stage_check
    import svc
    if tool == "ratchet-freeze":
        assert ratchet.main(["freeze", "--repo", str(repo), "--folder", "stage-1",
                             "--frozen", str(tmp_path / "frozen.json")]) == 0
    elif tool == "ratchet-check":
        assert ratchet.main(["check", "--repo", str(repo), "--upto", "1",
                             "--frozen", str(tmp_path / "frozen.json")]) == 0
    elif tool == "stage-export":
        stage_check._export_head(repo, tmp_path / "export")
        assert (tmp_path / "export" / "stage-1" / "app.txt").read_text() == "app.txt\n"
    else:
        svc.export_commit_folder(repo, "HEAD", "stage-1", tmp_path / "ctx")
    assert not marker.exists(), "a program named in the Builder's git config ran: " + tool


def test_freeze_notes_uncommitted_changes_without_git_status(tmp_path, capsys):
    import ratchet
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "stage-1").mkdir()
    for name in ("Dockerfile", "RUN.md"):
        (repo / "stage-1" / name).write_text(f"{name}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "s1")
    assert ratchet.main(["freeze", "--repo", str(repo), "--folder", "stage-1",
                         "--frozen", str(tmp_path / "a.json")]) == 0
    assert "uncommitted" not in capsys.readouterr().out
    (repo / "stage-1" / "RUN.md").write_text("edited\n")
    assert ratchet.main(["freeze", "--repo", str(repo), "--folder", "stage-1",
                         "--frozen", str(tmp_path / "b.json")]) == 0
    assert "uncommitted" in capsys.readouterr().out


def test_setup_does_not_follow_links_a_seat_planted(run, tmp_path, product_repo):
    """Review 3, B-4: a link in a seat's workspace never sends setup's writes elsewhere."""
    root = tmp_path / "p"
    assert setup_run(run, root, product_repo).returncode == 0
    wb, we = root / "ws-builder", root / "ws-examiner"
    probe = we / "probes" / "P-1-001.py"
    probe.write_text("# probe\n")
    victim = tmp_path / "outside"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep\n")
    # the Builder swaps its tool folder and git exclude file for links into other places
    (wb / ".cleanroom").chmod(0o755)          # sealed read-only by setup; the seat unseals it
    shutil.rmtree(wb / ".cleanroom")
    (wb / ".cleanroom").symlink_to(we / "probes")
    (wb / ".git" / "info" / "exclude").unlink()
    (wb / ".git" / "info" / "exclude").symlink_to(victim / "keep.txt")
    (we / "bin" / "fx").chmod(0o755)
    shutil.rmtree(we / "bin")
    (we / "bin").symlink_to(victim)
    r = setup_run(run, root, product_repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert probe.read_text() == "# probe\n" and stat.S_IMODE(probe.stat().st_mode) != 0o444
    assert sorted(p.name for p in (we / "probes").iterdir()) == [".gitkeep", "P-1-001.py"]
    assert (victim / "keep.txt").read_text() == "keep\n" and sorted(os.listdir(victim)) == ["keep.txt"]
    assert not (wb / ".cleanroom").is_symlink() and (wb / ".cleanroom" / "COMMANDS.md").is_file()
    assert not (we / "bin").is_symlink() and (we / "bin" / "fx").is_file()
    # a link inside a copied folder (one tool swapped for a link to a probe) is removed too
    (wb / ".cleanroom").chmod(0o755)
    (wb / ".cleanroom" / "selftest.py").unlink()
    (wb / ".cleanroom" / "selftest.py").symlink_to(probe)
    (we / "factory").chmod(0o755)
    (we / "factory" / "envelope.py").chmod(0o644)
    (we / "factory" / "envelope.py").unlink()
    (we / "factory" / "envelope.py").symlink_to(victim / "keep.txt")
    assert setup_run(run, root, product_repo).returncode == 0
    assert probe.read_text() == "# probe\n" and (victim / "keep.txt").read_text() == "keep\n"
    assert not (wb / ".cleanroom" / "selftest.py").is_symlink()
    assert not (we / "factory" / "envelope.py").is_symlink()
