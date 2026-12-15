"""Phase 6: metrics.py and mutate.py (A13), plus transcript timestamps and usage."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import mutate
import transcript as tx
from conftest import FIXTURES, STATEFUL, needs_docker, write_probe

SEATS = {"Foreman": "foreman", "Builder": "builder", "Examiner": "examiner", "Lino": "human"}
T0 = 1_800_000_000.0


def ev(kind, sender, t, **kw):
    return {"kind": kind, "sender": sender, "timestamp": T0 + t, **kw}


def ticket(tid, ms, level=1, attempt=1, stamped=True):
    body = {"ticket_id": tid, "milestone": ms, "level": level, "attempt": attempt}
    if stamped:
        body["stamp"] = "WARDEN-OK v1 " + "0" * 64
    return "[TICKET] " + json.dumps(body)


def room(tmp_path: Path, events: list[dict], name="room.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"format": "cleanroom-transcript-v1", "events": events}))
    return p


def seats_file(tmp_path: Path) -> Path:
    p = tmp_path / "seats.json"
    p.write_text(json.dumps(SEATS))
    return p


RUN = [
    ev("message", "Lino", 0, text="@Foreman JOB dispatch", mentions=["Foreman"]),
    ev("message", "Foreman", 60, text="@Builder milestone 1, design first"),
    ev("message", "Builder", 1800, text="@Foreman handoff milestone 1 commit 3f2a9c1d",
       usage={"input_tokens": 1000, "output_tokens": 200, "cost_usd": 0.01}),
    ev("tool", "Foreman", 1900, tool="bash", input="bin/fx warden.py check --ticket -",
       output="WARDEN PASS ticket=T-1-001 level=1 attempt=1"),
    ev("tool", "Foreman", 1910, tool="bash", input="bin/fx warden.py check --ticket -",
       output="WARDEN BLOCK rule=3 ticket=T-1-002 detail"),
    ev("tool", "Foreman", 1920, tool="bash", input="bin/fx warden.py check --ticket -",
       output="WARDEN BLOCK rule=5 ticket=T-1-002 fingerprint hits=2"),
    ev("message", "Foreman", 1930, text="@Builder " + ticket("T-1-001", 1) + "\n" + ticket("T-1-002", 1, 2, 2)),
    ev("tool", "Foreman", 2000, tool="bash", input="bin/fx svc.py up ...", output="SVC UP serve=s001 folder=stage-1"),
    ev("message", "Foreman", 2010, text="Ruling RL-1 recorded; see RL-1 in rulings"),
    ev("message", "Examiner", 2100, text="[SEALED-HASH] milestone=1  sha256=ab  count=9  working_count=21"),
    ev("message", "Examiner", 3600, text="[SEALED-OPEN] milestone=1  sha256=ab  verified=yes  sealed_pass=8/9"),
    ev("message", "Builder", 5400, text="@Foreman handoff milestone 2 commit 9b8c7d6e"),
    ev("message", "Foreman", 7200, text="@Builder " + ticket("T-2-001", 2, stamped=False) + " RL-2"),
]


def test_metrics_counts_and_time(run, tmp_path):
    out = tmp_path / "m.json"
    r = run("metrics.py", "--transcript", str(room(tmp_path, RUN)), "--seats", str(seats_file(tmp_path)),
            "--json", str(out), "--claimed", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("METRICS OK time=2.00h human=1 tickets=3 blocks=2 rulings=2")
    m = json.loads(out.read_text())
    assert m["wall_seconds"] == 7200 and m["time_source"] == "measured"
    assert m["milestone_seconds"] == {"1": 3600.0}
    assert m["tickets_stamped"] == 2 and m["tickets_level2"] == 1 and m["tickets_retried"] == 1
    assert m["tickets_by_milestone"] == {"1": 2, "2": 1}
    assert m["warden_pass"] == 1 and m["warden_block"] == {"3": 1, "5": 1}
    assert m["serves"] == 1
    assert m["handoffs_by_milestone"] == {"1": 1, "2": 1}
    assert m["sealed_hash"] == {"1": 9} and m["sealed_open"] == {"1": [8, 9]}
    assert m["messages"]["foreman"] == 4 and m["tools"]["foreman"] == 4
    # builder measured from the transcript, others have no prices: unknown, never zero
    assert m["seat_cost"]["builder"]["source"] == "measured"
    assert m["seat_cost"]["builder"]["cost_usd"] == pytest.approx(0.01)
    assert m["seat_cost"]["foreman"]["cost_usd"] is None
    assert m["cost_label"] == "measured (partial)"
    assert "Per claimed milestone (1 claimed: 1): $0.01" in r.stdout


def test_metrics_estimates_when_nothing_is_measured(run, tmp_path):
    events = [{k: v for k, v in e.items() if k != "usage"} for e in RUN]
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"foreman": {"input_per_mtok": 1, "output_per_mtok": 4},
                                  "Builder": {"input_per_mtok": 1, "output_per_mtok": 4},
                                  "examiner": {"input_per_mtok": 1, "output_per_mtok": 4}}))
    out = tmp_path / "m.json"
    r = run("metrics.py", "--transcript", str(room(tmp_path, events)), "--seats", str(seats_file(tmp_path)),
            "--prices", str(prices), "--json", str(out))
    assert r.returncode == 0
    m = json.loads(out.read_text())
    assert m["cost_label"] == "estimated"
    assert all(c["source"] == "estimated" and c["input_tokens"] is None for c in m["seat_cost"].values())
    assert "output only, lower bound" in r.stdout
    assert sum(m["cost_by_milestone"].values()) == pytest.approx(m["total_cost_usd"])
    assert set(m["cost_by_milestone"]) == {"1", "2"}
    assert "pass --claimed" in r.stdout


def test_metrics_provider_usage_wins(run, tmp_path):
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps({"rows": [
        {"seat": "Foreman", "input_tokens": 10_000, "output_tokens": 2_000, "cost_usd": 0.50},
        {"seat": "builder", "input_tokens": 50_000, "output_tokens": 9_000, "cost_usd": 1.25},
        {"seat": "Examiner", "input_tokens": 20_000, "output_tokens": 4_000, "cost_usd": 0.25}]}))
    out = tmp_path / "m.json"
    r = run("metrics.py", "--transcript", str(room(tmp_path, RUN)), "--seats", str(seats_file(tmp_path)),
            "--usage", str(usage), "--json", str(out), "--claimed", "1,2")
    m = json.loads(out.read_text())
    assert m["cost_label"] == "measured" and m["total_cost_usd"] == pytest.approx(2.0)
    assert m["seat_cost"]["builder"]["cost_usd"] == pytest.approx(1.25)
    assert "Per claimed milestone (2 claimed: 1,2): $1.00 (measured)" in r.stdout


def test_metrics_heuristic_export_with_iso_times(run, tmp_path):
    export = [  # deliberately out of order, BAND-like keys
        {"author": {"name": "Builder"}, "content": "@Foreman done commit abcdef12", "created_at": "2026-12-14T19:00:00Z"},
        {"author": {"name": "Lino"}, "content": "@Foreman JOB", "created_at": "2026-12-14T17:00:00Z"},
        {"author": {"name": "Foreman"}, "content": "@Builder go", "created_at": "2026-12-14T17:05:00+00:00"},
    ]
    p = tmp_path / "band.json"
    p.write_text(json.dumps({"messages": export}))
    out = tmp_path / "m.json"
    r = run("metrics.py", "--transcript", str(p), "--seats", str(seats_file(tmp_path)), "--json", str(out))
    assert r.returncode == 0
    m = json.loads(out.read_text())
    assert m["wall_seconds"] == 7200 and m["human_messages"] == 1
    assert m["handoffs_by_milestone"] == {"1": 1}


def test_metrics_usage_errors(run, tmp_path):
    bad = tmp_path / "usage.json"
    bad.write_text(json.dumps([{"input_tokens": 1}]))
    base = ["--transcript", str(room(tmp_path, RUN)), "--seats", str(seats_file(tmp_path))]
    assert run("metrics.py", *base, "--usage", str(bad)).returncode == 3
    assert run("metrics.py", *base, "--claimed", "one").returncode == 3
    assert run("metrics.py", "--transcript", str(tmp_path / "nope.json"), "--seats",
               str(seats_file(tmp_path))).returncode == 3


@pytest.mark.parametrize("value,expected", [
    (1_800_000_000, 1_800_000_000.0),
    (1_800_000_000_500, 1_800_000_000.5),
    ("1800000000", 1_800_000_000.0),
    ("2026-12-14T17:00:00Z", 1_797_267_600.0),
    ("2026-12-14T18:00:00+01:00", 1_797_267_600.0),
    ("2026-12-14T17:00:00", 1_797_267_600.0),
    ("not a time", None), (True, None), (None, None),
])
def test_parse_time(value, expected):
    assert tx.parse_time(value) == expected


def test_parse_usage_aliases():
    assert tx.parse_usage({"prompt_tokens": 5, "completion_tokens": 7, "cost": 0.1}) == \
        {"input_tokens": 5, "output_tokens": 7, "cost_usd": 0.1}
    assert tx.parse_usage({"foo": 1}) is None and tx.parse_usage("x") is None


# ---------------------------------------------------------------------------- mutate

SRC = '''\
import json
SEEN = set()


def handle(key, n, flag=True):
    # a comment with == and < that must not be mutated
    if key in SEEN:
        return "dup"
    SEEN.add(key)
    if not flag:
        return "off"
    if n == 0 or n < 3:
        return "small"
    lock.acquire()
    return "ok"
'''


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "stage-1"
    f.mkdir()
    (f / "app.py").write_text(SRC)
    (f / "Dockerfile").write_text("FROM python:3.12-slim\nRUN test 1 == 1\n")
    (f / "RUN.md").write_text("if not == < True\n")
    (f / "web").mkdir()
    (f / "web" / "ui.js").write_text("if (!ready) { show(false); }\nif (a >= b) go();\n")
    return f


def test_mutate_finds_generic_sites(folder):
    sites = mutate.find_sites(folder, [])
    ops = {(s.operator, s.file, s.line) for s in sites}
    assert ("flip-eq", "app.py", 12) in ops and ("flip-order", "app.py", 12) in ops
    assert ("flip-bool", "app.py", 5) in ops and ("drop-not", "app.py", 10) in ops
    assert ("drop-guard", "app.py", 9) in ops and ("drop-guard", "app.py", 14) in ops
    assert ("drop-not", "web/ui.js", 1) in ops and ("flip-bool", "web/ui.js", 1) in ops
    assert ("flip-order", "web/ui.js", 2) in ops
    assert not any(s.line == 6 for s in sites if s.file == "app.py"), "comments are never mutated"
    assert not any(s.file in ("Dockerfile", "RUN.md") for s in sites)


def test_mutate_apply_is_one_edit_and_still_parses(folder, tmp_path):
    sites = mutate.find_sites(folder, [])
    for i, site in enumerate(s for s in sites if s.file == "app.py"):
        dest = tmp_path / f"m{i}"
        diff = mutate.apply(folder, dest, site)
        before, after = SRC.splitlines(), (dest / "app.py").read_text().splitlines()
        changed = [n for n, (a, b) in enumerate(zip(before, after, strict=True), 1) if a != b]
        assert changed == [site.line], site
        body = [l for l in diff.splitlines() if not l.startswith(("---", "+++", "@@"))]
        assert [l[0] for l in body] == ["-", "+"], diff
        compile((dest / "app.py").read_text(), "app.py", "exec")
    flip = next(s for s in sites if s.operator == "drop-not" and s.file == "app.py")
    mutate.apply(folder, tmp_path / "dn", flip)
    assert "    if flag:" in (tmp_path / "dn" / "app.py").read_text()


def test_mutate_rules_and_determinism(folder, tmp_path):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps([{"id": "r1", "class": "idempotency", "file": "*.py",
                                  "find": r"if key in (\w+):", "replace": r"if key in \1 and False:"}]))
    loaded = mutate.load_rules(rules)
    sites = mutate.find_sites(folder, loaded)
    first = mutate.choose(sites, 5, seed=7)
    assert first[0].operator == "rule-r1"  # deliberate rules are always sampled first
    assert first == mutate.choose(list(reversed(sites)), 5, seed=7)
    assert first != mutate.choose(sites, 5, seed=8)
    mutate.apply(folder, tmp_path / "r", first[0])
    assert "if key in SEEN and False:" in (tmp_path / "r" / "app.py").read_text()


def test_mutate_plan_cli(run, folder, tmp_path):
    r = run("mutate.py", "plan", "--folder", str(folder), "--max", "4")
    assert r.returncode == 0 and r.stdout.startswith("MUTATE PLAN sites=")
    assert len([l for l in r.stdout.splitlines() if l.startswith("mut-")]) == 4
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"id": "bad id!", "find": "x", "replace": "y"}]))
    assert run("mutate.py", "plan", "--folder", str(folder), "--rules", str(bad)).returncode == 3
    assert run("mutate.py", "plan", "--folder", str(tmp_path / "none")).returncode == 3


@needs_docker
def test_mutate_run_kills_and_survives(run, tmp_path):
    folder = tmp_path / "stage-1"
    shutil.copytree(FIXTURES / "toy_app", folder)
    probes = tmp_path / "probes"
    write_probe(probes, "P-1-1", STATEFUL, cls="idempotency")
    write_probe(probes, "P-1-2", "urllib.request.urlopen(base + '/').read()", cls="startup")
    write_probe(probes, "P-1-3", "print('known gap'); sys.exit(1)")  # fails at baseline: never counted
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps([
        {"id": "double", "file": "app.py", "find": r"COUNT \+= 1", "replace": "COUNT += 2"},
        {"id": "quiet", "file": "app.py", "find": r"def log_message", "replace": "def log_messages"},
    ]))
    out = tmp_path / "mutants"
    r = run("mutate.py", "run", "--folder", str(folder), "--probes", str(probes), "--rules", str(rules),
            "--max", "2", "--port", "18311", "--out", str(out))
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("MUTATE OK kill_rate=1/2(50%) survived=1 stillborn=0 baseline_pass=2")
    results = {x["operator"]: x for x in json.loads((out / "results.json").read_text())}
    assert results["rule-double"]["status"] == "killed" and results["rule-double"]["killed_by"] == ["P-1-1"]
    assert results["rule-quiet"]["status"] == "survived"
    report = (out / "report.md").read_text()
    assert "### mut-" in report and "+    def log_messages" in report
    assert not (out / "mut-001").exists()  # copies removed unless --keep
