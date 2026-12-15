#!/usr/bin/env python3
"""svc.py: build a committed folder, run it, and hand out addresses only.

Spec §7, §9, AM-10, AM-15. Runs in the Foreman's workspace, which has Docker.

    svc.py up     --repo /factory/ws-builder --sha <commit> --folder stage-N --port 18080
                  [--bind 127.0.0.1] [--advertise-host NAME] [--control-port P]
                  [--container-port P] [--health-path /] [--start-timeout 60]
                  [--cpus 2] [--memory 2g] [--use-cache] [--state-dir logs]
    svc.py up     --dir <folder> --port 18080 ...         (serve a directory as-is; mutate.py)
    svc.py reset  --port 18080 [--state-dir logs]
    svc.py down   --port 18080 [--state-dir logs] [--rmi]
    svc.py status --port 18080 [--state-dir logs]

`up` builds exactly the committed folder (git archive, never the working tree)
with `docker build --no-cache`. It runs the image with the spec's limits on the
`cleanroom-serve` network, a bridge with IP masquerading off: the published port
still answers on the host, but the product has no outbound route, so it can
neither fetch at run time nor send what it is asked to anyone. It then
waits until the product answers HTTP. It then starts a small control listener
whose only job is `POST /<token>/reset`, which restarts the product from a clean
container (AM-10).

Output is the summary line, then exactly two lines for the Examiner:

    url=http://<advertise-host>:<port>
    reset=http://<advertise-host>:<control-port>/<token>/reset

Images carry the label cleanroom=svc; remove them all with
`docker image prune -a --filter label=cleanroom=svc`.

Build and run logs go to the state directory, never to the room. The serve id
to commit mapping is appended to <state-dir>/serves.json. The Examiner never
sees a commit id.

Exit codes: 0 ok, 1 build/start/health failure, 3 usage/IO error.
"""

from __future__ import annotations

import http.server
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import cleanroom_common as cc

CONTAINER_PREFIX = "cr-svc-"


# ------------------------------------------------------------------ helpers


def _run(cmd: list[str], log: Path | None = None, check: bool = True, timeout: float | None = None,
         input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout, input=input_bytes)
    if log is not None:
        with log.open("ab") as fh:
            fh.write(f"$ {' '.join(cmd)}\n".encode())
            fh.write(proc.stdout or b"")
            fh.write(proc.stderr or b"")
    if check and proc.returncode != 0:
        raise _Failed(f"{cmd[0]} {cmd[1] if len(cmd) > 1 else ''} failed (exit {proc.returncode})")
    return proc


class _Failed(Exception):
    """Build, start or health failure (exit 1)."""


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def state_path(state_dir: Path, port: int) -> Path:
    return Path(state_dir) / f"svc-{port}.json"


def _probe_host(bind: str) -> str:
    return "127.0.0.1" if bind in ("0.0.0.0", "") else bind


def wait_http(url: str, timeout: float, alive=lambda: True) -> float:
    """Wait until `url` returns any HTTP response. Returns seconds waited."""
    start = time.monotonic()
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return time.monotonic() - start
        except urllib.error.HTTPError:
            return time.monotonic() - start  # any HTTP status means the process answers
        except (urllib.error.URLError, ConnectionError, socket.timeout, OSError):
            pass
        if not alive():
            raise _Failed("container exited before answering")
        if time.monotonic() - start > timeout:
            raise _Failed(f"no HTTP answer within {timeout:g}s")
        time.sleep(0.25)


def container_running(name: str) -> bool:
    p = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True)
    return p.returncode == 0 and p.stdout.strip() == "true"


def exposed_port(image: str) -> int | None:
    p = subprocess.run(["docker", "image", "inspect", "-f", "{{json .Config.ExposedPorts}}", image],
                       capture_output=True, text=True)
    if p.returncode != 0 or p.stdout.strip() in ("", "null"):
        return None
    ports = [int(k.split("/")[0]) for k in json.loads(p.stdout)]
    return ports[0] if len(ports) == 1 else None


