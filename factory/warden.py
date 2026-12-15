#!/usr/bin/env python3
"""warden.py: validates, sanitises, fingerprint-checks and stamps every ticket.

Spec §6 (warden rules) as amended by AM-01, AM-04 and AM-12.

    warden.py check  --ticket draft.json --requirements req.md \
                     --fingerprints /factory/artifacts/fp --salt-env FP_SALT --key-env WARDEN_KEY
    warden.py verify --ticket t.json --key-env WARDEN_KEY

check   exit 0: line 1 is the summary, line 2 is the stamped ticket (canonical JSON).
        exit 2: BLOCK. One line naming the first rule that fired. A fingerprint
                block (rule 5) reports only the hit count, never the matching text.
        exit 3: usage or I/O error.
verify  exit 0 valid stamp; exit 1 invalid; exit 3 usage or I/O error.

Rules, in order; the first failure blocks:
  W0  a draft must not already carry a stamp
  1   schema valid (the schema also enforces: example only at level 2)
  1b  the milestone inside ticket_id equals the milestone field
  2   clause_quote is a verbatim substring of the requirements (whitespace-normalised)
  3   free text (clause_ref, observed, example) has no code fences, braces,
      square or angle brackets, URL paths, probe ids, or quoted literals absent
      from the requirements
  4   every number in observed and example also appears in the requirements
  5   no 4-gram of the draft's free text matches the Examiner's fingerprints
      (4-grams that occur in the requirements are ignored)
  6   stamp = "WARDEN-OK v1 " + HMAC-SHA256(WARDEN_KEY, canonical_json(ticket))
"""

from __future__ import annotations

import hmac
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import cleanroom_common as cc
import schemalite

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "ticket.schema.json"
STAMP_PREFIX = f"WARDEN-OK {cc.FORMAT_VERSION} "
STAMP_RE = re.compile(r"^WARDEN-OK v1 ([0-9a-f]{64})$")

FREE_TEXT_FIELDS = ("clause_ref", "observed", "example")
NUMBER_FIELDS = ("clause_ref", "observed", "example")
FINGERPRINT_FIELDS = ("clause_ref", "clause_quote", "observed", "example")

