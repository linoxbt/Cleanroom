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


# ---------------------------------------------------------------- toy server

import http.server
import threading


class _ToyHandler(http.server.BaseHTTPRequestHandler):
    """A tiny product stand-in: GET /health, GET /count, POST /bump, POST /<token>/reset."""

    def log_message(self, *a):  # keep test output clean
        pass

    def _send(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, b"ok")
        if self.path == "/count":
            return self._send(200, str(self.server.count).encode())
        return self._send(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/bump":
            self.server.count += 1
            return self._send(200, str(self.server.count).encode())
        if self.path == "/tok/reset":
            self.server.count = 0
            self.server.resets += 1
            return self._send(204)
        return self._send(404)


@pytest.fixture
def toy_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ToyHandler)
    srv.count = 0
    srv.resets = 0
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield {"url": base, "reset": base + "/tok/reset", "server": srv}
    srv.shutdown()
    srv.server_close()


PROBE_TEMPLATE = '''\
# id: {pid}
# requirement: {req}
# class: {cls}
# interpretation: none
import os, sys, urllib.request
base = os.environ["CLEANROOM_URL"]
{body}
'''


def write_probe(directory: Path, pid: str, body: str, req: str = "R-1", cls: str = "validation",
                name: str | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / (name or f"{pid.lower().replace('-', '_')}.py")
    p.write_text(PROBE_TEMPLATE.format(pid=pid, req=req, cls=cls, body=body))
    return p


PASSING = "urllib.request.urlopen(base + '/health').read()"
FAILING = "print('the product did not answer as the requirement says'); sys.exit(1)"
STATEFUL = ("urllib.request.urlopen(urllib.request.Request(base + '/bump', data=b'', method='POST'))\n"
            "n = int(urllib.request.urlopen(base + '/count').read())\n"
            "sys.exit(0 if n == 1 else 1)")


# ---------------------------------------------------------------- git + docker

import shutil

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GIT_ID = ["-c", "user.email=test@example.invalid", "-c", "user.name=test"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *GIT_ID, *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def make_repo(root: Path, stages: dict[str, str]) -> Path:
    """Create a git repo whose stage folders are copies of fixtures/<name>; commit it."""
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    for folder, fixture in stages.items():
        shutil.copytree(FIXTURES / fixture, repo / folder)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "seed")
    return repo


def _docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        return False
    return subprocess.run(["docker", "image", "inspect", "python:3.12-slim"], capture_output=True).returncode == 0


DOCKER = _docker_ok()
needs_docker = pytest.mark.skipif(not DOCKER, reason="docker daemon or python:3.12-slim image not available")
