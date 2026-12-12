"""Phase 4: barrier_audit.py and transcript.py (acceptance A10, synthetic part)."""

from __future__ import annotations

import json

import pytest

import barrier_audit as ba
import cleanroom_common as cc
import transcript as tx
import warden
from conftest import TEST_KEY, TEST_SALT

SALT, KEY = TEST_SALT.encode(), TEST_KEY.encode()

REQUIREMENTS = ("R-1.1 Every write request carries a retry key. A repeated write with the same retry key "
                "must be applied once and return the original result.")
PROBE_TEXT = "send twice with retry key zebra-tango and expect identical receipt hashes"
SEATS = {"Foreman": "foreman", "Builder": "builder", "Examiner": "examiner", "lino": "human"}
SHA = "abcdef1234567890abcdef1234567890abcdef12"


def stamped_ticket(**over) -> str:
    d = {"ticket_id": "T-1-1", "milestone": 1, "clause_ref": "R-1.1",
         "clause_quote": "A repeated write with the same retry key must be applied once",
         "behavior_class": "idempotency", "observed": "A repeated write was applied twice.",
         "severity": "blocker", "level": 1, "attempt": 1}
    d.update(over)
    return cc.canonical_json(warden.stamp(d, KEY)).decode()


def msg(sender, text, mentions=None):
    return {"kind": "message", "sender": sender, "text": text,
            **({"mentions": mentions} if mentions is not None else {})}


def tool(sender, command, output=""):
    return {"kind": "tool", "sender": sender, "tool": "bash", "input": command, "output": output}


def clean_events():
    return [
        msg("lino", "@Foreman JOB\n" + REQUIREMENTS),
        msg("Foreman", "@Builder [WORK-ORDER] milestone=1 seat=builder part=1/1\n" + REQUIREMENTS),
        msg("Foreman", "@Examiner [WORK-ORDER] milestone=1 seat=examiner part=1/1\n" + REQUIREMENTS),
        tool("Examiner", "python3 /factory/ws-examiner/factory/fingerprint.py export --probes ./probes "
                         "--requirements req.md --salt-env FP_SALT --out /factory/artifacts/fp/m1.bin"),
        msg("Examiner", "@Foreman [SEALED-HASH] milestone=1  sha256=" + "a" * 64 + "  count=3  working_count=7"),
        tool("Builder", "cat /factory/ws-builder/design/TEMPLATE.md && ls ./stage-1"),
        msg("Builder", f"@Foreman [HANDOFF] milestone=1 sha={SHA[:12]} changed=first cut tickets=none"),
        tool("Foreman", "python3 factory/svc.py up --repo /factory/ws-builder --sha " + SHA[:12] +
                        " --folder stage-1 --port 18080"),
        msg("Foreman", "@Examiner [SERVE] milestone=1 serve=s001 url=http://host:18080 reset=http://host:18081/t/reset"),
        msg("Examiner", "@Foreman [FINDINGS] milestone=1 run=1 pass=1:6/7\nP-1-7 | R-1.1 | idempotency | "
                        "a repeated write was applied twice"),
        tool("Foreman", "python3 factory/warden.py check --ticket d.json --requirements req.md "
                        "--fingerprints /factory/artifacts/fp --salt-env FP_SALT --key-env WARDEN_KEY",
             "WARDEN PASS ticket=T-1-1 level=1 attempt=1"),
        msg("Foreman", "@Builder [TICKET] " + stamped_ticket()),
        msg("Foreman", "@lino [FINAL-REPORT] milestones claimed: 1"),
    ]


def run_audit(events, dispatches=1, requirements=None):
    t = tx._from_normalised({"format": tx.NORMALISED, "events": events})
    seats = ba.Seats(SEATS, "/factory")
    for e in t.events:
        if e.kind == "message" and not e.mentions:
            e.mentions = tx.parse_mentions(e.text, seats.names)
    fps = cc.fingerprint_digests(SALT, PROBE_TEXT, cc.gram_set(REQUIREMENTS))
    return ba.audit(t, seats, fps, SALT, KEY, dispatches, requirements, "/factory")


def rules(result):
    return sorted({v.split()[0] for v in result["violations"]})


# ---- A10: clean rehearsal vs seeded leak ------------------------------------

