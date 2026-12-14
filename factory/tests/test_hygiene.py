"""Phase 4: lint_mandates.py (A3) and secrets_scan.py (A12)."""

from __future__ import annotations

import pytest

from conftest import FACTORY, REPO

GENERIC = FACTORY / "banned_words.txt"
HEADER = "Harness: OpenCode\nModel: openrouter/org/model-1\n"


def lint(run, *paths, extra=()):
    return run("lint_mandates.py", *map(str, paths), "--banned", str(GENERIC), *extra)


# ---- lint_mandates -----------------------------------------------------------

def test_repo_mandates_are_clean(run):
    """CI guard: the committed mandates carry no banned vocabulary (A3, automated half)."""
    r = lint(run, *sorted((REPO / "mandates").glob("*.md")), extra=["--allow-placeholder"])
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("LINT PASS files=3 ")


def test_placeholder_model_fails_without_flag(run):
    r = lint(run, *sorted((REPO / "mandates").glob("*.md")))
    assert r.returncode == 1 and "model is still a placeholder" in r.stdout


@pytest.mark.parametrize("line,label", [
    ("Use Flask for this.", "flask"),
    ("Return the JSON body.", "json"),
    ("Send a POST to it.", "=POST"),
    ("Answer with 409 on conflict.", r"re:\b[1-5][0-9]{2}\b"),
    ("Write to /orders first.", "re:"),
    ("Fill the order_total field.", "re:"),
    ("Talk to the API endpoint.", "api"),
])
def test_banned_terms_detected(run, tmp_path, line, label):
    m = tmp_path / "seat.md"
    m.write_text(HEADER + "# Seat\n" + line + "\n")
    r = lint(run, m)
    assert r.returncode == 1 and f"{m}:4: banned {label}" in r.stdout


def test_ordinary_verbs_are_not_http_methods(run, tmp_path):
    m = tmp_path / "seat.md"
    m.write_text(HEADER + "- Post the report, then fix or delete the probe. Get the job.\n")
    assert lint(run, m).returncode == 0


def test_headers_required(run, tmp_path):
    m = tmp_path / "seat.md"
    m.write_text("Model: x\nHarness: y\n")
    r = lint(run, m)
    assert "first line must be 'Harness: <name>'" in r.stdout and "second line must be 'Model: <id>'" in r.stdout


def test_task_terms_are_never_printed(run, tmp_path):
    task = tmp_path / "banned_words.task.txt"
    task.write_text("# local only\nzorblax\n")
    m = tmp_path / "seat.md"
    m.write_text(HEADER + "Handle every zorblax carefully.\n")
    r = lint(run, m, extra=["--banned", str(task)])
    assert r.returncode == 1 and "banned task-term#1" in r.stdout and "zorblax" not in r.stdout
    assert "task_terms=1" in r.stdout


def test_header_lines_are_not_scanned(run, tmp_path):
    m = tmp_path / "seat.md"
    m.write_text("Harness: OpenCode\nModel: openrouter/qwen/qwen-coder-32b\nClean body.\n")
    assert lint(run, m).returncode == 0


def test_provider_and_effort_lines(run, tmp_path):
    m = tmp_path / "seat.md"
    m.write_text("Harness: OpenCode\nModel: a/b\nProvider: <who>\nEffort: high\nClean body.\n")
    r = lint(run, m)
    assert r.returncode == 1 and f"{m}:3: provider is still a placeholder" in r.stdout
    assert lint(run, m, extra=["--allow-placeholder"]).returncode == 0
    m.write_text("Harness: OpenCode\nModel: a/b\nProvider: Flask hosting\nEffort: high\nClean body.\n")
    assert lint(run, m).returncode == 0  # header lines name the setup and are not scanned


# ---- secrets_scan ------------------------------------------------------------

