"""rehearsal/room.py, the BAND stand-in, driven by a fake `opencode` on PATH (no models)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOM = REPO / "rehearsal" / "room.py"
MODEL = "fake/model-1"

FAKE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    """Fake opencode: answers `debug config`, `run --print-logs` and `run --format json`."""
    import json, os, sys
    from pathlib import Path
    args = sys.argv[1:]
    cwd = Path(os.getcwd())
    cfg_file = cwd / "opencode.jsonc"
    cfg = json.loads("\n".join(l for l in cfg_file.read_text().splitlines() if not l.lstrip().startswith("//"))) \
        if cfg_file.exists() else {}
    # what real OpenCode does: the project directory comes from $PWD
    pwd_cfg = Path(os.environ.get("PWD", "/")) / "opencode.jsonc"
    model = cfg.get("model") if pwd_cfg == cfg_file else "default/other-model"
    if args[:2] == ["debug", "config"]:
        print(json.dumps(cfg)); sys.exit(0)
    if "--print-logs" in args:
        print(f"level=INFO message=created id=ses_x slug=a directory={os.environ.get('PWD')} x=y")
        prov, mod = model.split("/", 1)
        print(f"level=INFO message=stream providerID={prov} modelID={mod} session.id=ses_x small=false agent=build")
        sys.stdout.flush(); sys.exit(0)
    if "FP_SALT" in os.environ or "WARDEN_KEY" in os.environ:
        print(json.dumps({"type": "error", "error": {"data": {"message": "keys leaked into seat env"}}})); sys.exit(0)
    prompt = args[-1]
    role = cwd.name.replace("ws-", "")
    log = cwd / ".fake-turns"
    n = int(log.read_text()) + 1 if log.exists() else 1
    log.write_text(str(n))
    sid = f"ses_{role}"
    def ev(t, **part):
        print(json.dumps({"type": t, "sessionID": sid, "timestamp": 1000 + n, "part": part}))
    if "-s" in args and args[args.index("-s") + 1] != sid:
        print(json.dumps({"type": "error", "error": {"data": {"message": "wrong session"}}})); sys.exit(0)
    quota = cwd / ".fake-quota"   # fail this many calls with a rolling-quota 429, after opening the session
    if quota.exists() and int(quota.read_text()) > 0:
        quota.write_text(str(int(quota.read_text()) - 1))
        ev("step_start")
        print(json.dumps({"type": "error", "sessionID": sid, "error": {"name": "APIError", "data": {
            "message": "The rolling token quota has been reached.", "statusCode": 429, "isRetryable": True}}}))
        sys.exit(0)
    hang = cwd / ".fake-hang"     # hang this many calls (the router's turn timeout must fire)
    if hang.exists() and int(hang.read_text()) > 0:
        hang.write_text(str(int(hang.read_text()) - 1))
        ev("step_start"); sys.stdout.flush()
        import time; time.sleep(60)
    (cwd / ".fake-prompts").open("a").write(json.dumps({"s": "-s" in args, "prompt": prompt[:80]}) + "\n")
    ev("step_start")
    ev("tool_use", tool="bash", state={"status": "completed", "input": {"command": "pwd"}, "output": str(cwd)})
    if role == "foreman" and "JOB" in prompt:
        reply = "Starting.\n@Builder please build milestone 1.\n@Examiner please write probes for milestone 1."
    elif role == "builder" and "mentioned no other seat" not in prompt and n == 1:
        reply = "Working on it."            # no mention: the router must nudge once
    elif role == "builder":
        reply = "@Foreman HANDOFF milestone 1 done."
    elif role == "foreman":
        reply = "@Lino FINAL-REPORT milestone 1 accepted."
    else:
        reply = "@Foreman nothing to do."
    ev("text", text=reply)
    ev("step_finish", reason="stop", tokens={"input": 100, "output": 10, "reasoning": 5, "cache": {"read": 50}}, cost=0)
''').lstrip()


def make_root(tmp: Path) -> Path:
    root = tmp / "factory"
    seats = {}
    for name, role in (("Foreman", "foreman"), ("Builder", "builder"), ("Examiner", "examiner")):
        wd = root / f"ws-{role}"
        wd.mkdir(parents=True)
        perm = {"external_directory": {"*": "deny"}, "bash": {"*": "allow"}}
        (wd / "opencode.jsonc").write_text("// seat\n" + json.dumps({"model": MODEL, "permission": perm}))
        seats[name] = {"role": role, "workdir": str(wd)}
    seats["Lino"] = "human"
    (root / "ws-foreman" / "seats.json").write_text(json.dumps(seats))
    return root


def run_room(tmp: Path, root: Path, dispatch: str = "@Foreman JOB\ntoy\n", extra_env=None, extra_args=(),
             turn_timeout: str = "30"):
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "opencode"
    fake.write_text(FAKE.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
    fake.chmod(0o755)
    (tmp / "dispatch.md").write_text(dispatch)
    out = tmp / "room.json"
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "FP_SALT": "s", "WARDEN_KEY": "k",
           "PWD": str(tmp), **(extra_env or {})}
    p = subprocess.run([sys.executable, str(ROOM), "--root", str(root), "--dispatch", str(tmp / "dispatch.md"),
                        "--out", str(out), "--turn-timeout", turn_timeout, "--retry-base", "0",
                        *(extra_args or ("--max-turns", "10"))],
                       capture_output=True, text=True, env=env, cwd=tmp, timeout=120)
    return p, out


def test_full_loop_routes_by_mention_and_stops_on_final_report(tmp_path):
    root = make_root(tmp_path)
    p, out = run_room(tmp_path, root)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "PREFLIGHT OK" in p.stdout and "ROOM DONE reason=FINAL-REPORT" in p.stdout
    events = json.loads(out.read_text())["events"]
    msgs = [(e["sender"], e["text"]) for e in events if e["kind"] == "message"]
    senders = [s for s, _ in msgs]
    assert senders[0] == "Lino" and "Examiner" in senders
    foreman = [e for e in events if e["kind"] == "message" and e["sender"] == "Foreman"]
    assert foreman[0]["mentions"] == ["Builder"] and foreman[1]["mentions"] == ["Examiner"]  # one reply, two messages
    assert "usage" in foreman[0] and "usage" not in foreman[1]  # a turn's tokens are counted once
    assert any("mentioned no other seat" in t for s, t in msgs if s == "system")  # the nudge
    seat_msgs = [e for e in events if e["kind"] == "message" and e["sender"] in ("Foreman", "Builder") and "usage" in e]
    assert len(seat_msgs) >= 4
    assert all(e["usage"]["input_tokens"] == 150 and e["usage"]["output_tokens"] == 15 for e in seat_msgs)
    tools = [e for e in events if e["kind"] == "tool"]
    assert tools and all(e["tool"] == "bash" for e in tools)  # usage is not recorded as fake tool calls
    builder_pwd = [e["output"] for e in tools if e["sender"] == "Builder"]
    assert builder_pwd and all(o.endswith("ws-builder") for o in builder_pwd)


def test_transcript_is_readable_by_the_factory_parser(tmp_path):
    sys.path.insert(0, str(REPO / "factory"))
    import transcript as tx
    root = make_root(tmp_path)
    p, out = run_room(tmp_path, root)
    assert p.returncode == 0, p.stdout + p.stderr
    t = tx.load(out)
    assert t.source_format == tx.NORMALISED and t.unrecognised == 0
    assert t.tools and any(e.sender == "Lino" for e in t.messages)


def test_preflight_refuses_a_seat_without_rules(tmp_path):
    root = make_root(tmp_path)
    cfg = root / "ws-examiner" / "opencode.jsonc"
    cfg.write_text(json.dumps({"model": MODEL}))
    p, _ = run_room(tmp_path, root)
    assert p.returncode == 3 and "PREFLIGHT FAIL" in p.stdout and "Examiner: no permission rules" in p.stdout


def test_seat_env_sets_pwd_and_strips_keys(tmp_path, monkeypatch):
    sys.path.insert(0, str(REPO / "rehearsal"))
    import room
    monkeypatch.setenv("FP_SALT", "s")
    monkeypatch.setenv("PWD", "/somewhere/else")
    env = room.seat_env(tmp_path)
    assert env["PWD"] == str(tmp_path) and "FP_SALT" not in env
    assert env["OPENCODE_DISABLE_CLAUDE_CODE"] == "1"


def test_dispatch_must_start_with_a_job(tmp_path):
    root = make_root(tmp_path)
    p, _ = run_room(tmp_path, root, dispatch="hello\n")
    assert p.returncode == 3 and "USAGE" in p.stdout


def test_split_messages():
    sys.path.insert(0, str(REPO / "rehearsal"))
    import room
    names = ["Foreman", "Builder", "Examiner", "Lino"]
    assert room.split_messages("pre\n@Builder a\nb\n@Examiner c", names) == ["pre\n@Builder a\nb", "@Examiner c"]
    assert room.split_messages("@Builder see @Examiner later", names) == ["@Builder see @Examiner later"]
    assert room.split_messages("@Builderish x\n@Builders y", names) == ["@Builderish x\n@Builders y"]


def test_a_rate_limited_turn_continues_its_own_session(tmp_path):
    root = make_root(tmp_path)
    (root / "ws-builder" / ".fake-quota").write_text("2")
    p, out = run_room(tmp_path, root)
    assert p.returncode == 0, p.stdout + p.stderr
    prompts = [json.loads(l) for l in (root / "ws-builder" / ".fake-prompts").read_text().splitlines()]
    # the first successful Builder call continues the session the failed calls opened, with the continue note
    assert prompts[0]["s"] is True and prompts[0]["prompt"].startswith("[router] Your last step failed")
    events = json.loads(out.read_text())["events"]
    assert sum("waiting" in e.get("text", "") for e in events if e["sender"] == "system") == 2


def test_resume_picks_up_a_stopped_room(tmp_path):
    root = make_root(tmp_path)
    p, out = run_room(tmp_path, root, extra_args=("--max-turns", "2"))
    assert p.returncode == 1 and "reason=max turns" in p.stdout
    state = json.loads(out.with_name("room.state.json").read_text())
    assert state["turns"] == 2 and state["queue"] and set(state["sessions"]) >= {"Foreman", "Builder"}
    p, out = run_room(tmp_path, root, extra_args=("--max-turns", "10", "--resume"))
    assert p.returncode == 0 and "ROOM DONE" in p.stdout, p.stdout + p.stderr
    events = json.loads(out.read_text())["events"]
    assert sum(e["sender"] == "Lino" for e in events) == 1  # the dispatch was not re-sent
    assert any("resumed" in e.get("text", "") for e in events)


def test_a_timed_out_turn_continues_its_own_session(tmp_path):
    root = make_root(tmp_path)
    (root / "ws-builder" / ".fake-hang").write_text("1")
    p, out = run_room(tmp_path, root, turn_timeout="3")
    assert p.returncode == 0, p.stdout + p.stderr
    prompts = [json.loads(l) for l in (root / "ws-builder" / ".fake-prompts").read_text().splitlines()]
    assert prompts[0]["s"] is True and prompts[0]["prompt"].startswith("[router] Your last step failed")
    texts = [e.get("text", "") for e in json.loads(out.read_text())["events"] if e["sender"] == "system"]
    assert any("timed out" in t for t in texts) and not any("Builder gave no reply" in t for t in texts)