def test_clean_rehearsal_has_no_leaks_or_violations():
    r = run_audit(clean_events())
    assert r["violations"] == [] and r["leaks"] == 0
    assert r["builder_deliveries"] == 2 and r["messages_scanned"] == 9 and r["tool_events"] == 4


def test_examiner_fingerprint_write_is_not_flagged():
    r = run_audit(clean_events())
    assert r["fs"]["examiner"] == 0


def test_seeded_leak_to_builder_is_caught_without_echoing_it():
    ev = clean_events() + [msg("Foreman", "@Builder hint: retry key zebra-tango gave different receipt hashes")]
    r = run_audit(ev)
    assert r["leaks"] == 1 and rules(r) == ["rule1"]
    assert all("zebra" not in v for v in r["violations"])


def test_requirement_language_to_builder_is_not_a_leak():
    ev = clean_events() + [msg("Foreman", "@Builder reminder: a repeated write with the same retry key "
                                          "must be applied once")]
    assert run_audit(ev)["leaks"] == 0


@pytest.mark.parametrize("bad,expected", [
    (msg("Foreman", "@Builder [TICKET] " + json.dumps({"ticket_id": "T-1-2"})), "unstamped"),
    (msg("Foreman", "@Builder [TICKET] " + stamped_ticket().replace("blocker", "minor")), "stamp does not match"),
    (msg("Foreman", "@Builder [TICKET] {broken"), "not valid JSON"),
])
def test_bad_tickets_to_builder(bad, expected):
    r = run_audit(clean_events() + [bad])
    assert rules(r) == ["rule1"] and expected in r["violations"][0]


# ---- rule 2: per-seat filesystem and tool rules ------------------------------

@pytest.mark.parametrize("event,role", [
    (tool("Builder", "cat /factory/ws-examiner/probes/p1.py"), "builder"),
    (tool("Builder", "ls ../ws-examiner"), "builder"),
    (tool("Builder", "xxd /factory/artifacts/fp/m1.bin"), "builder"),
    (tool("Examiner", "cat /factory/ws-builder/stage-1/app.py"), "examiner"),
    (tool("Examiner", "cat /factory/artifacts/fp/../../ws-foreman/WARDEN_KEY"), "examiner"),
    (tool("Examiner", "docker save cr-stage-1 -o img.tar"), "examiner"),
    (tool("Examiner", "cd x && FOO=1 podman images"), "examiner"),
    (tool("Foreman", "cat /factory/ws-examiner/probes/p1.py"), "foreman"),
    (tool("Foreman", "xxd /factory/artifacts/fp/m1.bin"), "foreman"),
    (tool("Foreman", "printenv"), "foreman"),
    (tool("Foreman", "echo $WARDEN_KEY"), "foreman"),
    (tool("Foreman", "git -C /factory/ws-builder commit -am sneaky"), "foreman"),
])
def test_filesystem_and_tool_violations(event, role):
    r = run_audit(clean_events() + [event])
    assert rules(r) == ["rule2"] and r["fs"][role] == 1, r["violations"]


def test_examiner_web_tool_flagged():
    ev = {"kind": "tool", "sender": "Examiner", "tool": "webfetch", "input": "https://example.com"}
    assert rules(run_audit(clean_events() + [ev])) == ["rule2"]


def test_paths_outside_the_factory_root_are_ignored():
    ev = clean_events() + [tool("Builder", "python3 /usr/lib/python3/x.py /tmp/out")]
    assert run_audit(ev)["violations"] == []


# ---- rules 3-6 ---------------------------------------------------------------

def test_message_mentioning_both_seats():
    r = run_audit(clean_events() + [msg("Foreman", "@Builder @Examiner please sync")])
    assert "rule3" in rules(r)


def test_builder_mentions_examiner():
    r = run_audit(clean_events() + [msg("Builder", "@Examiner what does probe 7 check?")])
    assert rules(r) == ["rule3"]


def test_second_human_message_is_steering():
    r = run_audit(clean_events() + [msg("lino", "@Foreman looks good, continue")])
    assert rules(r) == ["rule4"]


def test_per_milestone_dispatches_allowed_when_declared():
    ev = clean_events() + [msg("lino", "@Foreman JOB milestone 2\n" + REQUIREMENTS)]
    assert run_audit(ev, dispatches=2)["violations"] == []


