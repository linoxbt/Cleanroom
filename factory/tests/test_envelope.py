"""Phase 2: envelope.py (acceptance A8) and probe_runner.py."""

from __future__ import annotations

import hashlib
import json
import re

import pytest

import cleanroom_common as cc
import envelope
from conftest import FAILING, PASSING, STATEFUL, write_probe


@pytest.fixture
def suite(tmp_path):
    probes = tmp_path / "probes"
    for i in range(1, 11):
        write_probe(probes, f"P-1-{i}", PASSING if i != 4 else FAILING, req=f"R-1.{i}")
    return tmp_path


def env_cmd(run, ws, *args):
    return run("envelope.py", *args, "--probes", str(ws / "probes"), "--state", str(ws / "envelope"))


def split_commit(run, ws, m=1, ratio="0.30"):
    r = env_cmd(run, ws, "split", "--milestone", str(m), "--ratio", ratio)
    assert r.returncode == 0, r.stdout + r.stderr
    c = env_cmd(run, ws, "commit", "--milestone", str(m))
    assert c.returncode == 0, c.stdout + c.stderr
    line = c.stdout.splitlines()[1]
    assert line.startswith("[SEALED-HASH] milestone=")
    return re.search(r"sha256=([0-9a-f]{64})", line).group(1)


# ---- split ------------------------------------------------------------------

def test_sealed_choice_is_deterministic_and_clamped():
    ids = [f"P-1-{i}" for i in range(10)]
    a = envelope.sealed_choice(ids, 0.3, 1)
    assert a == envelope.sealed_choice(list(reversed(ids)), 0.3, 1)
    assert len(a) == 3
    assert envelope.sealed_choice(ids, 0.3, 2) != a
    assert len(envelope.sealed_choice(["a", "b"], 0.01, 1)) == 1
    assert len(envelope.sealed_choice(["a", "b"], 0.99, 1)) == 1
    assert envelope.sealed_choice(["a"], 0.5, 1) == set()


def test_split_writes_lists_and_partition(run, suite):
    r = env_cmd(run, suite, "split", "--milestone", "1", "--ratio", "0.30")
    assert r.returncode == 0 and r.stdout.startswith("ENVELOPE SPLIT milestone=1 working=7 sealed=3")
    w = (suite / "envelope" / "m1.working").read_text().split()
    s = (suite / "envelope" / "m1.sealed").read_text().split()
    assert set(w).isdisjoint(s) and len(w) + len(s) == 10


def test_later_split_only_takes_unassigned_probes(run, suite):
    split_commit(run, suite, 1)
    for i in range(1, 6):
        write_probe(suite / "probes", f"P-2-{i}", PASSING)
    r = env_cmd(run, suite, "split", "--milestone", "2", "--ratio", "0.20")
    assert r.returncode == 0 and "working=4 sealed=1" in r.stdout
    m2 = (suite / "envelope" / "m2.working").read_text() + (suite / "envelope" / "m2.sealed").read_text()
    assert "P-1-" not in m2


def test_resplit_refused_after_commit(run, suite):
    split_commit(run, suite)
    r = env_cmd(run, suite, "split", "--milestone", "1", "--ratio", "0.50")
    assert r.returncode == 1 and "already committed" in r.stdout


# ---- commit -----------------------------------------------------------------

def test_commit_matches_shared_definition_and_refuses_twice(run, suite):
    digest = split_commit(run, suite)
    sealed = (suite / "envelope" / "m1.sealed").read_text().split()
    files = {f.name: f for f in (suite / "probes").iterdir()}
    entries = [(pid, files[f"{pid.lower().replace('-', '_')}.py"].read_bytes()) for pid in sealed]
    assert digest == cc.sealed_commit_hash(1, 0.30, 1, entries)
    again = env_cmd(run, suite, "commit", "--milestone", "1")
    assert again.returncode == 1 and "already committed" in again.stdout


# ---- open / verify: A8 -----------------------------------------------------

def test_open_once_reports_sealed_pass(run, suite, toy_server):
    digest = split_commit(run, suite)
    r = env_cmd(run, suite, "open", "--milestone", "1", "--expect", digest, "--url", toy_server["url"],
                "--working-pass", "6/7")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("ENVELOPE OPEN milestone=1 verified=yes sealed_pass=")
    assert f"[SEALED-OPEN] milestone=1  sha256={digest}  verified=yes" in r.stdout
    assert "working_pass=6/7" in r.stdout


def test_double_open_refused(run, suite, toy_server):
    digest = split_commit(run, suite)
    args = ("open", "--milestone", "1", "--expect", digest, "--url", toy_server["url"])
    assert env_cmd(run, suite, *args).returncode == 0
    second = env_cmd(run, suite, *args)
    assert second.returncode == 1 and "already opened" in second.stdout


