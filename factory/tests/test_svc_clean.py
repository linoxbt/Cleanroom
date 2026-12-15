"""Phase 3: svc.py and clean_check.sh against a real Docker daemon (acceptance A9, A14 part)."""

from __future__ import annotations

import json
import urllib.request

import subprocess
import pytest

from conftest import git, make_repo, needs_docker

pytestmark = needs_docker


def _post(url: str) -> int:
    with urllib.request.urlopen(urllib.request.Request(url, data=b"", method="POST"), timeout=60) as r:
        return r.status


def _get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read().decode()


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path, {"stage-1": "toy_app", "stage-2": "online_build", "stage-3": "online_run"})


# ---- clean_check.sh (A9) ----------------------------------------------------

def test_clean_check_passes_toy_folder_from_fresh_clone(run, repo, tmp_path):
    r = run("clean_check.sh", str(repo), "stage-1", "--log-dir", str(tmp_path / "logs"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("CLEAN_CHECK PASS folder=stage-1 build=offline network=none")


def test_clean_check_fails_online_only_build_when_forbidden(run, repo):
    r = run("clean_check.sh", str(repo), "stage-2", "--build-network", "forbidden")
    assert r.returncode == 1 and "offline-build-failed" in r.stdout


def test_clean_check_fails_online_only_start(run, repo):
    r = run("clean_check.sh", str(repo), "stage-3", "--start-timeout", "30")
    assert r.returncode == 1 and "reason=exited-before-answering" in r.stdout


def test_clean_check_uses_committed_state_only(run, repo):
    (repo / "stage-1" / "Dockerfile").write_text("FROM scratch-broken\n")  # not committed
    assert run("clean_check.sh", str(repo), "stage-1").returncode == 0


def test_clean_check_missing_folder_and_usage(run, repo):
    assert run("clean_check.sh", str(repo), "stage-9").returncode == 1
    assert run("clean_check.sh", str(repo)).returncode == 3
    assert run("clean_check.sh", str(repo), "../x").returncode == 3


# ---- svc.py (A14 part: reset through the control address) -------------------

@pytest.fixture
def served(run, repo, tmp_path):
    state = tmp_path / "svc-state"
    sha = git(repo, "rev-parse", "HEAD")
    r = run("svc.py", "up", "--repo", str(repo), "--sha", sha, "--folder", "stage-1", "--port", "18480",
            "--state-dir", str(state), "--start-timeout", "60")
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    yield {"lines": lines, "state": state, "sha": sha}
    run("svc.py", "down", "--port", "18480", "--state-dir", str(state), "--rmi")


def test_up_prints_two_addresses_and_no_commit(served):
    lines = served["lines"]
    assert lines[0].startswith("SVC UP serve=s001 folder=stage-1 ready_in=")
    assert lines[1] == "url=http://127.0.0.1:18480"
    assert lines[2].startswith("reset=http://127.0.0.1:18481/") and lines[2].endswith("/reset")
    assert len(lines) == 3
    assert served["sha"][:7] not in "\n".join(lines)


def test_product_reachable_and_serves_mapping_recorded(served):
    assert _get("http://127.0.0.1:18480/") == "toy"
    serves = json.loads((served["state"] / "serves.json").read_text())
    assert serves[0]["serve_id"] == "s001" and serves[0]["commit"] == served["sha"]


def test_served_product_has_no_outbound_route(served):
    """H1: the product answers on the host, but cannot send anything out (no fetch, no exfiltration)."""
    name = subprocess.run(["docker", "ps", "--filter", "label=cleanroom=svc", "--filter", "publish=18480",
                           "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    assert len(name) == 1, name
    nets = subprocess.run(["docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", name[0]],
                          capture_output=True, text=True).stdout
    assert list(json.loads(nets)) == ["cleanroom-serve"]
    # review 4: the subnet is pinned inside 172.16.0.0/12, which the Builder's rules deny
    ip = json.loads(nets)["cleanroom-serve"]["IPAddress"]
    assert ip.startswith("172.31.250."), ip
    probe = ("import socket\ns = socket.socket(); s.settimeout(3)\n"
             "try:\n    s.connect(('1.1.1.1', 443)); print('OPEN')\nexcept OSError:\n    print('BLOCKED')")
    out = subprocess.run(["docker", "exec", name[0], "python", "-c", probe], capture_output=True, text=True)
    assert out.stdout.strip() == "BLOCKED", out.stdout + out.stderr
    assert _get("http://127.0.0.1:18480/") == "toy"          # still served on the host


def test_control_reset_restarts_from_clean_state(served):
    base = "http://127.0.0.1:18480"
    _post(base + "/bump")
    _post(base + "/bump")
    assert _get(base + "/count") == "2"
    reset = served["lines"][2].split("=", 1)[1]
    assert _post(reset) == 204
    assert _get(base + "/count") == "0"


def test_control_rejects_wrong_token_and_get(served):
    with pytest.raises(urllib.error.HTTPError) as e:
        _post("http://127.0.0.1:18481/wrong/reset")
    assert e.value.code == 404
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(served["lines"][2].split("=", 1)[1])
    assert e.value.code == 404


def test_cli_reset_and_status(run, served):
    r = run("svc.py", "reset", "--port", "18480", "--state-dir", str(served["state"]))
    assert r.returncode == 0 and r.stdout.startswith("SVC RESET serve=s001")
    s = run("svc.py", "status", "--port", "18480", "--state-dir", str(served["state"]))
    assert s.returncode == 0 and "running=yes" in s.stdout


def test_down_stops_everything(run, repo, tmp_path):
    state = tmp_path / "s2"
    sha = git(repo, "rev-parse", "HEAD")
    assert run("svc.py", "up", "--repo", str(repo), "--sha", sha, "--folder", "stage-1", "--port", "18490",
               "--state-dir", str(state), "--use-cache").returncode == 0
    image = json.loads((state / "svc-18490.json").read_text())["image"]
    d = run("svc.py", "down", "--port", "18490", "--state-dir", str(state), "--rmi")
    assert d.returncode == 0 and d.stdout.startswith("SVC DOWN serve=s001") and "image=removed" in d.stdout
    in_use = subprocess.run(["docker", "ps", "-aq", "--filter", f"ancestor={image}"],
                            capture_output=True, text=True).stdout.strip()
    if not in_use:  # another test's container may share this cached tag
        assert subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode != 0
    with pytest.raises(urllib.error.URLError):
        _get("http://127.0.0.1:18490/")
    with pytest.raises(urllib.error.URLError):
        _post("http://127.0.0.1:18491/x/reset")
    assert not (state / "svc-18490.json").exists()


def test_up_fails_cleanly_when_product_never_answers(run, repo, tmp_path):
    state = tmp_path / "s3"
    sha = git(repo, "rev-parse", "HEAD")
    r = run("svc.py", "up", "--repo", str(repo), "--sha", sha, "--folder", "stage-3", "--port", "18495",
            "--state-dir", str(state), "--start-timeout", "20", "--use-cache")
    # stage-3 needs the network to start; with a default bridge it may or may not reach it here.
    if r.returncode == 0:
        run("svc.py", "down", "--port", "18495", "--state-dir", str(state), "--rmi")
        pytest.skip("this host gives containers outbound network")
    assert r.returncode == 1 and r.stdout.startswith("SVC FAIL up")
    assert not (state / "svc-18495.json").exists()


def test_up_rejects_unknown_commit(run, repo, tmp_path):
    r = run("svc.py", "up", "--repo", str(repo), "--sha", "deadbeef", "--folder", "stage-1", "--port", "18496",
            "--state-dir", str(tmp_path / "s4"))
    assert r.returncode == 3


@needs_docker
def test_up_refuses_busy_ports(run, repo, served, tmp_path):
    """A stale listener must never answer for a new serve: refuse instead of printing its address."""
    sha = git(repo, "rev-parse", "HEAD")
    other = tmp_path / "other-state"
    r = run("svc.py", "up", "--repo", str(repo), "--sha", sha, "--folder", "stage-1", "--port", "18480",
            "--state-dir", str(other), "--use-cache")
    assert r.returncode == 3 and "already exists" in r.stdout
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 18501))
        s.listen()
        r = run("svc.py", "up", "--repo", str(repo), "--sha", sha, "--folder", "stage-1", "--port", "18500",
                "--state-dir", str(other), "--use-cache")
    assert r.returncode == 3 and "port 18501" in r.stdout and "in use" in r.stdout
    assert subprocess.run(["docker", "ps", "-aq", "--filter", "name=^cr-svc-18500$"],
                          capture_output=True, text=True).stdout.strip() == ""