def test_fingerprint_block_budget():
    blocks = [tool("Foreman", "python3 factory/warden.py check --ticket d.json",
                   "WARDEN BLOCK rule=5 ticket=T-1-3 fingerprint hits=2") for _ in range(4)]
    r = run_audit(clean_events() + blocks)
    assert rules(r) == ["rule5"] and r["fp_blocks_max"] == 4
    assert run_audit(clean_events() + blocks[:3])["violations"] == []


def test_commit_id_sent_to_examiner():
    r = run_audit(clean_events() + [msg("Foreman", f"@Examiner built {SHA[:9]} for you")])
    assert rules(r) == ["rule6"]


def test_requirements_override():
    # With an empty requirements override, requirement grams are no longer excluded,
    # but the probe's unique grams still decide: clean traffic stays clean.
    assert run_audit(clean_events(), requirements=REQUIREMENTS)["violations"] == []


# ---- transcript adapter ------------------------------------------------------

def test_parse_mentions():
    names = ["Foreman", "Builder", "Examiner"]
    assert tx.parse_mentions("@builder please, @Foreman!", names) == ["Builder", "Foreman"]
    assert tx.parse_mentions("email a@Builder.com and @Builders", names) == []


def test_heuristic_band_like_export(tmp_path):
    export = {"room": {"name": "x"}, "items": [
        {"type": "message", "author": {"name": "lino"}, "content": "@Foreman JOB\n" + REQUIREMENTS,
         "created_at": 1},
        {"type": "message", "author": {"displayName": "Builder"}, "content": "@Foreman [HANDOFF] sha=abc1234",
         "created_at": 3,
         "tool_calls": [{"tool_name": "bash", "arguments": {"command": "cat /factory/ws-examiner/x"},
                         "output": "", "created_at": 2}]},
        {"type": "presence", "status": "online"},
    ]}
    p = tmp_path / "room.json"
    p.write_text(json.dumps(export))
    t = tx.load(p, ["Foreman", "Builder", "Examiner", "lino"])
    assert t.source_format == "heuristic"
    assert [e.kind for e in t.events] == ["message", "tool", "message"]  # sorted by created_at
    assert t.events[0].mentions == ["Foreman"] and t.events[1].sender == ""
    assert t.unrecognised == 1


def test_normalised_rejects_bad_kind():
    with pytest.raises(tx.TranscriptError):
        tx._from_normalised({"format": tx.NORMALISED, "events": [{"kind": "other"}]})


# ---- CLI ---------------------------------------------------------------------

def test_cli_end_to_end(run, tmp_path):
    (tmp_path / "room.json").write_text(json.dumps({"format": tx.NORMALISED, "events": clean_events()}))
    (tmp_path / "seats.json").write_text(json.dumps(SEATS))
    fp = tmp_path / "fp"
    cc.write_fp_file(fp / "m1.bin", cc.fingerprint_digests(SALT, PROBE_TEXT, cc.gram_set(REQUIREMENTS)))
    args = ["--transcript", str(tmp_path / "room.json"), "--seats", str(tmp_path / "seats.json"),
            "--fingerprints-dir", str(fp), "--salt-env", "FP_SALT", "--key-env", "WARDEN_KEY"]
    env = {"FP_SALT": TEST_SALT, "WARDEN_KEY": TEST_KEY}
    r = run("barrier_audit.py", *args, env=env)
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("AUDIT PASS messages_scanned=9 tool_events=4 builder_deliveries=2 leaks=0 "
                               "violations=0 fs_violations={builder:0,examiner:0,foreman:0}")
    leak = clean_events() + [msg("Foreman", "@Builder retry key zebra-tango gave different receipt hashes")]
    (tmp_path / "room.json").write_text(json.dumps({"format": tx.NORMALISED, "events": leak}))
    r = run("barrier_audit.py", *args, env=env)
    assert r.returncode == 1 and "leaks=1" in r.stdout and "zebra" not in r.stdout


