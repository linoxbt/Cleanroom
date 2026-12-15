"""Phase 1: warden.py (acceptance A7) and fingerprint.py."""

from __future__ import annotations

import json

import pytest

import cleanroom_common as cc
import fingerprint
import warden
from conftest import TEST_KEY, TEST_SALT

REQUIREMENTS = """\
R-1.1 Every write request carries a retry key. A repeated write with the same retry key
must be applied once and return the original result.
R-1.2 A batch of up to 50 items is applied all-or-nothing.
R-1.3 Names are between 1 and 80 characters. The status shown for a rejected batch is "rejected".
"""

# Probe text: contains wording that is NOT in the requirements (the secret part).
PROBE = """\
# id: P-1-7
# requirement: R-1.1
# class: idempotency
# interpretation: none
# a repeated write with the same retry key must be applied once
send twice with retry key zebra-tango and expect identical receipt hashes
"""

SALT = TEST_SALT.encode()
KEY = TEST_KEY.encode()
SCHEMA = warden.load_schema()


def draft(**over):
    base = {"ticket_id": "T-1-1", "milestone": 1, "clause_ref": "R-1.1",
            "clause_quote": "A repeated write with the same retry key must be applied once",
            "behavior_class": "idempotency",
            "observed": "A repeated write with the same retry key was applied twice.",
            "severity": "blocker", "level": 1, "attempt": 1}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


@pytest.fixture
def fps(tmp_path):
    probes = tmp_path / "probes"
    probes.mkdir()
    (probes / "p_1_7_idem.py").write_text(PROBE)
    digests, n, _ = fingerprint.export(probes, REQUIREMENTS, SALT)
    assert n == 1
    return digests


def rule_of(d, fps):
    try:
        warden.check_rules(d, REQUIREMENTS, fps, SALT, SCHEMA)
    except warden.Block as b:
        return b.rule, b.detail
    return None, ""


# ---- A7: the required cases ------------------------------------------------

def test_clean_ticket_passes(fps):
    assert rule_of(draft(), fps) == (None, "")


def test_leak_caught_by_fingerprint(fps):
    leaky = draft(observed="Sending twice with retry key zebra-tango gave different receipt hashes.")
    rule, detail = rule_of(leaky, fps)
    assert rule == "5"
    assert detail.startswith("fingerprint hits=")


def test_rule5_output_reveals_no_gram_text(fps):
    leaky = draft(observed="Sending twice with retry key zebra-tango gave different receipt hashes.")
    _, detail = rule_of(leaky, fps)
    for word in ("zebra", "tango", "receipt", "twice"):
        assert word not in detail


def test_spec_language_sentence_is_not_a_false_positive(fps):
    # The probe also says "with retry key", "the same retry key" etc. via the spec; any
    # 4-gram that occurs in the requirements is excluded on both sides.
    spec_lang = draft(observed="A repeated write with the same retry key must be applied once.")
    assert rule_of(spec_lang, fps) == (None, "")
    # Control: the same sentence WOULD hit if the requirement grams were not excluded.
    raw = cc.fingerprint_digests(SALT, PROBE, exclude=set())
    assert cc.fingerprint_digests(SALT, spec_lang["observed"], exclude=set()) & raw


def test_url_path_blocked(fps):
    assert rule_of(draft(observed="The write to /items was applied twice."), fps)[0] == "3"


def test_number_not_in_requirements_blocked(fps):
    rule, detail = rule_of(draft(observed="A batch of 51 items was partly applied."), fps)
    assert rule == "4" and "51" in detail


def test_number_in_requirements_allowed(fps):
    assert rule_of(draft(observed="A batch of 50 items was partly applied."), fps)[0] is None


def test_unstamped_ticket_rejected_by_verify():
    ok, reason = warden.verify_ticket(draft(), KEY, SCHEMA)
    assert not ok and reason == "unstamped"


def test_pre_stamped_draft_rejected(fps):
    forged = draft(stamp="WARDEN-OK v1 " + "0" * 64)
    assert rule_of(forged, fps)[0] == "W0"


def test_stamp_verifies_after_key_reorder():
    stamped = warden.stamp(draft(), KEY)
    reordered = dict(reversed(list(stamped.items())))
    assert warden.verify_ticket(json.loads(json.dumps(reordered)), KEY, SCHEMA) == (True, "ok")


