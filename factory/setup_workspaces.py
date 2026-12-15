#!/usr/bin/env python3
"""setup_workspaces.py: lay out /factory for one run (spec §9, R1 steps 1–2).

    setup_workspaces.py --root /factory --repo <submission repo url or path> --human <name>
                        [--fresh] [--rotate-keys] [--factory-src <factory repo checkout>]

Creates (idempotent unless --fresh):

    <root>/ws-foreman/     mode 700. factory/ (all scripts), bin/fx, .keys/cleanroom.env
                           (FP_SALT, WARDEN_KEY), seats.json, logs/, rulings/, job/, opencode.jsonc
    <root>/ws-builder/     a fresh clone of the submission repo, plus opencode.jsonc
                           (kept out of git through .git/info/exclude)
    <root>/ws-examiner/    a new private probe repo: probes/, envelope/, factory/ (Examiner
                           tools only), bin/fx, .keys/cleanroom.env (FP_SALT only), opencode.jsonc
    --harness claude installs .claude/settings.json (the fallback) instead of opencode.jsonc.
    <root>/artifacts/fp/   fingerprint files: the Examiner writes, the Foreman reads through warden.py
    <root>/artifacts/checks/  stage_check.py runs: full logs for the Foreman, walled off from the Examiner
    <root>/kit/            with --kit: a copy of the event's kickoff kit (requirements, supplied checks).
                           The Foreman reads its requirements, the Examiner its requirements and
                           supplied checks; the Builder is walled off from it. --kit-python names the
                           interpreter that has the kit's own requirements installed; --track the track.

--fresh removes ws-builder, ws-examiner and artifacts first, as R1 requires: a fresh
product clone, an empty probe repo and new keys. ws-foreman logs are kept.
--rotate-keys generates new keys without touching anything else.

Seats run factory scripts through their workspace wrapper, for example
`bin/fx warden.py check ...`. The wrapper loads that workspace's keys, so no seat
ever types a key or needs it in its environment.

Exit codes: 0 ok, 1 a step failed, 3 usage/IO error.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import cleanroom_common as cc

HERE = Path(__file__).resolve().parent
EXAMINER_TOOLS = ["cleanroom_common.py", "fingerprint.py", "envelope.py", "probe_runner.py",
                  "probe-guide.md", "selftest.py", "browser_check.py", "stage_check.py"]
KIT_SKIP = {".git", ".venv", "venv", "runs", "__pycache__", "node_modules"}
BUILDER_TOOLS = ["selftest.py", "cleanroom_common.py"]

FX = """#!/bin/bash -p
# fx <script> [args...]: run a factory script with this workspace's keys loaded.
# Keys never appear on the command line or in the room. The script runs in a clean
# environment (env -i plus an allow-list) under the interpreter fixed at setup, so nothing the
# caller sets (PATH, PYTHONPATH, LD_PRELOAD, BASH_ENV ...) reaches a process that holds a key.
# -p (above): no functions, BASH_ENV, SHELLOPTS or BASHOPTS from the caller. Run through a
# shell instead (`bash -x bin/fx`, `bash bin/fx`, `. bin/fx`) it is not privileged and stops
# here, by a failed expansion that no imported function can intercept.
if [[ $- != *p* || ${BASH_SOURCE[0]} != "$0" ]]; then
  fx_refused=
  ${fx_refused:?bin/fx must be run directly as bin/fx, not through a shell}
