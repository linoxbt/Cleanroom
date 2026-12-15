"""Phase 3: ratchet.py (structural checks, freeze, thresholds, claims-nothing)."""

from __future__ import annotations

import json
import os
import shutil

import pytest

import cleanroom_common as cc
from conftest import git, make_repo


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path, {"stage-1": "toy_app", "stage-2": "toy_app"})


def ratchet(run, repo, *args):
    return run("ratchet.py", *args, "--repo", str(repo), "--frozen", str(repo.parent / "frozen.json"))


def test_clean_repo_passes_with_diff_stats(run, repo):
    (repo / "stage-2" / "app.py").write_text((repo / "stage-2" / "app.py").read_text() + "\n# m2\n")
    git(repo, "commit", "-qam", "m2")
    r = ratchet(run, repo, "check", "--upto", "2")
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("RATCHET PASS upto=2 ref=HEAD problems=0 counts=not-provided")
    assert "diff stage-1 -> stage-2: 1 file changed" in r.stdout


def test_freeze_then_change_fails(run, repo):
    assert ratchet(run, repo, "freeze", "--folder", "stage-1").returncode == 0
    frozen = json.loads((repo.parent / "frozen.json").read_text())
    assert set(frozen["stage-1"]) == {"tree", "commit", "frozen_at"}
    (repo / "stage-1" / "app.py").write_text("changed\n")
    git(repo, "commit", "-qam", "edit frozen")
    r = ratchet(run, repo, "check", "--upto", "2")
    assert r.returncode == 1 and "stage-1: changed after freeze" in r.stdout


def test_freeze_is_idempotent_and_final(run, repo):
    assert ratchet(run, repo, "freeze", "--folder", "stage-1").returncode == 0
    again = ratchet(run, repo, "freeze", "--folder", "stage-1")
    assert again.returncode == 0 and "already frozen" in again.stdout
    (repo / "stage-1" / "RUN.md").write_text("x\n")
    git(repo, "commit", "-qam", "edit")
    refused = ratchet(run, repo, "freeze", "--folder", "stage-1")
    assert refused.returncode == 1 and "REFUSED" in refused.stdout


def test_uncommitted_changes_are_ignored(run, repo):
    assert ratchet(run, repo, "freeze", "--folder", "stage-1").returncode == 0
    (repo / "stage-1" / "app.py").write_text("dirty, not committed\n")
    assert ratchet(run, repo, "check", "--upto", "2").returncode == 0


def test_symlink_and_missing_files_fail(run, repo):
    os.symlink("app.py", repo / "stage-2" / "link.py")
    (repo / "stage-2" / "RUN.md").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "bad")
    r = ratchet(run, repo, "check", "--upto", "2")
    assert r.returncode == 1
    assert "stage-2: symlink stage-2/link.py" in r.stdout and "stage-2: missing RUN.md" in r.stdout


def test_submodule_fails(run, repo):
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{git(repo, 'rev-parse', 'HEAD')},stage-2/sub")
    git(repo, "commit", "-qm", "submodule")
    r = ratchet(run, repo, "check", "--upto", "2")
    assert r.returncode == 1 and "submodule" in r.stdout


def test_missing_stage_fails(run, repo):
    r = ratchet(run, repo, "check", "--upto", "3")
    assert r.returncode == 1 and "stage-3: missing at HEAD" in r.stdout


def test_counts_thresholds(run, repo):
    ok = ratchet(run, repo, "check", "--upto", "2", "--counts", "1:5/10,2:9/10")
    assert ok.returncode == 0 and "counts=1:5/10,2:9/10" in ok.stdout
    low_current = ratchet(run, repo, "check", "--upto", "2", "--counts", "1:10/10,2:8/10")
    assert low_current.returncode == 1 and "milestone 2 8/10 below 90%" in low_current.stdout
    low_earlier = ratchet(run, repo, "check", "--upto", "2", "--counts", "1:4/10,2:10/10")
    assert low_earlier.returncode == 1 and "milestone 1 4/10 below 50%" in low_earlier.stdout
    missing = ratchet(run, repo, "check", "--upto", "2", "--counts", "2:10/10")
    assert missing.returncode == 1 and "milestone 1 missing" in missing.stdout


def test_bad_counts_are_usage_errors(run, repo):
    assert ratchet(run, repo, "check", "--upto", "2", "--counts", "1:11/10").returncode == 3
    assert ratchet(run, repo, "check", "--upto", "2", "--counts", "one").returncode == 3


def test_claims_nothing_warning_does_not_fail(run, repo):
    r = ratchet(run, repo, "check", "--upto", "2", "--recheck", "2:12/12")
    assert r.returncode == 0
    assert "WARNING claims-nothing risk: stage-1 passes milestone 2 working set in full (12/12)" in r.stdout
    quiet = ratchet(run, repo, "check", "--upto", "2", "--recheck", "2:3/12")
    assert "WARNING" not in quiet.stdout


def test_freeze_rejects_bad_folder_names(run, repo):
    assert ratchet(run, repo, "freeze", "--folder", "../x").returncode == 3


def test_freeze_check_does_not_block_or_follow_links_in_the_worktree(tmp_path):
    # Review 3, B-7: a FIFO or a folder swapped for a link counts as a change, read safely
    import ratchet
    repo = tmp_path / "r"
    git(repo.parent, "init", "-q", str(repo))
    (repo / "stage-1").mkdir()
    for name in ("a.txt", "b.txt"):
        (repo / "stage-1" / name).write_text(name)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "s1")
    with cc.repo_mirror(repo) as mirror:
        assert ratchet.dirty_files(repo, mirror, "HEAD", "stage-1") == []
        (repo / "stage-1" / "a.txt").unlink()
        os.mkfifo(repo / "stage-1" / "a.txt")          # would hang a plain read
        assert ratchet.dirty_files(repo, mirror, "HEAD", "stage-1") == ["stage-1/a.txt"]
        outside = tmp_path / "outside"
        outside.mkdir()
        for name in ("a.txt", "b.txt"):
            (outside / name).write_text(name)            # identical bytes, but elsewhere
        shutil.rmtree(repo / "stage-1")
        (repo / "stage-1").symlink_to(outside)
        assert ratchet.dirty_files(repo, mirror, "HEAD", "stage-1") == ["stage-1/a.txt", "stage-1/b.txt"]