def test_tampered_or_wrong_key_fails_verify():
    stamped = warden.stamp(draft(), KEY)
    assert not warden.verify_ticket({**stamped, "severity": "minor"}, KEY, SCHEMA)[0]
    assert not warden.verify_ticket(stamped, b"x" * 40, SCHEMA)[0]
    assert warden.verify_ticket({**stamped, "stamp": "WARDEN-OK v1 zz"}, KEY, SCHEMA)[1] == "malformed stamp"


def test_ticket_id_milestone_mismatch(fps):
    assert rule_of(draft(ticket_id="T-2-1"), fps)[0] == "1b"


def test_level_example_coupling(fps):
    assert rule_of(draft(example="x"), fps)[0] == "1"
    assert rule_of(draft(level=2), fps)[0] == "1"
    ok = draft(level=2, attempt=3, example="Two writes with one retry key should produce one record.")
    assert rule_of(ok, fps)[0] is None


# ---- further rule coverage -------------------------------------------------

@pytest.mark.parametrize("observed", [
    "See ```code``` here.",
    "The result had {a} in it.",
    "The list [x] was empty.",
    "Got <b>bold</b> markup.",
    "Probe P-1-7 failed.",
    'The status was "accepted twice".',
    "The status was `ok`.",
    "The status was “accepted”.",
])
def test_rule3_blocks(observed, fps):
    assert rule_of(draft(observed=observed), fps)[0] == "3"


def test_rule3_allows_contractions_and_quotes_from_requirements(fps):
    assert rule_of(draft(observed="The write wasn't applied once; the batch status wasn't shown."), fps)[0] is None
    assert rule_of(draft(observed='The status shown was not "rejected".'), fps)[0] is None


def test_rule2_quote_must_be_verbatim(fps):
    assert rule_of(draft(clause_quote="A repeated write must be applied once"), fps)[0] == "2"
    # whitespace differences are normalised
    q = "A repeated write with the same retry key\n   must be applied once"
    assert rule_of(draft(clause_quote=q), fps)[0] is None


def test_rule3_applies_to_clause_ref(fps):
    assert rule_of(draft(clause_ref="/v1/x"), fps)[0] == "3"


def test_schema_errors_block(fps):
    assert rule_of(draft(severity="huge"), fps)[0] == "1"
    assert rule_of(["not", "an", "object"], fps)[0] == "1"


# ---- fingerprint.py --------------------------------------------------------

def test_fingerprint_file_contains_no_plaintext(tmp_path, run):
    probes = tmp_path / "probes"
    probes.mkdir()
    (probes / "p1.py").write_text(PROBE)
    (tmp_path / "req.md").write_text(REQUIREMENTS)
    out = tmp_path / "fp" / "m1.bin"
    r = run("fingerprint.py", "export", "--probes", str(probes), "--requirements",
            str(tmp_path / "req.md"), "--salt-env", "FP_SALT", "--out", str(out),
            env={"FP_SALT": TEST_SALT})
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("FINGERPRINT OK probes=1 ")
    data = out.read_bytes()
    assert data and len(data) % 32 == 0
    for word in (b"zebra", b"tango", b"retry", b"receipt"):
        assert word not in data
        assert word.decode() not in r.stdout


def test_fingerprint_includes_probe_file_names(tmp_path):
    probes = tmp_path / "probes"
    probes.mkdir()
    (probes / "secret-name-alpha-beta.py").write_text("# id: P-1-1\n")
    digests, _, _ = fingerprint.export(probes, "", SALT)
    assert cc.fp_digest(SALT, "secret name alpha beta") in digests


def test_fingerprint_refuses_empty_probe_dir(tmp_path, run):
    (tmp_path / "probes").mkdir()
    (tmp_path / "req.md").write_text(REQUIREMENTS)
    r = run("fingerprint.py", "export", "--probes", str(tmp_path / "probes"), "--requirements",
            str(tmp_path / "req.md"), "--salt-env", "FP_SALT", "--out", str(tmp_path / "x.bin"),
            env={"FP_SALT": TEST_SALT})
    assert r.returncode == 3


