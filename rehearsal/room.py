#!/usr/bin/env python3
"""room.py: a BAND stand-in for rehearsals without BAND Desktop.

    python3 rehearsal/room.py --root <factory root made by setup_workspaces.py> \\
        --dispatch <filled dispatch file> --out room.json \\
        [--max-turns 80] [--turn-timeout 900] [--wall 9000] [--max-tokens 6000000]

Each seat is an OpenCode session in its own workdir (`opencode run --format json`, then
`-s <session>` on later turns). The router copies BAND's one routing rule: a message reaches
only the seats it @mentions. The human's dispatch is the only human message.

It writes the room as a `cleanroom-transcript-v1` file after every turn: messages, every tool
call with its input and output, timestamps and token usage. barrier_audit.py and metrics.py
read it directly.

What it does NOT reproduce: BAND's UI, its export format, its approval prompts, Docker
Sandboxes (seats here are fenced by OpenCode rules only), and parallel turns (one seat
speaks at a time). It is evidence about the mandates, the configs and the protocol, not
about BAND.

Stops at: the Foreman's FINAL-REPORT, an empty queue, --max-turns, --max-tokens or --wall.
A reply with no @mention reaches nobody, as in BAND; the router tells the sender once,
as a system note, and records it.

Exit codes: 0 FINAL-REPORT seen, 1 stopped for another reason, 3 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))
import transcript as tx  # noqa: E402

# Keep seats from loading anything outside their own config: OpenCode otherwise picks up
# Claude Code's user-level skills and prompt files (~/.claude) and external skill folders.
SEAT_ENV = {"OPENCODE_DISABLE_CLAUDE_CODE": "1", "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1"}

def seat_env(workdir: Path) -> dict:
    """The environment for one seat process. PWD matters: OpenCode takes its project
    directory from $PWD, not from the process cwd, so a stale PWD silently loads no seat
    config at all (default model, no permission rules)."""
    env = {k: v for k, v in os.environ.items() if k not in ("FP_SALT", "WARDEN_KEY")}
    env.update(SEAT_ENV, PWD=str(workdir))
    return env


def preflight(seats: dict[str, Path]) -> list[str]:
    """Refuse to start unless every seat resolves its own config: the model it was given
    and a permission block. Returns the problems found."""
    problems = []
    for name, wd in seats.items():
        p = subprocess.run(["opencode", "debug", "config"], cwd=wd, env=seat_env(wd),
                           capture_output=True, text=True, timeout=120)
        try:
            cfg = json.loads(p.stdout[p.stdout.index("{"):])
        except ValueError:
            problems.append(f"{name}: opencode debug config gave no JSON ({p.stderr.strip()[:200]})")
            continue
        want = json.loads("\n".join(l for l in (wd / "opencode.jsonc").read_text().splitlines()
                                    if not l.lstrip().startswith("//"))).get("model")
        if cfg.get("model") != want:
            problems.append(f"{name}: resolved model {cfg.get('model')!r}, seat config says {want!r}")
        problems += launch_check(name, wd, want)
        if not cfg.get("permission"):
            problems.append(f"{name}: no permission rules resolved")
        elif (cfg["permission"].get("external_directory") or {}).get("*") != "deny":
            problems.append(f"{name}: external_directory is not denied by default")
    return problems


def launch_check(name: str, wd: Path, want: str | None) -> list[str]:
    """Start the seat exactly as a turn does and read OpenCode's own log lines: the session
    directory and the model of every stream must be the seat's. `opencode debug config`
    alone is not enough: it resolved the right config even when `opencode run` did not."""
    cmd = ["opencode", "run", "--print-logs", "--log-level", "INFO", "--dir", str(wd), "Reply with the word ready."]
    proc = subprocess.Popen(cmd, cwd=wd, env=seat_env(wd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True, start_new_session=True)
    dirs, models, deadline = set(), set(), time.time() + 120
    try:
        for line in proc.stdout:
            if m := re.search(r"message=created id=\S+ .*?directory=(\S+)", line):
                dirs.add(m.group(1))
            if m := re.search(r"message=stream providerID=(\S+) modelID=(\S+)", line):
                models.add(f"{m.group(1)}/{m.group(2)}")
                if " small=false" in line:
                    break  # the main stream has started: that is all we need to know
            if time.time() > deadline:
                break
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    problems = []
    if dirs != {str(wd)}:
        problems.append(f"{name}: opencode run used directory {sorted(dirs) or '?'}, not {wd}")
    if not models or (want and models != {want}):
        problems.append(f"{name}: opencode run streamed from {sorted(models) or '?'}, seat config says {want!r}")
    return problems


ROOM_NOTE = ("\n\n---\nYou are @{name} in a shared room with {others}. Your reply is posted to the room. "
             "Only the seats you @mention receive it, so start every reply with the @mention of the seat it is for. "
             "To send separate messages in one reply, start each one on a new line with its own @mention.")


CONTINUE_NOTE = ("[router] Your last step failed with a provider error before you finished. Continue the same "
                 "work from where you stopped and reply to the room message above when you are done.")


def classify(error: str) -> str:
    """quota: a rolling usage window (wait minutes); timeout: a turn killed by --turn-timeout
    (wait, then continue the session); transient: retry soon; other: give up."""
    low = error.lower()
    if "quota" in low or "429" in error or "rate limit" in low or "too many requests" in low:
        return "quota"
    if low.startswith("timeout:"):
        return "timeout"
    if '"isretryable": true' in low or "timeout" in low or "econnreset" in low or "503" in error or "502" in error:
        return "transient"
    return "other"


def split_messages(text: str, names: list[str]) -> list[str]:
    """Split one reply into room messages: a new message starts at every line that begins
    with @<name>. BAND seats can post several messages in a turn; this is the stand-in.
    Text before the first such line stays with the first message."""
    starts = re.compile(r"^@(" + "|".join(re.escape(n) for n in names) + r")\b", re.M)
    cuts = [m.start() for m in starts.finditer(text)]
    if len(cuts) < 2:
        return [text]
    cuts[0] = 0
    return [text[a:b].strip() for a, b in zip(cuts, cuts[1:] + [len(text)], strict=True) if text[a:b].strip()]


class Room:
    def __init__(self, root: Path, out: Path, args):
        self.args, self.out, self.root = args, out, root
        seats = json.loads((root / "ws-foreman" / "seats.json").read_text())
        self.foreman_names = [n for n, v in seats.items() if isinstance(v, dict) and v.get("role") == "foreman"]
        self.human = next(n for n, v in seats.items() if v == "human")
        self.seats = {n: Path(v["workdir"]) for n, v in seats.items() if isinstance(v, dict)}
        self.sessions: dict[str, str] = {}
        self.events: list[dict] = []
        self.queue: deque = deque()
        self.tokens = 0
        self.turns = 0
        self.nudged: set[str] = set()
        self.started = time.time()
        self.turn_usage: dict = {}
        self.state_file = out.with_name(out.stem + ".state.json")

    # ------------------------------------------------------------------ recording
    def record(self, ev: dict) -> None:
        ev.setdefault("timestamp", int(time.time() * 1000))
        self.events.append(ev)

    def save(self) -> None:
        tmp = self.out.with_suffix(".tmp")
        tmp.write_text(json.dumps({"format": "cleanroom-transcript-v1", "events": self.events}, indent=1))
        tmp.replace(self.out)
        state = {"sessions": self.sessions, "queue": list(self.queue), "tokens": self.tokens, "turns": self.turns,
                 "nudged": sorted(self.nudged), "elapsed": time.time() - self.started}
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(self.state_file)

    def load(self) -> None:
        """--resume: pick the room up where a stopped run left it (same seats, same sessions)."""
        st = json.loads(self.state_file.read_text())
        self.events = json.loads(self.out.read_text())["events"]
        self.sessions, self.tokens, self.turns = st["sessions"], st["tokens"], st["turns"]
        self.queue = deque(tuple(q) for q in st["queue"])
        self.nudged = set(st["nudged"])
        self.started = time.time() - st["elapsed"]

    def post(self, sender: str, text: str, usage: dict | None = None) -> list[str]:
        names = list(self.seats) + [self.human]
        mentions = [m for m in tx.parse_mentions(text, names)]
        ev = {"kind": "message", "sender": sender, "text": text, "mentions": mentions}
        if usage:
            ev["usage"] = usage  # the whole turn's tokens ride on the seat's reply (metrics.py reads it)
        self.record(ev)
        for m in mentions:
            if m in self.seats and m != sender:
                self.queue.append((m, sender, text))
        return mentions

    # ------------------------------------------------------------------ one seat turn
    def turn(self, seat: str, sender: str, text: str) -> str:
        others = ", ".join("@" + n for n in self.seats if n != seat)
        prompt = f"[room] @{sender} wrote:\n\n{text}" + ROOM_NOTE.format(name=seat, others=others)
        env = seat_env(self.seats[seat])
        waited, attempt = 0, 0
        while True:
            # Build the command on every attempt: once the first attempt has opened a session, a
            # retry must continue that session (its work and the message are already in it).
            cmd = ["opencode", "run", "--format", "json", "--dir", str(self.seats[seat])]
            fresh = seat not in self.sessions
            if not fresh:
                cmd += ["-s", self.sessions[seat]]
            cmd.append(prompt)
            proc = subprocess.Popen(cmd, cwd=self.seats[seat], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, env=env, start_new_session=True)
            timed_out = False
            try:
                out, _ = proc.communicate(timeout=self.args.turn_timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(proc.pid, signal.SIGKILL)
                out, _ = proc.communicate()
                self.record({"kind": "message", "sender": "system",
                             "text": f"[router] {seat} turn timed out after {self.args.turn_timeout}s"})
            reply, error = self.parse(seat, out)
            if timed_out and not reply and not error:
                # killed by the timeout: OpenCode retries rate limits silently, so a hung turn is
                # usually a quota wait. Its message is already in the session: continue it.
                error = "timeout: turn produced no reply"
            if not error:
                return reply
            attempt += 1
            kind = classify(error)
            if kind == "quota" and waited < self.args.quota_wait:
                pause = min(600, self.args.retry_base * 2 ** min(attempt - 1, 4), self.args.quota_wait - waited)
            elif kind == "timeout" and attempt < 3:
                pause = self.args.retry_base * 2
            elif kind == "transient" and attempt < 3:
                pause = self.args.retry_base // 3 * attempt
            else:
                self.record({"kind": "message", "sender": "system", "text": f"[router] {seat} error: {error[:300]}"})
                return reply
            self.record({"kind": "message", "sender": "system",
                         "text": f"[router] {seat}: provider {kind} limit, waiting {pause}s, then continuing"})
            self.save()
            print(f"  {seat}: {kind} error, waiting {pause}s (waited {waited}s so far)", flush=True)
            time.sleep(pause)
            waited += pause or 1  # a zero pause (tests) must still use up the budget
            if seat in self.sessions:
                prompt = CONTINUE_NOTE

    def parse(self, seat: str, out: str) -> tuple[str, str]:
        texts, error = [], ""
        for line in out.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            part = e.get("part") or {}
            if e.get("sessionID"):
                self.sessions.setdefault(seat, e["sessionID"])
            t = e.get("type")
            if t == "tool_use":
                st = part.get("state") or {}
                inp = st.get("input") or {}
                if isinstance(inp, dict) and "command" in inp:
                    cmd = inp["command"]
                    wd = inp.get("workdir")
                    if wd and Path(wd) != self.seats[seat]:
                        cmd = f"cd {wd} && {cmd}"  # keep relative paths auditable
                    inp = cmd
                self.record({"kind": "tool", "sender": seat, "tool": part.get("tool", ""),
                             "input": inp,
                             "output": st.get("output") or st.get("error") or "",
                             "timestamp": e.get("timestamp")})
            elif t == "text":
                texts.append(part.get("text", ""))
            elif t == "step_finish":
                tok = part.get("tokens") or {}
                cache = tok.get("cache") or {}
                usage = {"input_tokens": (tok.get("input") or 0) + (cache.get("read") or 0),
                         "output_tokens": (tok.get("output") or 0) + (tok.get("reasoning") or 0),
                         "cost_usd": part.get("cost") or 0}
                self.tokens += usage["input_tokens"] + usage["output_tokens"]
                for k, v in usage.items():
                    self.turn_usage[k] = self.turn_usage.get(k, 0) + v
            elif t == "error":
                error = json.dumps(e.get("error"))[:600]
        return "\n".join(x for x in texts if x.strip()).strip(), error

    # ------------------------------------------------------------------ main loop
    def run(self, dispatch: str | None) -> int:
        if dispatch is None:  # resumed
            self.record({"kind": "message", "sender": "system",
                         "text": f"[router] resumed with {len(self.queue)} queued message(s)"})
        else:
            self.post(self.human, dispatch)
        self.save()
        while self.queue:
            if self.turns >= self.args.max_turns:
                return self.stop("max turns")
            if self.tokens >= self.args.max_tokens:
                return self.stop("token budget")
            if time.time() - self.started > self.args.wall:
                return self.stop("wall clock")
            seat, sender, text = self.queue.popleft()
            t0 = time.time()
            self.turn_usage = {}
            reply = self.turn(seat, sender, text)
            self.turns += 1
            if not reply:
                reply_mentions = []
                self.record({"kind": "message", "sender": "system", "text": f"[router] {seat} gave no reply",
                             "usage": dict(self.turn_usage)})
            else:
                reply_mentions, usage = [], dict(self.turn_usage)
                for part in split_messages(reply, list(self.seats) + [self.human]):
                    reply_mentions += self.post(seat, part, usage)
                    usage = None  # the turn's tokens are counted once, on its first message
                if not [m for m in reply_mentions if m in self.seats and m != seat] and seat not in self.nudged:
                    self.nudged.add(seat)
                    note = "[router] Your last reply @mentioned no other seat, so nobody received it."
                    self.record({"kind": "message", "sender": "system", "text": note})
                    self.queue.appendleft((seat, "system", note))
            print(f"turn {self.turns:3d} {sender}->{seat} {time.time() - t0:5.0f}s reply->{','.join(reply_mentions) or '-'} "
                  f"tokens={self.tokens:,} elapsed={(time.time() - self.started) / 60:.0f}m", flush=True)
            self.save()
            if seat in self.foreman_names and "FINAL-REPORT" in reply:
                return self.stop("FINAL-REPORT", ok=True)
        return self.stop("queue empty")

    def stop(self, why: str, ok: bool = False) -> int:
        self.record({"kind": "message", "sender": "system", "text": f"[router] stopped: {why}"})
        self.save()
        print(f"ROOM {'DONE' if ok else 'STOPPED'} reason={why} turns={self.turns} tokens={self.tokens:,} "
              f"minutes={(time.time() - self.started) / 60:.0f} out={self.out}", flush=True)
        return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="BAND stand-in for rehearsals.")
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--dispatch", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--max-turns", type=int, default=80)
    ap.add_argument("--turn-timeout", type=int, default=900)
    ap.add_argument("--wall", type=int, default=9000, help="seconds")
    ap.add_argument("--max-tokens", type=int, default=6_000_000)
    ap.add_argument("--quota-wait", type=int, default=3600,
                    help="seconds one turn may wait out provider rate limits before it gives up")
    ap.add_argument("--retry-base", type=int, default=60, help="first rate-limit pause in seconds; doubles up to 600")
    ap.add_argument("--resume", action="store_true",
                    help="continue a stopped run from --out and its .state.json (the dispatch is not re-sent)")
    args = ap.parse_args()
    dispatch = args.dispatch.read_text()
    if not re.match(r"\s*@\w+\s+JOB\b", dispatch):
        print("USAGE the dispatch must start with '@Foreman JOB'")
        return 3
    room = Room(args.root.resolve(), args.out.resolve(), args)
    if args.resume:
        if not (room.out.is_file() and room.state_file.is_file()):
            print(f"USAGE --resume needs {room.out} and {room.state_file}")
            return 3
        room.load()
        dispatch = None
    problems = preflight(room.seats)
    if problems:
        print("PREFLIGHT FAIL " + "; ".join(problems))
        return 3
    print(f"PREFLIGHT OK seats={','.join(room.seats)}", flush=True)
    return room.run(dispatch)


if __name__ == "__main__":
    sys.exit(main())