fi
set +xv
set -euo pipefail
IFS=$' \t\n'
PATH="@PATH@"
case ${BASH_SOURCE[0]} in */*) here=${BASH_SOURCE[0]%/*} ;; *) here=. ;; esac
HERE="$(cd "$here/.." && pwd)"
script="${1:-}"
[[ -n $script ]] || { echo "USAGE fx <script> [args...]"; exit 3; }
shift
[[ $script =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "USAGE bad script name"; exit 3; }
path="$HERE/factory/$script"
[[ -f $path ]] || { echo "USAGE no such factory script: $script"; exit 3; }
run_env=("PATH=@PATH@")
for name in HOME USER LOGNAME LANG LC_ALL LC_CTYPE TERM TMPDIR TZ XDG_RUNTIME_DIR \
            DOCKER_HOST DOCKER_CONFIG DOCKER_CONTEXT DOCKER_CERT_PATH DOCKER_TLS_VERIFY \
            DOCKER_DEFAULT_PLATFORM PLAYWRIGHT_BROWSERS_PATH NODE_PATH CLEAN_CHECK_PROBE_IMAGE \
            HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy \
            SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS; do
  [[ -n ${!name:-} ]] && run_env+=("$name=${!name}")
done
# the caller's CLEANROOM_* settings (probe URL, reset address), then this workspace's setup file
while IFS= read -r name; do
  [[ $name =~ ^CLEANROOM_[A-Z0-9_]+$ ]] && run_env+=("$name=${!name}")
done < <(compgen -e)
load() {  # name=value lines; only the names the pattern allows, values taken literally
  local file="$1" pattern="$2" line
  [[ -f $file ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^($pattern)=(.*)$ ]] || continue
    run_env+=("${BASH_REMATCH[1]}=${BASH_REMATCH[2]}")
  done < "$file"
}
load "$HERE/.cleanroom/env" "CLEANROOM_[A-Z0-9_]+"
# Only the scripts that use a key get the keys, and they are loaded last, so no setting
# above can replace them. Every other script runs without them.
case $script in
  warden.py|fingerprint.py|barrier_audit.py) load "$HERE/.keys/cleanroom.env" "FP_SALT|WARDEN_KEY" ;;
esac
case $script in
  *.py) exec /usr/bin/env -i "${run_env[@]}" "@PYTHON@" -E -s "$path" "$@" ;;
  *.sh) exec /usr/bin/env -i "${run_env[@]}" /bin/bash "$path" "$@" ;;
  *) echo "USAGE unsupported script type: $script"; exit 3 ;;
esac
"""


def fx_text() -> str:
    """bin/fx with this setup's interpreter and search path fixed in it."""
    path = os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin"
    for value in (sys.executable, path):
        if not value or any(c in value for c in "\n\"$`\\"):
            raise cc.CliError(f"cannot fix {value!r} into bin/fx")
    return FX.replace("@PYTHON@", sys.executable).replace("@PATH@", path)


# Command cards: one per seat, written to the workspace as COMMANDS.md. Generic: no task words.
CARDS = {
    "foreman": """# Command card: Foreman
Run every factory script through `bin/fx`, which loads this workspace's keys.
This card and each script's `--help` are all you need: do not read the factory scripts' source, which only costs time and context.
Never print, cat or echo anything under .keys or {root}/artifacts.

| Step | Command |
|---|---|
| Check a draft ticket (stdin) | `bin/fx warden.py check --ticket - --requirements job/requirements.md --fingerprints {root}/artifacts/fp` (post the stamped line it prints as `[TICKET] <stamped line>`) |
| Verify a stamped ticket | `bin/fx warden.py verify --ticket -` |
| Serve a handed-off commit | `bin/fx svc.py up --repo {root}/ws-builder --sha <commit> --folder stage-N --port 18080 --advertise-host <address the Examiner can reach>` |
| Reset / stop / status | `bin/fx svc.py reset --port 18080`, `bin/fx svc.py down --port 18080`, `bin/fx svc.py status --port 18080` |
| Clean build check | `bin/fx clean_check.sh {root}/ws-builder stage-N --ref <commit>` |
| Ratchet before acceptance | `bin/fx ratchet.py check --repo {root}/ws-builder --upto N --counts "1:x/y,..."` |
| Freeze an accepted folder | `bin/fx ratchet.py freeze --repo {root}/ws-builder --folder stage-N` |
| Audit the exported room | `bin/fx barrier_audit.py --transcript room.json --seats seats.json --fingerprints-dir {root}/artifacts/fp` |
| Read a supplied-check run | `{root}/artifacts/checks/<run>/` (the run id is in the Examiner's STAGE CHECK line) |
| Requirements in the event kit | `{root}/kit/` (open a milestone's material only when that milestone starts) |

Send the Examiner only the `url=` and `reset=` lines that `svc.py up` prints. Never a commit id.
""",
    "examiner": """# Command card: Examiner
Run every factory script through `bin/fx`, which loads this workspace's keys.
This card and each script's `--help` are all you need: do not read the factory scripts' source, which only costs time and context.
Never print, cat or echo anything under .keys.

| Step | Command |
|---|---|
| Probe guide | `factory/probe-guide.md` |
| Split milestone N | `bin/fx envelope.py split --probes probes --milestone N --ratio <sealed ratio>` (the seed is always N) |
| Commit the split, get the hash line | `git add -A && git commit -m "probes mN" && bin/fx envelope.py commit --probes probes --milestone N` |
| Fingerprint the probes | `bin/fx fingerprint.py export --probes probes --requirements <requirements file> --out {root}/artifacts/fp/mN.bin` |
| Run the working set | `bin/fx probe_runner.py run --probes probes --url <url> --reset <reset> --list envelope/mN.working` |
| Re-check milestone N | the same command with `--milestone N`; report pass counts only |
| Open the sealed set (once) | `bin/fx envelope.py open --probes probes --milestone N --expect <posted sha256> --url <url> --reset <reset>` |
| Wall self-test | `bin/fx selftest.py --role examiner --root {root} --url <url>` |
| Browser check (interface probes) | `bin/fx browser_check.py --expect-offline` |
| Supplied checks for milestone N (each handoff) | `bin/fx stage_check.py --stage N` |
| Supplied checks, as judged (before closing N) | `bin/fx stage_check.py --stage N --final` |

stage_check.py runs the job's supplied check command on the committed work and prints results only.
Post its STAGE CHECK line and suite lines as they are. Never look for its logs.

Post only the `[SEALED-HASH]` and `[SEALED-OPEN]` lines and runner summaries. Never probe bodies.
""",
    "builder": """# Command card: Builder
The factory scripts in this repo belong to the factory, not to the product: do not read or change them.

| Step | Command |
|---|---|
| Design note template | `design/TEMPLATE.md` |
| Your own checks | whatever you write from the requirements, committed with the product |
| Wall self-test | `python3 .cleanroom/selftest.py --role builder --root {root}` |

Ports 18080 and 18081 are the factory's: never run anything on them or contact them. Run your own
server on any other port.

Hand off with: milestone, commit id, what changed, tickets addressed, what is unfinished.
""",
}

def sh(*cmd: str, cwd: Path | None = None) -> str:
    p = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        raise _Failed(f"{' '.join(cmd[:3])}: {p.stderr.strip()[:300]}")
    return p.stdout


class _Failed(Exception):
    pass


_ROOT: Path | None = None     # the factory root of the current setup run


def unlink_planted(path: Path) -> None:
    """Remove any symlink at path or between the factory root and it. A seat can plant one
    (`ln -s ../ws-examiner/probes .cleanroom`); setup would otherwise write, copy and chmod
    through it into another seat's workspace."""
    if _ROOT is None:
        chain = [path]
    else:
        try:
            rel = path.relative_to(_ROOT)
        except ValueError:
            return
        chain = [_ROOT.joinpath(*rel.parts[:i]) for i in range(1, len(rel.parts) + 1)]
    for p in chain:
        if p.is_symlink():
            p.unlink()
            return


def drop_links(tree: Path) -> None:
    """Remove every link inside tree. A seat that swaps one of its tools for a link
    (`.cleanroom/selftest.py -> ../ws-examiner/probes/p.py`) would otherwise have the next
    setup run copy over, and re-mode, the file the link points at."""
    if not tree.is_dir() or tree.is_symlink():
        return
    for top, dirs, files in os.walk(tree, followlinks=False):
        for name in dirs + files:
            p = Path(top) / name
            if p.is_symlink():
                p.unlink()


def write(path: Path, text: str, mode: int | None = None) -> None:
    unlink_planted(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode is not None:
        path.chmod(mode)


def make_writable(tree: Path) -> None:
    """Undo seal_readonly so a re-run can replace the tools or --fresh can remove them."""
    unlink_planted(tree)
    if not tree.exists():
        return
    for p in [tree, *tree.rglob("*")]:
        if p.is_symlink():
            continue
        p.chmod(p.stat().st_mode | stat.S_IWUSR | (stat.S_IXUSR if p.is_dir() else 0))


def seal_readonly(tree: Path) -> None:
    """Factory tools in a seat's workspace are read-only: a seat runs them, never edits them.
    (The seat's tool rules deny edits there too; the audit flags any attempt.)"""
    unlink_planted(tree)
    for p in [*tree.rglob("*"), tree]:
        if p.is_symlink():
            continue
        p.chmod(0o555 if p.is_dir() or p.suffix in (".sh",) else 0o444)


def remove_tree(tree: Path) -> None:
    if tree.is_symlink():
        tree.unlink()
        return
    make_writable(tree)
    shutil.rmtree(tree)


def copy_tools(src: Path, dest: Path, names: list[str] | None, seal: bool = True) -> None:
    """Copy factory tools into a seat's workspace. With seal=False the caller adds files
    (command card, mandate) to dest first and calls seal_readonly(dest) itself."""
    unlink_planted(dest)
    drop_links(dest)
    make_writable(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if names is None:
        ignore = shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "banned_words.task.txt")
        shutil.copytree(src, dest, dirs_exist_ok=True, ignore=ignore)
    else:
        for n in names:
            shutil.copy2(src / n, dest / n)
    if seal:
        seal_readonly(dest)


def exclude_locally(repo: Path, patterns: list[str]) -> None:
    info = repo / ".git" / "info" / "exclude"
    unlink_planted(info)
    info.parent.mkdir(parents=True, exist_ok=True)
    existing = info.read_text() if info.exists() else ""
    add = [p for p in patterns if p not in existing.splitlines()]
    if add:
        info.write_text(existing + ("" if existing.endswith("\n") or not existing else "\n") + "\n".join(add) + "\n")


def read_env_file(path: Path) -> dict[str, str]:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def write_keys(path: Path, values: dict[str, str]) -> None:
    """The key file is 0600 inside a 0700 directory from creation on."""
    body = "# Generated by setup_workspaces.py. Never commit, never paste into the room.\n"
    body += "".join(f"{k}={v}\n" for k, v in values.items())
    unlink_planted(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(body)
    os.replace(tmp, path)


def install_config(workdir: Path, role: str, root: Path, harness: str, opts: dict | None = None) -> str:
    """Copy the seat's harness config into its workdir, rewriting /factory to root.

    opts (all optional): models {role: id}, provider {name: provider block} (OpenCode only),
    mandates <dir holding foreman.md, builder.md, examiner.md> to attach as instructions.
    Returns the relative path written (kept out of git by the caller)."""
    opts = opts or {}
    if harness == "opencode":
        src, rel = HERE / "config" / f"opencode.{role}.jsonc", "opencode.jsonc"
    else:
        src, rel = HERE / "config" / f"claude.{role}.settings.json", ".claude/settings.json"
    if not src.is_file():
        raise cc.CliError(f"missing {src}")
    text = src.read_text().replace("/factory", str(root))
    header = "".join(l + "\n" for l in text.splitlines() if l.lstrip().startswith("//"))
    body = json.loads("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("//")))
    model = (opts.get("models") or {}).get(role)
    if model:
        body["model"] = model
    if harness == "opencode" and opts.get("provider"):
        body["provider"] = opts["provider"]
    if opts.get("mandates"):
        mandate = Path(opts["mandates"]) / f"{role}.md"
        if not mandate.is_file():
            raise cc.CliError(f"missing mandate {mandate}")
        copy = workdir / ".cleanroom" / "MANDATE.md"
        write(copy, mandate.read_text())
        if harness == "opencode":
            body["instructions"] = [str(copy)]
        else:
            write(workdir / ".claude" / "CLAUDE.md", mandate.read_text())
    write(workdir / rel, header + json.dumps(body, indent=2) + "\n")
    return rel


def parse_models(spec: str) -> dict[str, str]:
    out = {}
    for item in filter(None, (x.strip() for x in spec.split(","))):
        role, sep, model = item.partition("=")
        if not sep or role not in ("foreman", "builder", "examiner") or not model.strip():
            raise cc.CliError(f"--models takes role=provider/model,... (bad item {item!r})")
        out[role] = model.strip()
    return out


def setup(root: Path, repo: str, human: str, fresh: bool, rotate: bool,
          harness: str = "opencode", opts: dict | None = None) -> list[str]:
    global _ROOT
    notes: list[str] = []
    root.mkdir(parents=True, exist_ok=True)
    _ROOT = root.resolve() if not root.is_symlink() else root
    root = _ROOT
    wf, wb, we, fp = root / "ws-foreman", root / "ws-builder", root / "ws-examiner", root / "artifacts" / "fp"

    if fresh:
        for d in (wb, we, root / "artifacts"):
            if d.exists():
                remove_tree(d)
        notes.append("fresh: removed ws-builder, ws-examiner, artifacts")

    # keys: kept unless fresh/rotate
    old = read_env_file(wf / ".keys" / "cleanroom.env")
    if fresh or rotate or not old.get("FP_SALT") or not old.get("WARDEN_KEY"):
        keys = {"FP_SALT": secrets.token_hex(32), "WARDEN_KEY": secrets.token_hex(32)}
        notes.append("keys: generated")
    else:
        keys = {"FP_SALT": old["FP_SALT"], "WARDEN_KEY": old["WARDEN_KEY"]}
        notes.append("keys: kept")

    # foreman
    wf.mkdir(parents=True, exist_ok=True)
    wf.chmod(0o700)
    copy_tools(HERE, wf / "factory", None)
    make_writable(wf / "bin")
    write(wf / "bin" / "fx", fx_text(), 0o555)
    write_keys(wf / ".keys" / "cleanroom.env", keys)
    for d in ("logs", "job", "rulings"):
        unlink_planted(wf / d)
        (wf / d).mkdir(exist_ok=True)
    unlink_planted(wf / "rulings" / "RULINGS.md")
    if not (wf / "rulings" / "RULINGS.md").exists():
        shutil.copy2(HERE / "templates" / "RULINGS.md", wf / "rulings" / "RULINGS.md")
    seats = {"Foreman": {"role": "foreman", "workdir": str(wf)},
             "Builder": {"role": "builder", "workdir": str(wb)},
             "Examiner": {"role": "examiner", "workdir": str(we)},
             human: "human"}
    write(wf / "seats.json", json.dumps(seats, indent=2) + "\n")
    make_writable(wf / ".cleanroom")
    install_config(wf, "foreman", root, harness, opts)
    write(wf / "COMMANDS.md", CARDS["foreman"].format(root=root))
    if (wf / ".cleanroom").exists():
        seal_readonly(wf / ".cleanroom")

    # builder: fresh clone of the submission repo
    if not (wb / ".git").exists():
        if wb.exists() and any(wb.iterdir()):
            raise cc.CliError(f"{wb} exists and is not a git clone; use --fresh")
        sh("git", "clone", "--quiet", repo, str(wb))
        notes.append("ws-builder: cloned")
    else:
        notes.append("ws-builder: existing clone kept")
    wb.chmod(0o700)
    # .cleanroom holds the Builder's tools, card and mandate copy. It is sealed read-only at the
    # end, so a re-run (any user, not only root) first makes it writable again.
    make_writable(wb / ".cleanroom")
    cfg = install_config(wb, "builder", root, harness, opts)
    copy_tools(HERE, wb / ".cleanroom", BUILDER_TOOLS, seal=False)
    write(wb / ".cleanroom" / "COMMANDS.md", CARDS["builder"].format(root=root))
    seal_readonly(wb / ".cleanroom")
    exclude_locally(wb, [cfg, ".cleanroom/", ".claude/"])

    # examiner: private probe repo
    if not (we / ".git").exists():
        we.mkdir(parents=True, exist_ok=True)
        sh("git", "init", "--quiet", str(we))
        notes.append("ws-examiner: new probe repo")
    we.chmod(0o700)
    for d in ("probes", "envelope"):
        unlink_planted(we / d)
        (we / d).mkdir(exist_ok=True)
        keep = we / d / ".gitkeep"
        unlink_planted(keep)
        keep.touch()
    copy_tools(HERE, we / "factory", EXAMINER_TOOLS)
    make_writable(we / "bin")
    write(we / "bin" / "fx", fx_text(), 0o555)
    write_keys(we / ".keys" / "cleanroom.env", {"FP_SALT": keys["FP_SALT"]})
    make_writable(we / ".cleanroom")
    cfg = install_config(we, "examiner", root, harness, opts)
    write(we / "COMMANDS.md", CARDS["examiner"].format(root=root))
    if opts.get("kit"):
        kit = root / "kit"
        if kit.exists():
            remove_tree(kit)
        shutil.copytree(Path(opts["kit"]), kit, ignore=lambda _d, names: [n for n in names if n in KIT_SKIP])
        env = {"CLEANROOM_KIT": str(kit), "CLEANROOM_KIT_PYTHON": str(opts.get("kit_python") or "python3"),
               "CLEANROOM_RESULT_REPO": str(wb), "CLEANROOM_TRACK": opts.get("track") or "",
               "CLEANROOM_CHECKS_DIR": str(root / "artifacts" / "checks")}
        if any("\n" in v or "\r" in v for v in env.values()):
            raise cc.CliError("kit settings must be single-line")
        make_writable(we / ".cleanroom")
        write(we / ".cleanroom" / "env", "".join(f"{k}={v}\n" for k, v in env.items()))
        notes.append(f"kit: copied to {kit}")
    if (we / ".cleanroom").exists():
        seal_readonly(we / ".cleanroom")  # mandate copy and kit settings: read by fx, never edited
    exclude_locally(we, [".keys/", ".cleanroom/", ".claude/", cfg])

    fp.mkdir(parents=True, exist_ok=True)
    (root / "artifacts" / "checks").mkdir(parents=True, exist_ok=True)
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="setup_workspaces.py", description="Create the per-seat workspaces.")
    parser.add_argument("--root", type=Path, default=Path("/factory"))
    parser.add_argument("--repo", required=True, help="submission repo URL or path to clone into ws-builder")
    parser.add_argument("--human", required=True, help="the human's display name in the room")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--rotate-keys", action="store_true")
    parser.add_argument("--harness", choices=["opencode", "claude"], default="opencode")
    parser.add_argument("--models", default="", help="foreman=prov/model,builder=...,examiner=...")
    parser.add_argument("--provider-config", type=Path, help="JSON: OpenCode provider block(s) to merge in")
    parser.add_argument("--kit", type=Path, help="the event's kickoff kit checkout, copied to <root>/kit")
    parser.add_argument("--kit-python", type=Path, help="python with the kit's requirements installed")
    parser.add_argument("--track", default="", help="the event track the supplied checks run")
    parser.add_argument("--attach-mandates", type=Path, metavar="DIR",
                        help="attach DIR/<role>.md as each seat's instructions (BAND does this itself)")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w .@-]{1,64}", args.human):
        raise cc.CliError("--human must be a plain display name")
    root = args.root.resolve()
    try:
        opts = {"models": parse_models(args.models),
                "provider": cc.load_json_file(args.provider_config) if args.provider_config else None,
                "mandates": args.attach_mandates, "kit": args.kit, "track": args.track,
                "kit_python": args.kit_python.absolute() if args.kit_python else None}
        if args.kit and not (args.kit / "harness").is_dir():
            raise cc.CliError("--kit must be the event's kickoff kit (it has a harness/ folder)")
        if args.kit and not re.fullmatch(r"[a-z0-9_-]+", args.track or ""):
            raise cc.CliError("--kit needs --track <name>")
        notes = setup(root, args.repo, args.human, args.fresh, args.rotate_keys, args.harness, opts)
    except _Failed as exc:
        cc.summary(f"SETUP FAIL {exc}")
        return cc.EXIT_FAIL
    cc.summary(f"SETUP OK root={root} " + "; ".join(notes))
    print(f"foreman workdir:  {root / 'ws-foreman'}")
    print(f"builder workdir:  {root / 'ws-builder'}")
    print(f"examiner workdir: {root / 'ws-examiner'}")
    print("next: docs/SEATS.md (BAND agent fields), then run selftest.py from each seat")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