# ---- CLI end to end --------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, run):
    probes = tmp_path / "probes"
    probes.mkdir()
    (probes / "p1.py").write_text(PROBE)
    (tmp_path / "req.md").write_text(REQUIREMENTS)
    fpdir = tmp_path / "artifacts" / "fp"
    r = run("fingerprint.py", "export", "--probes", str(probes), "--requirements",
            str(tmp_path / "req.md"), "--salt-env", "FP_SALT", "--out", str(fpdir / "m1.bin"),
            env={"FP_SALT": TEST_SALT})
    assert r.returncode == 0
    return tmp_path


def check(run, ws, d, env=None):
    p = ws / "draft.json"
    p.write_text(json.dumps(d) if not isinstance(d, str) else d)
    return run("warden.py", "check", "--ticket", str(p), "--requirements", str(ws / "req.md"),
               "--fingerprints", str(ws / "artifacts" / "fp"), "--salt-env", "FP_SALT",
               "--key-env", "WARDEN_KEY",
               env=env if env is not None else {"FP_SALT": TEST_SALT, "WARDEN_KEY": TEST_KEY})


def test_cli_pass_then_verify(run, workspace):
    r = check(run, workspace, draft())
    assert r.returncode == 0, r.stdout
    lines = r.stdout.splitlines()
    assert lines[0].startswith("WARDEN PASS ticket=T-1-1")
    stamped = json.loads(lines[1])
    assert stamped["stamp"].startswith("WARDEN-OK v1 ")
    (workspace / "t.json").write_text(lines[1])
    v = run("warden.py", "verify", "--ticket", str(workspace / "t.json"), "--key-env", "WARDEN_KEY",
            env={"WARDEN_KEY": TEST_KEY})
    assert v.returncode == 0 and v.stdout.startswith("WARDEN VERIFY OK")


def test_cli_block_exit_2_and_one_line(run, workspace):
    r = check(run, workspace, draft(observed="retry key zebra-tango gave different receipt hashes"))
    assert r.returncode == 2
    assert r.stdout.strip().splitlines() == [r.stdout.strip()]
    assert r.stdout.startswith("WARDEN BLOCK rule=5 ticket=T-1-1 fingerprint hits=")


def test_cli_invalid_json_is_block_rule_1(run, workspace):
    r = check(run, workspace, "{not json")
    assert r.returncode == 2 and "rule=1" in r.stdout


def test_cli_missing_secret_is_usage_error(run, workspace):
    r = check(run, workspace, draft(), env={"FP_SALT": TEST_SALT})
    assert r.returncode == 3 and "WARDEN_KEY" in r.stdout
    assert TEST_SALT not in r.stdout + r.stderr


def test_cli_bad_flag_is_exit_3_not_2(run):
    r = run("warden.py", "check", "--nope")
    assert r.returncode == 3


def test_cli_verify_unstamped_exit_1(run, tmp_path):
    (tmp_path / "t.json").write_text(json.dumps(draft()))
    r = run("warden.py", "verify", "--ticket", str(tmp_path / "t.json"), "--key-env", "WARDEN_KEY",
            env={"WARDEN_KEY": TEST_KEY})
    assert r.returncode == 1 and "unstamped" in r.stdout


def test_cli_reads_draft_from_stdin(run, workspace):
    r = run("warden.py", "check", "--ticket", "-", "--requirements", str(workspace / "req.md"),
            "--fingerprints", str(workspace / "artifacts" / "fp" / "m1.bin"), "--salt-env", "FP_SALT",
            "--key-env", "WARDEN_KEY", env={"FP_SALT": TEST_SALT, "WARDEN_KEY": TEST_KEY},
            input=json.dumps(draft()))
    assert r.returncode == 0, r.stdout


# ---- independent review findings M1, M2, M3, L1, L2 -----------------------------

def test_duplicate_keys_are_refused_by_the_stamp_check(run, tmp_path):
    # M1: json keeps the last duplicate; a reader may act on the first one
    stamped = cc.canonical_json(warden.stamp(draft(), KEY)).decode()
    forged = stamped.replace('{', '{"observed":"quantity 8675309 is what the check sends",', 1)
    assert json.loads(forged)["observed"] == draft()["observed"]          # the trick, as reported
    t = tmp_path / "t.json"
    t.write_text(forged)
    r = run("warden.py", "verify", "--ticket", str(t), env={"WARDEN_KEY": TEST_KEY})
    assert r.returncode == 1, r.stdout
    with pytest.raises(cc.DuplicateKeyError):
        cc.loads_strict(forged)