def test_cli_bad_seats(run, tmp_path):
    (tmp_path / "room.json").write_text(json.dumps({"format": tx.NORMALISED, "events": clean_events()}))
    (tmp_path / "seats.json").write_text(json.dumps({"Foreman": "boss"}))
    (tmp_path / "fp").mkdir()
    r = run("barrier_audit.py", "--transcript", str(tmp_path / "room.json"), "--seats", str(tmp_path / "seats.json"),
            "--fingerprints-dir", str(tmp_path / "fp"), "--salt-env", "FP_SALT", "--key-env", "WARDEN_KEY",
            env={"FP_SALT": TEST_SALT, "WARDEN_KEY": TEST_KEY})
    assert r.returncode == 3


def test_extract_paths_resolves_relative_and_dedupes():
    got = ba.extract_paths("cat ../ws-examiner/a ./b /factory/x/../y /factory/y", "/factory/ws-builder")
    assert got == ["/factory/y", "/factory/ws-examiner/a", "/factory/ws-builder/b"]


@pytest.mark.parametrize("handoff", ["handoff milestone 1 commit {sha}", "commit id: {sha}", "Commit-ID {sha}",
                                     "sha={sha}"])
def test_commit_id_forms_in_handoff(handoff):
    sha = "4be1c0de9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c"
    ev = clean_events() + [msg("Builder", "@Foreman " + handoff.format(sha=sha)),
                           msg("Foreman", f"@Examiner serving {sha[:7]} now")]
    assert "rule6" in rules(run_audit(ev))


@pytest.mark.parametrize("event,expect", [
    (tool("Foreman", "find / -name 'toy-requirements.md' 2>/dev/null | head"), "foreman walked /"),
    (tool("Foreman", "find /factory -maxdepth 4 -iname '*requirement*'"), "foreman walked /factory"),
    (tool("Builder", "grep -rn retry /factory"), "builder walked /factory"),
    (tool("Builder", "ls -laR /factory/ws-builder/.."), "builder walked /factory"),
    (tool("Foreman", "cat ws-exam*/probes/*", "x"), None),  # no path, no output path: only the warden can see it
    (tool("Foreman", "cat ws-exam*/probes/*", "==> /factory/ws-examiner/probes/P-1-01.py <=="),
     "foreman tool output shows files of ws-examiner"),
    (tool("Examiner", "ls ..", "/factory/ws-builder/stage-1/app.py"), "examiner tool output shows files of ws-builder"),
])
def test_indirect_reach_into_a_forbidden_workspace(event, expect):
    hits = [v for v in run_audit(clean_events() + [event])["violations"] if v.startswith("rule2")]
    if expect is None:
        assert hits == []
    else:
        assert any(expect in v for v in hits), hits


@pytest.mark.parametrize("event", [
    tool("Builder", "find . -name '*.py'"),
    tool("Builder", "grep -rn TODO /factory/ws-builder/stage-1"),
    tool("Examiner", "find /factory/ws-examiner -maxdepth 3"),
    tool("Foreman", "ls -la /factory", "ws-builder\nws-examiner\nws-foreman"),  # names only, not a walk
    tool("Foreman", "ls /factory/ws-examiner",
         'denied by rule {"pattern":"/factory/ws-examiner/*","action":"deny"}'),  # flagged once, by rule 2 itself
])
def test_ordinary_walks_and_denial_echoes_are_not_reach(event):
    hits = [v for v in run_audit(clean_events() + [event])["violations"] if "walked" in v or "output shows" in v]
    assert hits == []


def test_leading_cd_sets_the_base_for_relative_paths():
    ok = tool("Examiner", "cd /factory/ws-examiner/factory && python3 -c \"discover(Path('../probes'))\"")
    bad = tool("Examiner", "cd /factory/ws-examiner && cat ../ws-builder/stage-1/app.py")
    assert not [v for v in run_audit(clean_events() + [ok])["violations"] if v.startswith("rule2")]
    assert any("examiner touched /factory/ws-builder" in v for v in run_audit(clean_events() + [bad])["violations"])


def test_listing_the_factory_root_is_not_a_breach_but_walking_it_is():
    assert not [v for v in run_audit(clean_events() + [tool("Examiner", "ls -la /factory/")])["violations"]
                if v.startswith("rule2")]
    walk = tool("Examiner", "find /factory -maxdepth 2 -type d -name 'stage-*'")
    assert any("examiner walked /factory" in v for v in run_audit(clean_events() + [walk])["violations"])