def export_commit_folder(repo: Path, sha: str, folder: str, dest: Path) -> Path:
    """Extract exactly `folder` as committed at `sha` into dest. Returns the folder path."""
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}|[\w./-]+", sha):
        raise cc.CliError(f"invalid commit: {sha!r}")
    if not re.fullmatch(r"[\w.-]+", folder) or folder in (".", ".."):
        raise cc.CliError(f"invalid folder name: {folder!r}")
    with cc.repo_mirror(repo) as mirror:  # never run git inside the Builder's repository
        rev = cc.mirror_git(mirror, "rev-parse", "--verify", f"{sha}^{{commit}}")
        if rev.returncode != 0:
            raise cc.CliError(f"commit {sha} not found in {repo}")
        full_sha = rev.stdout.strip()
        arch = cc.mirror_git(mirror, "archive", "--format=tar", full_sha, folder, text=False)
    if arch.returncode != 0:
        raise cc.CliError(f"folder {folder} not found at {full_sha[:12]}")
    with tarfile.open(fileobj=io.BytesIO(arch.stdout)) as tar:
        tar.extractall(dest, filter="data")
    out = dest / folder
    (dest / ".commit").write_text(full_sha + "\n")
    if not (out / "Dockerfile").is_file():
        raise _Failed(f"{folder} has no Dockerfile at {full_sha[:12]}")
    return out


# --------------------------------------------------------------- run / reset


SERVE_NETWORK = "cleanroom-serve"
# Pinned, so the Builder's tool rules and the audit can name it (they deny and flag 172.16.0.0/12);
# Docker's own choice can fall in 10/8 or 192.168/16 under custom address pools.
SERVE_SUBNET = "172.31.250.0/24"
_NO_EGRESS = "com.docker.network.bridge.enable_ip_masquerade"


def ensure_serve_network(log: Path | None = None) -> str:
    """The serve network: host port publishing works, outbound traffic has no route."""
    p = subprocess.run(["docker", "network", "inspect", "-f",
                        "{{json .Options}}|{{range .IPAM.Config}}{{.Subnet}} {{end}}", SERVE_NETWORK],
                       capture_output=True, text=True)
    if p.returncode == 0:
        raw_opts, _, subnets = (p.stdout or "").strip().partition("|")
        if subnets.split() != [SERVE_SUBNET]:
            raise _Failed(f"network {SERVE_NETWORK} is not on {SERVE_SUBNET}; remove it and retry")
        opts = json.loads(raw_opts or "{}") or {}
        if opts.get(_NO_EGRESS) == "false":
            return SERVE_NETWORK
        raise _Failed(f"network {SERVE_NETWORK} exists but allows outbound traffic; remove it and retry")
    _run(["docker", "network", "create", "--label", "cleanroom=svc", "-o", f"{_NO_EGRESS}=false",
          "--subnet", SERVE_SUBNET, SERVE_NETWORK], log)
    return SERVE_NETWORK


def run_container(st: dict, log: Path) -> None:
    subprocess.run(["docker", "rm", "-f", st["container"]], capture_output=True)
    cmd = ["docker", "run", "-d", "--rm", "--name", st["container"],
           "--network", ensure_serve_network(log),
           "-p", f"{st['bind']}:{st['port']}:{st['container_port']}",
           "--cpus", str(st["cpus"]), "--memory", st["memory"], "--label", "cleanroom=svc",
           st["image"]]
    _run(cmd, log)
    url = f"http://{_probe_host(st['bind'])}:{st['port']}{st['health_path']}"
    wait_http(url, st["start_timeout"], alive=lambda: container_running(st["container"]))


class _ControlHandler(http.server.BaseHTTPRequestHandler):
    server_version = "cleanroom-control"
    sys_version = ""

    def log_message(self, fmt, *args):
        self.server.log_line(fmt % args)

    def _send(self, code: int) -> None:
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):  # noqa: N802
        if self.path != f"/{self.server.token}/reset":
            return self._send(404)
        if not self.server.lock.acquire(blocking=False):
            return self._send(409)
        try:
            run_container(self.server.st, self.server.log)
            self.server.resets += 1
            return self._send(204)
        except Exception as exc:  # noqa: BLE001 - report as 503, never leak detail
            self.server.log_line(f"reset failed: {exc}")
            return self._send(503)
        finally:
            self.server.lock.release()

    def do_GET(self):  # noqa: N802
        return self._send(404)


def control_main(state_file: Path) -> int:
    st = json.loads(state_file.read_text())
    log = Path(st["log"])
    srv = http.server.ThreadingHTTPServer((st["bind"], st["control_port"]), _ControlHandler)
    srv.st, srv.token, srv.log, srv.lock, srv.resets = st, st["token"], log, threading.Lock(), 0

    def log_line(line: str) -> None:
        with log.open("a") as fh:
            fh.write(f"[control] {line}\n")

    srv.log_line = log_line
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    srv.serve_forever()
    srv.server_close()
    return 0