LEAK = "The write with retry key zebra-tango and expect identical receipt failed."


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)


@pytest.mark.parametrize("trick", [
    _fullwidth,                                             # fullwidth forms
    lambda t: t.replace("zebra", "zeb\u200bra"),             # zero-width space inside a word
    lambda t: t.replace("tango", "tan\u00adgo"),             # soft hyphen
    lambda t: t.replace("expect", "ex\u2060pect"),           # word joiner
    lambda t: " ".join(w[:1] + "\u034f" + w[1:] for w in t.split()),   # review 2: grapheme joiner
    lambda t: " ".join(w[:1] + "\ufe0f" + w[1:] for w in t.split()),   # review 2: variation selector
])
def test_unicode_tricks_do_not_hide_a_leak(fps, trick):
    # M2: the fold turns these back into the tokens the fingerprints were taken from
    assert rule_of(draft(observed=LEAK), fps)[0] == "5"     # the plain leak is caught
    assert rule_of(draft(observed=trick(LEAK)), fps)[0] in ("3", "5")


def test_non_ascii_text_needs_a_reason(fps):
    assert rule_of(draft(observed="A repeated write was applied twicе."), fps)[0] == "3"  # Cyrillic е
    req = REQUIREMENTS + "R-1.4 A café name may hold accented characters.\n"
    d = draft(observed="A café name with accents was refused.", clause_ref="R-1.4",
              clause_quote="A café name may hold accented characters.")
    assert warden.check_rules(d, req, fps, SALT, SCHEMA) is None


def test_fullwidth_brackets_and_slashes_are_caught(fps):
    assert rule_of(draft(observed="The reply to ／retry was ｛empty｝."), fps)[0] == "3"


def test_clause_ref_numbers_must_come_from_the_requirements(fps):
    # M3: clause_ref was exempt from rule 4
    assert rule_of(draft(clause_ref="qty 8675309"), fps)[0] == "4"
    assert rule_of(draft(clause_ref="R-1.1"), fps)[0] is None


def test_quoted_literal_must_be_a_whole_phrase(fps):
    # L1: 'tem' is a substring of "items" but not a phrase of the requirements
    assert rule_of(draft(observed="The status was 'tem' for the batch."), fps)[0] == "3"
    assert rule_of(draft(observed='The status was "rejected" for the batch.'), fps)[0] is None


def test_probe_ids_have_one_form():
    # L2: rule 3 recognises P-<m>-<n>, so that is the only id a probe may carry
    with pytest.raises(cc.CliError):
        cc.parse_probe_header("# id: dup-key-retry\n")
    assert cc.parse_probe_header("# id: P-2-14\n")["id"] == "P-2-14"


def test_ascii_text_is_unchanged_by_the_fold():
    s = "R-1.1 Every write request carries a retry key."
    assert cc.fold(s) == s and cc.tokens(s) == ["r", "1", "1", "every", "write", "request", "carries", "a",
                                                  "retry", "key"]


@pytest.mark.parametrize("pid", ["P\u20101\u20103", "P\u20111\u20113", "P\u22121\u22123", "P\u20131\u20133"])
def test_probe_ids_with_unicode_dashes_are_caught(fps, pid):
    # review 2, L2: any dash folds to "-", so the probe-id rule sees the id
    assert rule_of(draft(observed=f"Probe {pid} failed on the batch."), fps)[0] == "3"


@pytest.mark.parametrize("quoted", ["«zebra»", "‹zebra›", "„zebra“", "「zebra」", "『zebra』"])
def test_other_quote_styles_are_literals_too(fps, quoted):
    # review 2: a literal in any quote style must come from the requirements
    assert rule_of(draft(observed=f"The reply was {quoted} for the batch."), fps)[0] == "3"


def test_fold_keeps_ascii_and_composed_letters():
    assert cc.fold("plain ASCII - text") == "plain ASCII - text"
    assert cc.fold("cafe\u0301") == "café"
