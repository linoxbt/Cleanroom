"""Phase 7: package_check.py on a synthetic submission repo."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from conftest import REPO

MIT = "MIT License\n\nCopyright (c) 2026 Mirror Labs\n\nPermission is hereby granted, free of charge...\n"


def mandate(role: str) -> str:
    text = (REPO / "mandates" / f"{role}.md").read_text().splitlines(keepends=True)
    text[1] = "Model: provider/small-model-1\n"
    text[2] = "Provider: an API host\n"
    text[3] = "Effort: default\n"
    return "".join(text)


@pytest.fixture
def package(tmp_path):
    repo = tmp_path / "submission"
    files = {
        "README.md": "# Cleanroom\n\nWritten by humans.\n",
        "FACTORY.md": "# FACTORY.md\n\n## 1. What Cleanroom is\n\nWritten.\n",
        "LICENSE": MIT, "room.json": '{"events": []}\n', "usage.json": '{"models": {}}\n',
        "design/DESIGN-1.md": "# DESIGN-1\n", "rulings/RULINGS.md": "# RULINGS\n",
        "reports/audit.txt": "AUDIT PASS messages_scanned=10 leaks=0 violations=0\n",
        "reports/clean_check.txt": "CLEAN_CHECK PASS folder=stage-1\n",
        "reports/ratchet.txt": "RATCHET PASS\n", "reports/metrics.json": "{}\n",
        "examiner-evidence/m1.commit": "{}\n", "docs/slides.pdf": "%PDF-1.4\n",
        "stage-1/Dockerfile": "FROM scratch\n", "stage-1/RUN.md": "# RUN\n",
        "stage-2/Dockerfile": "FROM scratch\n", "stage-2/RUN.md": "# RUN\n",
    }
    for role in ("foreman", "builder", "examiner"):
        files[f"mandates/{role}.md"] = mandate(role)
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    shutil.copytree(REPO / "factory", repo / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    return repo


def check(run, repo, *extra):
    return run("package_check.py", "--repo", str(repo), "--stages", "2", *extra)


def test_complete_package_passes(run, package):
    r = check(run, package)
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("PACKAGE PASS checks=7 failed=0")


@pytest.mark.parametrize("breakage,line", [
    (lambda p: (p / "room.json").unlink(), "FAIL files: missing room.json"),
    (lambda p: (p / "stage-2" / "RUN.md").unlink(), "FAIL stages: stage-2/RUN.md"),
    (lambda p: (p / "stage-3").mkdir(), "FAIL stages: unexpected stage-3"),
    (lambda p: (p / "FACTORY.md").write_text("# FACTORY.md\n<!-- cleanroom:template -->\n"),
     "FAIL templates: still the template: FACTORY.md"),
    (lambda p: (p / "mandates" / "builder.md").write_text((REPO / "mandates" / "builder.md").read_text()),
     "model is still a placeholder"),
    (lambda p: (p / "reports" / "audit.txt").write_text("AUDIT FAIL leaks=1\n"), "FAIL audit:"),
    (lambda p: (p / "LICENSE").write_text("Apache License\nVersion 2.0\n"), "FAIL licence: LICENSE missing or not MIT"),
    (lambda p: (p / "room.json").write_text('{"k": "WARDEN_KEY=' + "ab12" * 16 + '"}\n'), "FAIL secrets:"),
])
def test_package_failures(run, package, breakage, line):
    breakage(package)
    r = check(run, package)
    assert r.returncode == 1 and r.stdout.startswith("PACKAGE FAIL")
    assert line in r.stdout


def test_package_options(run, package):
    (package / "docs" / "slides.pdf").unlink()
    (package / "LICENSE").write_text("Apache License\nVersion 2.0\n")
    assert check(run, package).returncode == 1
    assert check(run, package, "--allow-missing", "slides", "--licence", "Apache-2.0").returncode == 0
    r = check(run, package, "--allow-missing", "slides", "--licence", "Apache-2.0",
              "--mandates-from", str(REPO / "mandates"))
    assert r.returncode == 1 and "differs from" in r.stdout  # source still has placeholder model lines
    assert run("package_check.py", "--repo", str(package / "nope"), "--stages", "1").returncode == 3