def _sealed_file(ws):
    pid = (ws / "envelope" / "m1.sealed").read_text().split()[0]
    return ws / "probes" / f"{pid.lower().replace('-', '_')}.py"


@pytest.mark.parametrize("tamper", ["edit", "delete", "list"])
def test_tamper_detected_and_no_open_marker(run, suite, toy_server, tamper):
    digest = split_commit(run, suite)
    if tamper == "edit":
        f = _sealed_file(suite)
        f.write_text(f.read_text() + "\n# weakened\n")
    elif tamper == "delete":
        _sealed_file(suite).unlink()
    else:
        lst = suite / "envelope" / "m1.sealed"
        lst.write_text("\n".join(lst.read_text().split()[1:]) + "\n")
    r = env_cmd(run, suite, "open", "--milestone", "1", "--expect", digest, "--url", toy_server["url"])
    assert r.returncode == 1 and "TAMPERED" in r.stdout
    assert not (suite / "envelope" / "m1.opened").exists()


def test_open_with_wrong_expect_refused(run, suite, toy_server):
    split_commit(run, suite)
    r = env_cmd(run, suite, "open", "--milestone", "1", "--expect", "0" * 64, "--url", toy_server["url"])
    assert r.returncode == 1 and "TAMPERED" in r.stdout


def test_working_set_edits_do_not_affect_sealed_hash(run, suite):
    digest = split_commit(run, suite)
    wid = (suite / "envelope" / "m1.working").read_text().split()[0]
    f = suite / "probes" / f"{wid.lower().replace('-', '_')}.py"
    f.write_text(f.read_text() + "\n# fixed after a returned probe\n")
    r = env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest)
    assert r.returncode == 0 and r.stdout.startswith("ENVELOPE VERIFY OK")


def test_verify_after_the_fact(run, suite):
    digest = split_commit(run, suite)
    assert env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest).returncode == 0
    _sealed_file(suite).write_text("# id: X\n")
    assert env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest).returncode == 1


def test_open_with_external_runner(run, suite, toy_server):
    digest = split_commit(run, suite)
    runner = "python3 {probes}/../fake_runner.py {list}"
    (suite / "fake_runner.py").write_text("print('PROBES pass=2/3 by_milestone=1:2/3')\n")
    r = env_cmd(run, suite, "open", "--milestone", "1", "--expect", digest, "--url", toy_server["url"],
                "--runner", runner)
    assert r.returncode == 0 and "sealed_pass=2/3" in r.stdout


def test_bad_expect_format_is_usage_error(run, suite):
    r = env_cmd(run, suite, "verify", "--milestone", "1", "--expect", "XYZ")
    assert r.returncode == 3


# ---- probe_runner ----------------------------------------------------------

