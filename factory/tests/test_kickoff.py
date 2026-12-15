"""Kick-off tools: task_terms.py (banned-word draft) and make_dispatch.py (the one human message)."""

from __future__ import annotations

import json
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


def test_quoted_punctuation_is_not_a_term(tmp_path):
    task = TASK + "\n- R-5 Sort by weight`, then` by row; the reply reads \"(see `crate_id`.)\".\n"
    code, _ = draft(tmp_path, task)
    assert all(t[0].isalnum() or t[0] in "/_" for t in code), code
    assert not any(t.startswith(",") or "then" == t.lower() for t in code)
    assert "crate_id" in code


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


def test_vocabulary_terms_are_added_and_active(run, tmp_path):
    task = tmp_path / "task.md"
    task.write_text(TASK)
    vocab = tmp_path / "vocabulary.json"
    only = "zz" + "_offic" + "ial_only"        # built at run time: never literally in a factory file
    path = "/orch" + "ard/" + "rows"
    vocab.write_text(json.dumps(["crate_id", path, only, "cleanroom_common"]))
    out = REPO / "factory" / "banned_words.task.txt"
    saved = out.read_text() if out.exists() else None
    try:
        r = run("task_terms.py", "--task", str(task), "--vocabulary", str(vocab), "--out", str(out))
        assert r.returncode == 0 and "official=4 official_in_factory=1" in r.stdout, r.stdout
        text = out.read_text()
        official = text.split("organizers' own list")[1].splitlines()[1:]
        assert only in official and "re:" + path in official
        assert "crate_id" not in official          # already drafted above, listed once
        # a term the factory's code already used is not task vocabulary there: commented, flagged
        assert [l for l in official if l.startswith("#")] == [
            "# cleanroom_common    <- organizers' list, but already in factory code: check mandates by hand"]
        assert only not in r.stdout                 # terms are never printed
        vocab.write_text('{"not": "a list"}')
        assert run("task_terms.py", "--task", str(task), "--vocabulary", str(vocab), "--out", str(out)).returncode == 3
    finally:
        if saved is None:
            out.unlink(missing_ok=True)
        else:
            out.write_text(saved)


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
        with pytest.raises(md.cc.CliError):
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


def test_staged_dispatch_names_files_never_pastes_them(run, tmp_path):
    spec = tmp_path / "spec"
    spec.mkdir()
    for n in (1, 2):
        (spec / f"stage-{n}.md").write_text(f"# Stage {n}\nSECRET-REQUIREMENT-TEXT-{n}\n")
    notes = tmp_path / "notes.md"
    notes.write_text("- Run one check at a time.\n")
    out = tmp_path / "dispatch.md"
    base = ["--spec-dir", str(spec), "--track", "orchard", "--repo", "/factory/ws-builder",
            "--event", "E", "--url", "https://x.org/kit", "--milestones", "1,2", "--out", str(out)]
    p = run("make_dispatch.py", *base, "--notes", str(notes))
    assert p.returncode == 0 and p.stdout.startswith("DISPATCH OK staged milestones=1,2"), p.stdout
    text = out.read_text()
    assert text.startswith("@Foreman JOB") and "Track: orchard" in text
    assert "SECRET-REQUIREMENT-TEXT" not in text            # named, not pasted
    import hashlib
    sha = hashlib.sha256((spec / "stage-2.md").read_bytes()).hexdigest()
    assert f"- Milestone 2: {spec / 'stage-2.md'} (sha256 {sha})" in text
    assert "Result repository: /factory/ws-builder" in text and "stage-1/ ... stage-2/" in text
    assert "Further instructions\n- Run one check at a time." in text
    assert "Public clarifications published by the organizers before this dispatch: none." in text
    # missing file, missing track, relative repo, and mixing modes are usage errors
    assert run("make_dispatch.py", *base[:-4], "--milestones", "1,3", "--out", str(out)).returncode == 3
    assert run("make_dispatch.py", *[a for a in base if a not in ("--track", "orchard")]).returncode == 3
    bad_repo = [("relative/repo" if a == "/factory/ws-builder" else a) for a in base]
    assert run("make_dispatch.py", *bad_repo).returncode == 3
    task = tmp_path / "task.md"
    task.write_text(TASK)
    assert run("make_dispatch.py", "--task", str(task), "--track", "x", *base[4:]).returncode == 3