FAKE = {
    "github-token": "ghp_" + "A1b2C3d4E5" * 4,
    "openrouter-key": "sk-or-v1-" + "0a1b2c3d4e" * 5,
    "anthropic-key": "sk-ant-api03-" + "Zz9Yy8Xx7W" * 3,
    "aws-access-key": "AKIA" + "ABCDEFGHIJKLMNOP",
    "huggingface-token": "hf_" + "aB3dE5gH7j" * 4,
    # Built by concatenation so this source file never matches its own patterns.
    "private-key-block": "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc\n-----END OPENSSH " + "PRIVATE KEY-----",
    "assigned-secret": "api_" + 'key = "Q9w8E7r6T5y4U3i2O1"',
}


def test_repo_is_clean(run):
    r = run("secrets_scan.py", str(REPO))
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("name,value", list(FAKE.items()), ids=list(FAKE))
def test_patterns_found_and_never_printed(run, tmp_path, name, value):
    f = tmp_path / "room.json"
    f.write_text('{"text": "x"}\n' + value + "\n")
    r = run("secrets_scan.py", str(tmp_path))
    assert r.returncode == 1 and f"{f}:2 {name}" in r.stdout
    assert value not in r.stdout


def test_env_values_found_literally(run, tmp_path):
    secret = "plain-looking-value-without-shape"
    (tmp_path / "notes.txt").write_text(f"the key is {secret}\n")
    r = run("secrets_scan.py", str(tmp_path), env={"WARDEN_KEY": secret})
    assert r.returncode == 1 and "env:WARDEN_KEY" in r.stdout and secret not in r.stdout


def test_redact_rewrites_only_matches(run, tmp_path):
    token = FAKE["github-token"]
    f = tmp_path / "room.json"
    f.write_text('{"a": "before ' + token + ' after", "b": 1}\n')
    r = run("secrets_scan.py", str(tmp_path), "--redact")
    assert r.returncode == 0 and r.stdout.startswith("SECRETS REDACTED files=1 findings=1")
    assert f.read_text() == '{"a": "before [REDACTED] after", "b": 1}\n'
    assert run("secrets_scan.py", str(tmp_path)).returncode == 0


def test_code_and_placeholders_are_not_findings(run, tmp_path):
    (tmp_path / "x.py").write_text('st = {"token": secrets.token_hex(8)}\napi_key = "<from env>"\n'
                                   'token = $OPENROUTER_API_KEY\npassword: [REDACTED]\n')
    assert run("secrets_scan.py", str(tmp_path)).returncode == 0


def test_skips_git_and_binary(run, tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(FAKE["github-token"])
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01" + FAKE["github-token"].encode())
    assert run("secrets_scan.py", str(tmp_path)).returncode == 0


def test_git_worktree_scans_only_pushable_files(run, tmp_path):
    from conftest import git
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("cache/\n")
    (repo / "cache").mkdir()
    (repo / "cache" / "ids").write_text(FAKE["github-token"])
    (repo / "new.txt").write_text(FAKE["aws-access-key"])  # untracked, not ignored: would be pushed
    r = run("secrets_scan.py", str(repo))
    assert r.returncode == 1 and "new.txt:1 aws-access-key" in r.stdout and "cache" not in r.stdout
    assert run("secrets_scan.py", str(repo), "--all").returncode == 1
    (repo / "new.txt").unlink()
    assert run("secrets_scan.py", str(repo)).returncode == 0
    assert run("secrets_scan.py", str(repo), "--all").returncode == 1


# ---------------------------------------------------------------- browser_check (A15)

import shutil as _shutil
import subprocess as _subprocess


def _node_playwright() -> bool:
    node = _shutil.which("node")
    if not node:
        return False
    return _subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _node_playwright(), reason="no Playwright engine on this machine")
def test_browser_check_passes_with_an_engine(run):
    r = run("browser_check.py")
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("BROWSER PASS engine=") and "viewports=360,1280" in r.stdout


def test_browser_check_reports_fallback(run, tmp_path):
    r = run("browser_check.py", "--executable", str(tmp_path / "no-such-browser"))
    assert r.returncode == 1
    assert r.stdout.startswith("BROWSER UNAVAILABLE python:")
    assert "fallback: interface probes become plain HTTP probes" in r.stdout