def test_runner_counts_by_milestone_and_reports_failures(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", PASSING, req="R-1.1", cls="startup")
    write_probe(probes, "P-1-2", FAILING, req="R-1.2", cls="validation")
    write_probe(probes, "P-2-1", PASSING)
    (probes / "helpers.py").write_text("X = 1\n")  # no header: not a probe
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"])
    assert r.returncode == 1
    lines = r.stdout.splitlines()
    assert lines[0] == "PROBES pass=2/3 by_milestone=1:1/2,2:1/1"
    assert lines[1] == "P-1-2 | R-1.2 | validation | the product did not answer as the requirement says"


def test_runner_resets_before_each_probe(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", STATEFUL)
    write_probe(probes, "P-1-2", STATEFUL)
    no_reset = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"])
    assert no_reset.stdout.startswith("PROBES pass=1/2")
    toy_server["server"].count = 0
    with_reset = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"],
                     "--reset", toy_server["reset"])
    assert with_reset.returncode == 0 and with_reset.stdout.startswith("PROBES pass=2/2")
    assert toy_server["server"].resets == 2


def test_runner_milestone_filter_and_list(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", PASSING)
    write_probe(probes, "P-2-1", PASSING)
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"], "--milestone", "1")
    assert r.stdout.startswith("PROBES pass=1/1 by_milestone=1:1/1")
    (tmp_path / "ids").write_text("P-2-1\n")
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"],
            "--list", str(tmp_path / "ids"))
    assert r.stdout.startswith("PROBES pass=1/1 by_milestone=2:1/1")


def test_runner_strips_secrets_from_probe_env(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", "sys.exit(1 if 'WARDEN_KEY' in os.environ or 'FP_SALT' in os.environ else 0)")
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"],
            env={"WARDEN_KEY": "k" * 40, "FP_SALT": "s" * 40})
    assert r.returncode == 0


def test_runner_unreachable_reset_is_usage_error(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", PASSING)
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"],
            "--reset", "http://127.0.0.1:9/reset", "--timeout", "2")
    assert r.returncode == 3


def test_runner_duplicate_ids_rejected(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", PASSING, name="a.py")
    write_probe(probes, "P-1-1", PASSING, name="b.py")
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"])
    assert r.returncode == 3 and "duplicate" in r.stdout


def test_runner_never_quotes_tracebacks(run, tmp_path, toy_server):
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", "assert False, 'expected secret-value-42 but got 7'")
    write_probe(probes, "P-1-2", "sys.exit(3)")
    r = run("probe_runner.py", "run", "--probes", str(probes), "--url", toy_server["url"])
    assert "secret-value-42" not in r.stdout
    assert "P-1-1 | R-1 | validation | probe raised AssertionError" in r.stdout
    assert "P-1-2 | R-1 | validation | probe failed with exit code 3" in r.stdout


def test_runner_accepts_a_relative_probe_dir(run, tmp_path, toy_server, monkeypatch):
    """The command card calls the runner with `--probes probes` from the workspace."""
    from conftest import PASSING, write_probe
    write_probe(tmp_path / "probes", "P-1-1", PASSING)
    r = run("probe_runner.py", "run", "--probes", "probes", "--url", toy_server["url"], cwd=tmp_path)
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("PROBES pass=1/1")


# ---- independent review finding M4 --------------------------------------------

def test_hand_picked_sealed_list_is_refused_at_commit(run, suite):
    r = env_cmd(run, suite, "split", "--milestone", "1", "--ratio", "0.30")
    assert r.returncode == 0
    sealed = suite / "envelope" / "m1.sealed"
    working = suite / "envelope" / "m1.working"
    s, w = sealed.read_text().split(), working.read_text().split()
    sealed.write_text("\n".join(sorted([w[0]] + s[1:])) + "\n")      # swap one probe in by hand
    working.write_text("\n".join(sorted([s[0]] + w[1:])) + "\n")
    c = env_cmd(run, suite, "commit", "--milestone", "1")
    assert c.returncode == 1 and "split rule" in c.stdout
    assert not (suite / "envelope" / "m1.commit").exists()


def test_the_seed_is_the_milestone_and_cannot_be_chosen(run, suite):
    r = run("envelope.py", "split", "--milestone", "1", "--ratio", "0.30", "--seed", "77",
            "--probes", str(suite / "probes"), "--state", str(suite / "envelope"))
    assert r.returncode == 3                                          # the flag is gone
    split_commit(run, suite)
    record = json.loads((suite / "envelope" / "m1.commit").read_text())
    assert record["seed"] == 1


def test_helper_files_are_frozen_by_the_commit(run, suite, toy_server):
    fixtures = suite / "probes" / "fixtures"
    fixtures.mkdir()
    (fixtures / "expected.json").write_text('{"total": 3}\n')
    digest = split_commit(run, suite)
    assert json.loads((suite / "envelope" / "m1.commit").read_text())["helpers"] == {
        "fixtures/expected.json": hashlib.sha256(b'{"total": 3}\n').hexdigest()}
    # review 2, B9: notes, hidden files and a later milestone's own folder may change freely
    (suite / "probes" / "INDEX.md").write_text("suite index, edited after the commit\n")
    (suite / "probes" / ".DS_Store").write_bytes(b"x")
    (suite / "probes" / "m2").mkdir()
    (suite / "probes" / "m2" / "later.json").write_text("{}\n")
    assert env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest).returncode == 0
    (fixtures / "sneaky.json").write_text("{}\n")                     # a new helper beside it is not
    r = env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest)
    assert r.returncode == 1 and "added after the commit" in r.stdout
    (fixtures / "sneaky.json").unlink()
    (fixtures / "expected.json").write_text('{"total": 4}\n')          # an existing one is not
    assert env_cmd(run, suite, "verify", "--milestone", "1", "--expect", digest).returncode == 1
    r = env_cmd(run, suite, "open", "--milestone", "1", "--expect", digest, "--url", toy_server["url"])
    assert r.returncode == 1 and "TAMPERED" in r.stdout


def test_no_helpers_keeps_the_hash_definition():
    entries = [("P-1-1", b"x")]
    assert cc.sealed_commit_hash(1, 0.3, 1, entries) == cc.sealed_commit_hash(1, 0.3, 1, entries, {})


def test_malformed_probe_id_is_refused_not_skipped(tmp_path):
    import probe_runner
    probes = tmp_path / "probes"
    write_probe(probes, "P-2-1", PASSING)
    (probes / "typo.py").write_text("# id: P-2-1x\n# requirement: R-1\nprint(1)\n")
    with pytest.raises(cc.CliError, match="typo.py"):
        probe_runner.discover(probes)
    (probes / "typo.py").write_text("# a helper module, no header\nX = 1\n")
    assert list(probe_runner.discover(probes)) == ["P-2-1"]