_CODE_FENCE = re.compile(r"`{3}|~{3}")
_BRACKETS = re.compile(r"[{}\[\]<>]")
_URL_PATH = re.compile(r"/\w")
_PROBE_ID = re.compile(r"\b[Pp]-\d+-\d+\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Quoted literals: "..", `..`, “..”, ‘..’, «..», ‹..›, „..“, ‚..‘, 「..」, 『..』, and '..'
# when not an apostrophe inside a word.
_QUOTED = [
    re.compile(r'"([^"]*)"'),
    re.compile(r"`([^`]*)`"),
    re.compile(r"“([^”]*)”"),
    re.compile(r"‘([^’]*)’"),
    re.compile(r"«([^»]*)»"),
    re.compile(r"‹([^›]*)›"),
    re.compile(r"„([^“”]*)[“”]"),
    re.compile(r"‚([^‘’]*)[‘’]"),
    re.compile(r"「([^」]*)」"),
    re.compile(r"『([^』]*)』"),
    re.compile(r"(?<!\w)'([^']*)'(?!\w)"),
]


@dataclass
class Block(Exception):  # not frozen: raising sets __traceback__
    rule: str
    detail: str


def load_schema() -> dict:
    schema = cc.load_json_file(SCHEMA_PATH)
    schemalite.check_schema(schema)
    return schema


# ---------------------------------------------------------------------- rules


def _whole_phrase_in(phrase: str, text: str) -> bool:
    """The phrase occurs in text as whole words: 'tem' is not in 'items'."""
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def _numbers(text: str) -> set[str]:
    return {m.group(0) for m in _NUMBER.finditer(text)}


def check_rules(draft, requirements: str, fingerprints: set[bytes], salt: bytes, schema: dict) -> None:
    """Raise Block for the first rule that fails. Returns None when all pass."""
    if not isinstance(draft, dict):
        raise Block("1", "ticket must be a JSON object")
    if "stamp" in draft:
        raise Block("W0", "draft already carries a stamp; only the warden stamps")

    errors = schemalite.validate(draft, schema)
    if errors:
        raise Block("1", "schema: " + "; ".join(errors[:3]))

    id_milestone = int(draft["ticket_id"].split("-")[1])
    if id_milestone != int(draft["milestone"]):
        raise Block("1b", f"ticket_id milestone {id_milestone} != milestone {int(draft['milestone'])}")

    requirements = cc.fold(requirements)
    req_norm = cc.normalize_ws(requirements)
    if cc.normalize_ws(cc.fold(draft["clause_quote"])) not in req_norm:
        raise Block("2", "clause_quote is not a verbatim substring of the requirements")

    req_chars = set(requirements)
    for field in FREE_TEXT_FIELDS:
        text = draft.get(field)
        if text is None:
            continue
        text = cc.fold(text)
        foreign = sorted({ch for ch in text if ch.isalnum() and not ch.isascii() and ch not in req_chars})
        if foreign:
            raise Block("3", f"{field}: non-ASCII word characters the requirements do not use")
        if _CODE_FENCE.search(text):
            raise Block("3", f"{field}: code fence")
        if _BRACKETS.search(text):
            raise Block("3", f"{field}: braces or brackets")
        if _URL_PATH.search(text):
            raise Block("3", f"{field}: URL path (a slash followed by a word character)")
        if _PROBE_ID.search(text):
            raise Block("3", f"{field}: probe id")
        for pattern in _QUOTED:
            for m in pattern.finditer(text):
                literal = cc.normalize_ws(m.group(1))
                if literal and not _whole_phrase_in(literal, req_norm):
                    raise Block("3", f"{field}: quoted literal not found in the requirements")

    req_numbers = _numbers(requirements)
    for field in NUMBER_FIELDS:
        text = draft.get(field)
        if text is None:
            continue
        text = cc.fold(text)
        missing = sorted(_numbers(text) - req_numbers)
        if missing:
            raise Block("4", f"{field}: number(s) not in the requirements: {', '.join(missing)}")

    req_grams = cc.gram_set(requirements)
    hits = 0
    for field in FINGERPRINT_FIELDS:
        text = draft.get(field)
        if text is None:
            continue
        hits += len(cc.fingerprint_digests(salt, text, req_grams) & fingerprints)
    if hits:
        # AM-04: never reveal which gram matched.
        raise Block("5", f"fingerprint hits={hits}")


def stamp(ticket: dict, key: bytes) -> dict:
    out = dict(ticket)
    out.pop("stamp", None)
    out["stamp"] = STAMP_PREFIX + cc.hmac_hex(key, cc.canonical_json(ticket))
    return out


def verify_ticket(ticket, key: bytes, schema: dict) -> tuple[bool, str]:
    """Check a stamped ticket. Returns (ok, reason). Used by barrier_audit too."""
    if not isinstance(ticket, dict):
        return False, "not a JSON object"
    stamp_value = ticket.get("stamp")
    if not isinstance(stamp_value, str):
        return False, "unstamped"
    m = STAMP_RE.match(stamp_value)
    if not m:
        return False, "malformed stamp"
    errors = schemalite.validate(ticket, schema)
    if errors:
        return False, "schema: " + "; ".join(errors[:3])
    body = {k: v for k, v in ticket.items() if k != "stamp"}
    expected = cc.hmac_hex(key, cc.canonical_json(body))
    if not hmac.compare_digest(expected, m.group(1)):
        return False, "stamp does not match ticket content"
    return True, "ok"


# ------------------------------------------------------------------------ CLI


def _read_ticket(arg: str):
    raw = sys.stdin.read() if arg == "-" else cc.read_text(Path(arg))
    try:
        return cc.loads_strict(raw)
    except (json.JSONDecodeError, cc.DuplicateKeyError):
        return _INVALID


_INVALID = object()


def _load_fingerprints(path: Path) -> set[bytes]:
    if path.is_dir():
        return cc.read_fp_dir(path)
    if path.is_file():
        return cc.read_fp_file(path)
    raise cc.CliError(f"fingerprints not found: {path}")


def cmd_check(args) -> int:
    salt = cc.read_secret_env(args.salt_env)
    key = cc.read_secret_env(args.key_env)
    requirements = cc.read_text(args.requirements)
    fingerprints = _load_fingerprints(args.fingerprints)
    schema = load_schema()
    draft = _read_ticket(args.ticket)
    tid = draft.get("ticket_id", "?") if isinstance(draft, dict) else "?"
    try:
        if draft is _INVALID:
            raise Block("1", "draft is not valid JSON")
        check_rules(draft, requirements, fingerprints, salt, schema)
    except Block as b:
        cc.summary(f"WARDEN BLOCK rule={b.rule} ticket={tid} {b.detail}")
        return cc.EXIT_BLOCK
    stamped = stamp(draft, key)
    cc.summary(f"WARDEN PASS ticket={tid} level={draft['level']} attempt={draft['attempt']}")
    print(cc.canonical_json(stamped).decode("utf-8"))
    return cc.EXIT_OK


def cmd_verify(args) -> int:
    key = cc.read_secret_env(args.key_env)
    ticket = _read_ticket(args.ticket)
    if ticket is _INVALID:
        cc.summary("WARDEN VERIFY FAIL ticket=? not valid JSON")
        return cc.EXIT_FAIL
    ok, reason = verify_ticket(ticket, key, load_schema())
    tid = ticket.get("ticket_id", "?") if isinstance(ticket, dict) else "?"
    cc.summary(f"WARDEN VERIFY {'OK' if ok else 'FAIL'} ticket={tid} {reason}")
    return cc.EXIT_OK if ok else cc.EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="warden.py", description="Validate, fingerprint-check and stamp tickets.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check", help="check a draft and print the stamped ticket")
    ck.add_argument("--ticket", required=True, help="draft JSON file, or - for stdin")
    ck.add_argument("--requirements", required=True, type=Path)
    ck.add_argument("--fingerprints", required=True, type=Path, help="a .bin file or a directory of them")
    ck.add_argument("--salt-env", default="FP_SALT", help="name of the env var holding the salt")
    ck.add_argument("--key-env", default="WARDEN_KEY", help="name of the env var holding the key")
    vf = sub.add_parser("verify", help="verify a stamped ticket")
    vf.add_argument("--ticket", required=True, help="stamped JSON file, or - for stdin")
    vf.add_argument("--key-env", default="WARDEN_KEY", help="name of the env var holding the key")
    args = parser.parse_args(argv)
    return cmd_check(args) if args.cmd == "check" else cmd_verify(args)


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