def _start_control(state_file: Path, st: dict) -> int:
    logf = open(st["log"], "ab")  # noqa: SIM115 - handed to the child
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_control",
                             "--state-file", str(state_file)],
                            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((_probe_host(st["bind"]), st["control_port"]), timeout=0.5):
                time.sleep(0.2)
                if proc.poll() is None:  # still alive, so the listener we reached is ours
                    return proc.pid
                break
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.1)
    raise _Failed("control listener did not start")


def _kill_control(pid: int | None) -> None:
    if not pid:
        return
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
        if b"_control" not in cmdline:
            return  # the pid was reused by something else
    except OSError:
        pass  # non-Linux or already gone; fall through to a best-effort kill
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    for _ in range(40):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)


# ------------------------------------------------------------------ commands


def _next_serve_id(state_dir: Path) -> tuple[str, Path, list]:
    path = state_dir / "serves.json"
    serves = json.loads(path.read_text()) if path.is_file() else []
    return f"s{len(serves) + 1:03d}", path, serves


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # ignore TIME_WAIT, catch listeners
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _preflight(args) -> None:
    """Refuse busy ports instead of printing an address that someone else answers."""
    control = args.control_port or args.port + 1
    name = f"{CONTAINER_PREFIX}{args.port}"
    existing = subprocess.run(["docker", "ps", "-aq", "--filter", f"name=^{name}$"],
                              capture_output=True, text=True).stdout.strip()
    if existing:
        raise cc.CliError(f"container {name} already exists (a serve from another state dir?); "
                          f"stop it or pick another --port")
    for port in (args.port, control):
        if not _port_free(args.bind, port):
            raise cc.CliError(f"port {port} on {args.bind} is in use; run `svc.py down --port {args.port}` "
                              f"with the right --state-dir, or pick another --port")


def cmd_up(args) -> int:
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    if args.bind == "0.0.0.0":
        print("WARNING binding 0.0.0.0 exposes the product on every interface (AM-15)", file=sys.stderr)
    if state_path(state_dir, args.port).exists():
        _down(state_dir, args.port)
    _preflight(args)

    serve_id, serves_path, serves = _next_serve_id(state_dir)
    log = state_dir / f"serve-{serve_id}.log"
    with tempfile.TemporaryDirectory(prefix="cr-build-") as tmp:
        if args.dir:
            context = Path(args.dir).resolve()
            if not (context / "Dockerfile").is_file():
                raise cc.CliError(f"{context} has no Dockerfile")
            label = re.sub(r"[^a-z0-9-]", "-", context.name.lower())
            ident = subprocess.run(["git", "hash-object", "--stdin"], input=str(context).encode(),
                                   capture_output=True).stdout.decode().strip()[:12] or "dir"
            image, commit = f"cr-{label}:{ident}", None
        else:
            if not (args.repo and args.sha and args.folder):
                raise cc.CliError("--repo, --sha and --folder are required (or use --dir)")
            context = export_commit_folder(Path(args.repo), args.sha, args.folder, Path(tmp))
            commit = (context.parent / ".commit").read_text().strip()
            label = re.sub(r"[^a-z0-9-]", "-", args.folder.lower())
            image = f"cr-{label}:{commit[:12]}"
        build = ["docker", "build", "--label", "cleanroom=svc", "-t", image, str(context)]
        if not args.use_cache:
            build.insert(2, "--no-cache")
        _run(build, log, timeout=args.build_timeout)

    cport = args.container_port or exposed_port(image) or args.port
    st = {"serve_id": serve_id, "image": image, "container": f"{CONTAINER_PREFIX}{args.port}",
          "bind": args.bind, "port": args.port, "container_port": cport,
          "control_port": args.control_port or args.port + 1, "token": secrets.token_hex(8),
          "advertise": args.advertise_host or _probe_host(args.bind), "health_path": args.health_path,
          "start_timeout": args.start_timeout, "cpus": args.cpus, "memory": args.memory,
          "log": str(log.resolve()), "control_pid": None}
    started = time.monotonic()
    sp = state_path(state_dir, args.port)
    try:
        run_container(st, log)
        ready = time.monotonic() - started
        sp.write_text(json.dumps(st, indent=2))
        st["control_pid"] = _start_control(sp, st)
        sp.write_text(json.dumps(st, indent=2))
    except _Failed:
        subprocess.run(["docker", "logs", st["container"]], stdout=log.open("ab"), stderr=subprocess.STDOUT)
        subprocess.run(["docker", "rm", "-f", st["container"]], capture_output=True)
        _kill_control(st.get("control_pid"))
        sp.unlink(missing_ok=True)
        raise

    serves.append({"serve_id": serve_id, "commit": commit, "folder": args.folder or str(args.dir),
                   "image": image, "port": args.port, "at": int(time.time())})
    serves_path.write_text(json.dumps(serves, indent=2))

    base = f"http://{st['advertise']}:{st['port']}"
    reset = f"http://{st['advertise']}:{st['control_port']}/{st['token']}/reset"
    cc.summary(f"SVC UP serve={serve_id} folder={args.folder or Path(args.dir).name} ready_in={ready:.1f}s")
    print(f"url={base}")
    print(f"reset={reset}")
    return cc.EXIT_OK


