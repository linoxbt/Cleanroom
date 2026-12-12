"""Shared fixtures. Puts factory/ on sys.path so tests import scripts as modules."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

FACTORY = Path(__file__).resolve().parents[1]
REPO = FACTORY.parent
if str(FACTORY) not in sys.path:
    sys.path.insert(0, str(FACTORY))

TEST_SALT = "s" * 16 + "0123456789abcdef0123456789abcdef"
TEST_KEY = "k" * 16 + "fedcba9876543210fedcba9876543210"


@pytest.fixture
def secrets_env(monkeypatch):
    monkeypatch.setenv("FP_SALT", TEST_SALT)
    monkeypatch.setenv("WARDEN_KEY", TEST_KEY)
    return {"FP_SALT": TEST_SALT, "WARDEN_KEY": TEST_KEY}


def run_script(script: str, *args: str, env: dict | None = None, cwd: Path | None = None,
               input: str | None = None) -> subprocess.CompletedProcess:
    """Run a factory script as the seats would: a separate process, real exit code."""
    full_env = {k: v for k, v in os.environ.items() if k not in ("FP_SALT", "WARDEN_KEY")}
    full_env.update(env or {})
    path = FACTORY / script
    cmd = [sys.executable, str(path), *args] if script.endswith(".py") else ["bash", str(path), *args]
    return subprocess.run(cmd, capture_output=True, text=True, env=full_env, cwd=cwd, input=input,
                          timeout=300)


@pytest.fixture
def run():
    return run_script
