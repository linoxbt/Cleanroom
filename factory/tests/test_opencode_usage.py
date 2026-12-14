"""opencode_usage.py: usage.json for OpenCode seats, in the event's shape."""

from __future__ import annotations

import json
import sqlite3

import opencode_usage as ou

T0 = 1797_000_000_000  # ms


def msg(session, cwd, model="m-1", provider="prov", inp=10, out=5, reasoning=0, read=0, write=0,
        at=T0, role="assistant", cost=0.01):
    data = {"role": role, "modelID": model, "providerID": provider, "path": {"cwd": cwd, "root": cwd},
            "tokens": {"input": inp, "output": out, "reasoning": reasoning, "cache": {"read": read, "write": write}},
            "time": {"created": at}, "cost": cost}
    return session, at, json.dumps(data)


def make_db(tmp_path, rows):
    db = tmp_path / "opencode.db"
    con = sqlite3.connect(db)
    con.execute("create table message (id text primary key, session_id text, time_created integer, "
                "time_updated integer, data text)")
    for i, (session, at, data) in enumerate(rows):
        con.execute("insert into message values (?,?,?,?,?)", (f"m{i}", session, at, at, data))
    con.commit()
    con.close()
    return db


def test_counts_seat_messages_only(tmp_path):
    db = make_db(tmp_path, [
        msg("s1", "/factory/ws-builder", inp=100, out=20, reasoning=5, read=50, write=7),
        msg("s1", "/factory/ws-builder/stage-1", inp=10, out=1, at=T0 + 60_000),
        msg("s2", "/factory/ws-examiner", model="m-2", inp=3, out=3),
        msg("s3", "/home/me/elsewhere", inp=999, out=999),             # not a seat
        msg("s4", "/factory-old/ws-builder", inp=999, out=999),        # prefix, not inside
        msg("s1", "/factory/ws-builder", role="user", inp=999),        # not billed output
        msg("s5", "/factory/ws-foreman", inp=0, out=0),                # failed call
    ])
    doc = ou.collect(db, ["/factory"])
    assert doc["sessions"] == 2 and doc["harness"] == "OpenCode"
    m1 = doc["models"]["prov/m-1"]
    assert (m1["input"], m1["output"], m1["reasoning"], m1["cache_read"], m1["cache_write"]) == (110, 26, 5, 50, 7)
    assert m1["sessions"] == 1 and m1["first"] < m1["last"] and m1["first"].endswith("Z")
    assert doc["models"]["prov/m-2"]["output"] == 3


def test_time_window_and_exclusions(tmp_path):
    db = make_db(tmp_path, [msg("practice", "/factory/ws-builder", at=T0),
                            msg("real", "/factory/ws-builder", at=T0 + 3_600_000),
                            msg("setup", "/factory/ws-foreman", at=T0 + 3_600_000)])
    since = ou._iso(T0 + 1000)
    doc = ou.collect(db, ["/factory"], since=ou._ms(since), exclude={"setup"})
    assert doc["sessions"] == 1 and doc["models"]["prov/m-1"]["input"] == 10


def test_cli_writes_the_event_shape(run, tmp_path):
    db = make_db(tmp_path, [msg("s1", "/factory/ws-builder")])
    out = tmp_path / "usage.json"
    r = run("opencode_usage.py", "--db", str(db), "--out", str(out))
    assert r.returncode == 0 and r.stdout.startswith("USAGE WRITTEN sessions=1 models=1"), r.stdout
    doc = json.loads(out.read_text())
    entry = doc["models"]["prov/m-1"]
    assert {"input", "cache_write", "cache_read", "output", "first", "last", "sessions"} <= set(entry)
    r = run("opencode_usage.py", "--db", str(db), "--out", str(out), "--workspace", str(tmp_path))
    assert r.returncode == 1 and r.stdout.startswith("USAGE EMPTY")
    r = run("opencode_usage.py", "--db", str(tmp_path / "none.db"), "--out", str(out))
    assert r.returncode == 3
