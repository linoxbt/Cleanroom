"""Kick-off tools: task_terms.py (banned-word draft) and make_dispatch.py (the one human message)."""

from __future__ import annotations

import subprocess

import pytest

import lint_mandates
import make_dispatch as md
import task_terms as tt
from conftest import REPO

TASK = """# Orchard: a small fruit-tracking service

## Milestone 1: track crates
- R-1 A picker can log a crate with a `crate_id` and a weight. The service answers with a receipt.
- R-2 The `/crates` list shows every crate, heaviest first. Crates over 40 kilos go to Quarantine.
- R-3 A crate without a weight is refused, and nothing is stored. Use the CRATE_LIMIT setting.

## Milestone 2: orchard rows
- R-4 Each crate belongs to an orchard row. A row's crates can be listed. Rows use rowId values.
"""


def draft(tmp_path, task=TASK, **kw):
    vocab, _ = tt.seed_vocabulary(REPO, "HEAD")
    return tt.candidates(task, vocab, kw.get("min_len", 4), kw.get("min_count", 2))


def test_code_like_tokens_and_names_are_proposed(tmp_path):
    code, plain = draft(tmp_path)
    assert {"crate_id", "/crates", "CRATE_LIMIT", "rowId", "fruit-tracking"} <= set(code)
    assert {"crate", "crates", "orchard", "quarantine"} <= set(plain)  # plural forms listed; a name seen once


def test_generic_and_structural_words_are_never_proposed(tmp_path):
    code, plain = draft(tmp_path)
    everything = {t.lower() for t in code + plain}
    assert not everything & {"milestone", "service", "stored", "refused", "list", "answers", "values"}
    assert not any(t.startswith("R-") for t in code)  # requirement ids are structure


def test_draft_keeps_lint_and_seed_green_by_construction(tmp_path):
    code, plain = draft(tmp_path)
    terms_file = tmp_path / "banned_words.task.txt"
    terms_file.write_text("\n".join(code + plain) + "\n")
    terms = lint_mandates.load_banned(terms_file)
    assert len(terms) == len(code) + len(plain)
    for m in sorted((REPO / "mandates").glob("*.md")):
        assert lint_mandates.lint_file(m, terms, allow_placeholder=True) == []


def test_cli_writes_only_where_git_ignores(run, tmp_path):
    task = tmp_path / "task.md"
    task.write_text(TASK)
    p = run("task_terms.py", "--task", str(task), "--out", str(REPO / "docs" / "nope.txt"))
    assert p.returncode == 3 and "not ignored by git" in p.stdout
    assert not (REPO / "docs" / "nope.txt").exists()
    out = tmp_path / "terms.txt"  # outside any repo: fine
    p = run("task_terms.py", "--task", str(task), "--out", str(out))
    assert p.returncode == 0 and p.stdout.startswith("TERMS WRITTEN")
    assert "crate_id" not in p.stdout  # terms are counted, never printed
    assert "crate_id" in out.read_text()
    # this test file is in the seed, so its words come out commented, for a human to decide
    assert "# crate_id    <- also in a factory test file" in out.read_text()


def test_task_terms_file_is_gitignored():
    p = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", "factory/banned_words.task.txt"])
    assert p.returncode == 0


# ---- make_dispatch -----------------------------------------------------------


def test_dispatch_renders_the_template_with_the_task_verbatim():
    text = md.render(TASK, "Event", "https://x.org/t", [1, 2], "Foreman", 90, 0.3, None, "2026-12-14 17:05 UTC")
    assert text.startswith("@Foreman JOB\nSource: Event, task as published at https://x.org/t, retrieved 2026-12-14")
    assert TASK.strip("\n") in text
    assert "- Milestones to attempt: 1, 2." in text and "Sealed ratio: 0.30." in text
    assert "stage-1/ ... stage-2/ at the repo root" in text
    assert text.rstrip().endswith("before this dispatch: none.")


def test_dispatch_clarifications_go_in_verbatim():
    text = md.render(TASK, "E", "https://x.org", [1], "Foreman", 80, 0.3, "Q: a?\nA: yes.\n", "t")
    assert text.rstrip().endswith("before this dispatch: \nQ: a?\nA: yes.") and "stage-1/ at" in text


@pytest.mark.parametrize("spec,ok", [("1,2,3", True), ("2", True), ("1,3", True), ("3,1", False),
                                     ("0,1", False), ("a", False), ("", False), ("1,1", False)])
def test_milestone_parsing(spec, ok):
    if ok:
        assert md.parse_milestones(spec)
    else:
        with pytest.raises(Exception):
            md.parse_milestones(spec)


def test_folders_wording():
    assert md.folders([1]) == "stage-1/"
    assert md.folders([1, 2, 3]) == "stage-1/ ... stage-3/"
    assert md.folders([1, 3]) == "stage-1/, stage-3/"


def test_dispatch_cli(run, tmp_path):
    task = tmp_path / "task.md"
    task.write_text(TASK)
    out = tmp_path / "dispatch.md"
    base = ["--task", str(task), "--event", "E", "--url", "https://x.org/t", "--milestones", "1,2"]
    p = run("make_dispatch.py", *base, "--out", str(out))
    assert p.returncode == 0 and p.stdout.startswith("DISPATCH OK milestones=1,2 ratio=0.30 bar=90")
    assert out.read_text().startswith("@Foreman JOB")
    assert run("make_dispatch.py", *base, "--out", str(REPO / "docs" / "d.md")).returncode == 3
    assert run("make_dispatch.py", *base, "--out", str(out), "--ratio", "1.5").returncode == 3
    assert run("make_dispatch.py", *base[:-2], "--milestones", "2,1", "--out", str(out)).returncode == 3