def _load_state(state_dir: Path, port: int) -> dict:
    sp = state_path(state_dir, port)
    if not sp.is_file():
        raise cc.CliError(f"nothing is served on port {port}")
    return json.loads(sp.read_text())


def _down(state_dir: Path, port: int, remove_image: bool = False) -> dict:
    st = _load_state(state_dir, port)
    _kill_control(st.get("control_pid"))
    subprocess.run(["docker", "rm", "-f", st["container"]], capture_output=True)
    if remove_image:  # only our own labelled image; a tag still used elsewhere is left alone
        subprocess.run(["docker", "image", "rm", st["image"]], capture_output=True)
    state_path(state_dir, port).unlink(missing_ok=True)
    return st


def cmd_down(args) -> int:
    st = _down(Path(args.state_dir), args.port, getattr(args, "rmi", False))
    cc.summary(f"SVC DOWN serve={st['serve_id']} port={args.port}{' image=removed' if args.rmi else ''}")
    return cc.EXIT_OK


def cmd_reset(args) -> int:
    st = _load_state(Path(args.state_dir), args.port)
    started = time.monotonic()
    run_container(st, Path(st["log"]))
    cc.summary(f"SVC RESET serve={st['serve_id']} ready_in={time.monotonic() - started:.1f}s")
    return cc.EXIT_OK


def cmd_status(args) -> int:
    st = _load_state(Path(args.state_dir), args.port)
    running = container_running(st["container"])
    cc.summary(f"SVC STATUS serve={st['serve_id']} running={'yes' if running else 'no'} port={args.port}")
    return cc.EXIT_OK if running else cc.EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="svc.py", description="Serve a committed folder; print addresses only.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up")
    up.add_argument("--repo")
    up.add_argument("--sha")
    up.add_argument("--folder")
    up.add_argument("--dir", help="serve this directory as-is instead of a commit")
    up.add_argument("--port", required=True, type=int)
    up.add_argument("--bind", default="127.0.0.1")
    up.add_argument("--advertise-host")
    up.add_argument("--control-port", type=int)
    up.add_argument("--container-port", type=int)
    up.add_argument("--health-path", default="/")
    up.add_argument("--start-timeout", type=float, default=60.0)
    up.add_argument("--build-timeout", type=float, default=1800.0)
    up.add_argument("--cpus", default="2")
    up.add_argument("--memory", default="2g")
    up.add_argument("--use-cache", action="store_true", help="development only: allow the build cache")
    for name in ("reset", "down", "status"):
        sp = sub.add_parser(name)
        sp.add_argument("--port", required=True, type=int)
    sub.choices["down"].add_argument("--rmi", action="store_true", help="also remove the served image")
    for sp in sub.choices.values():
        sp.add_argument("--state-dir", default="logs")
    ctl = sub.add_parser("_control")  # internal: the detached control listener
    ctl.add_argument("--state-file", required=True, type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "_control":
        return control_main(args.state_file)
    if not docker_available():
        raise cc.CliError("docker is not available")
    try:
        return {"up": cmd_up, "down": cmd_down, "reset": cmd_reset, "status": cmd_status}[args.cmd](args)
    except _Failed as exc:
        cc.summary(f"SVC FAIL {args.cmd} {exc} (see logs in {args.state_dir})")
        return cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
