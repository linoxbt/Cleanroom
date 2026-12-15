"""stage_check.py: the Examiner runs the event's checks and sees results only."""

from __future__ import annotations

import json
import subprocess
import sys

import stage_check as sc

LEAK = "def handler_with_secret_logic():  # SOURCE-LINE-THAT-MUST-NOT-LEAK"

FAKE_HARNESS = '''
import json, pathlib, sys
a = sys.argv[1:]
out = pathlib.Path(a[a.index("--out") + 1]); stage = a[a.index("--stage") + 1]
mode = a[a.index("--mode") + 1]
out.mkdir(parents=True)
(out / "stage-1.log").write_text({leak!r})
import os
(out / "env.txt").write_text(",".join(k for k in ("FP_SALT", "WARDEN_KEY") if k in os.environ))
print({leak!r}); print("mode", mode, file=sys.stderr)
if pathlib.Path(a[a.index("--repo") + 1], "BROKEN").exists():
    sys.exit(1)
report = {{"stages": {{"1": "pass", "2": "fail"}}, "highest_contiguous": 1,
          "claimed_stage": int(stage) if stage == "1" else None, "overshoot": None,
          "checks": {{"1": {{"files": {{"test_a.py": {{"passed": 3, "total": 4}},
                                      "test_b.py": {{"passed": 2, "total": 2, "weight": 3}}}}}}}}}}
(out / "report.json").write_text(json.dumps(report))
'''


def commit(repo):
    for cmd in (["init", "-q"], ["add", "-A"],
                ["-c", "user.name=b", "-c", "user.email=b@x", "commit", "-q", "-m", "c"]):
        subprocess.run(["git", "-C", str(repo), *cmd], check=True, capture_output=True)


def make_env(tmp_path):
    kit = tmp_path / "kit"
    (kit / "harness").mkdir(parents=True)
    (kit / "harness" / "__init__.py").write_text("")
    (kit / "harness" / "__main__.py").write_text(FAKE_HARNESS.format(leak=LEAK))
    repo = tmp_path / "result"
    (repo / "stage-1").mkdir(parents=True)
    (repo / "stage-1" / "app.txt").write_text("v1\n")
    commit(repo)
    return {"CLEANROOM_KIT": str(kit), "CLEANROOM_KIT_PYTHON": sys.executable,
            "CLEANROOM_RESULT_REPO": str(repo), "CLEANROOM_TRACK": "demo",
            "CLEANROOM_CHECKS_DIR": str(tmp_path / "checks")}


def test_results_only_and_logs_kept_for_the_foreman(run, tmp_path):
    env = make_env(tmp_path)
    r = run("stage_check.py", "--stage", "1", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    first = r.stdout.splitlines()[0]
    assert first.startswith("STAGE CHECK stage=1 claimed=yes highest=1 mode=host run=s1-")
    assert "suite 1: pass  rate=94% files=1/2" in r.stdout  # (0.75*1 + 1.0*3) / 4
    assert "next suite: fail" in r.stdout
    assert LEAK not in r.stdout + r.stderr and "test_a" not in r.stdout
    assert env["CLEANROOM_RESULT_REPO"] not in r.stdout
    runs = [p for p in (tmp_path / "checks").iterdir() if not p.name.endswith(".repo")]
    assert len(runs) == 1 and LEAK in (runs[0] / "console.log").read_text()


def test_final_uses_isolated_mode(run, tmp_path):
    r = run("stage_check.py", "--stage", "1", "--final", env=make_env(tmp_path))
    assert "mode=isolated" in r.stdout.splitlines()[0]
    run_dir = next(p for p in (tmp_path / "checks").iterdir() if not p.name.endswith(".repo"))
    assert "mode isolated" in (run_dir / "console.log").read_text()


def test_not_claimed_exits_1(run, tmp_path):
    env = make_env(tmp_path)
    (tmp_path / "result" / "stage-2").mkdir()
    r = run("stage_check.py", "--stage", "2", env=env)
    assert r.returncode == 1 and "claimed=no" in r.stdout.splitlines()[0]


def test_failed_run_says_nothing_about_why(run, tmp_path):
    env = make_env(tmp_path)
    (tmp_path / "result" / "BROKEN").write_text("")
    commit(tmp_path / "result")
    r = run("stage_check.py", "--stage", "1", env=env)
    assert r.returncode == 1 and "reason=no-report" in r.stdout and LEAK not in r.stdout


def test_uncommitted_work_is_not_checked(run, tmp_path):
    env = make_env(tmp_path)
    (tmp_path / "result" / "BROKEN").write_text("")  # in the working tree only
    r = run("stage_check.py", "--stage", "1", env=env)
    assert r.returncode == 0, r.stdout
    run_dir = next(p for p in (tmp_path / "checks").iterdir() if not p.name.endswith(".repo"))
    log = (run_dir / "console.log").read_text()
    head = subprocess.run(["git", "-C", str(tmp_path / "result"), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    assert f"checked commit {head}" in log and head not in r.stdout


def test_missing_folder_and_missing_config(run, tmp_path):
    env = make_env(tmp_path)
    r = run("stage_check.py", "--stage", "3", env=env)
    assert r.returncode == 1 and "reason=folder-missing" in r.stdout
    r = run("stage_check.py", "--stage", "1", env={})
    assert r.returncode == 3 and "not configured" in r.stdout


def test_overshoot_is_reported():
    claimed, lines = sc.summarise({"stages": {"1": "pass", "2": "pass"}, "claimed_stage": None,
                                   "overshoot": 2, "highest_contiguous": 2, "checks": {}}, 1, "host", "x")
    assert not claimed and any("overshoot" in line for line in lines)
    assert json.dumps(lines)  # plain strings only


def test_the_checker_never_sees_the_factory_keys(run, tmp_path):
    # L4: the checker runs the Builder's code; bin/fx exports FP_SALT into the Examiner's shell
    env = dict(make_env(tmp_path), FP_SALT="s" * 40, WARDEN_KEY="k" * 40)
    r = run("stage_check.py", "--stage", "1", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    run_dir = next(p for p in (tmp_path / "checks").iterdir() if not p.name.endswith(".repo"))
    assert (run_dir / "env.txt").read_text() == ""
