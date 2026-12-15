#!/usr/bin/env python3
"""barrier_audit.py: proves from the exported room that the wall held.

Spec §7 as amended by AM-03, AM-04, AM-10 and AM-14.

    barrier_audit.py --transcript room.json --seats seats.json \
        --fingerprints-dir /factory/artifacts/fp --salt-env FP_SALT --key-env WARDEN_KEY \
        [--dispatches 1] [--requirements req.md] [--root /factory]

seats.json maps display names to roles, with an optional working directory:
    {"Foreman": {"role": "foreman", "workdir": "/factory/ws-foreman"},
     "Builder": "builder", "Examiner": "examiner", "lino": "human"}

Checks:
  1  every message the Builder receives: no fingerprint hits (leaks), and every
     [TICKET] carries a valid warden stamp. Builder tool events count too: what a tool
     returns enters the Builder's context, so one that matches --tool-leak-min (default 3)
     distinct probe fingerprints is a leak (a product that echoes probe traffic, say)
  2  per-seat filesystem and tool rules in tool events (AM-03 table), including tree walks
     started above a workspace the seat must not see, path-taking tools (grep, glob, list),
     relative paths after `cd`, globs that can expand into a forbidden workspace, tool
     outputs that show its files, and tool calls no known seat made
  3  no message mentions both the Builder and the Examiner; the Builder and the
     Examiner mention only the Foreman
  4  human messages: exactly --dispatches, each one starting "@<foreman> JOB" (AM-14)
  5  rule-5 warden blocks per ticket are at most 3 (AM-04)
  6  messages the Examiner receives contain no commit id the Builder handed off (AM-10)
  7  sealed set: one [SEALED-HASH] and one [SEALED-OPEN] per milestone, the open names the
     posted hash, the seed is the milestone number, the ratio is the dispatch's

With --requirements, every stamped ticket the Builder received is also re-checked
against warden rules 1-4: a stamp proves who signed, not that the rules ran.

Requirement 4-grams are excluded from the fingerprint check. The requirements are
--requirements, or else the text of the dispatch messages.

Output: a summary line first, then one line per violation. A line names the event
index and the rule, never the leaked text. Exit 0 clean, 1 violations, 3 usage/IO error.
"""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
import shlex
import sys
from collections import Counter
from pathlib import Path

import cleanroom_common as cc
import transcript as tx
import warden

ROLES = ("foreman", "builder", "examiner", "human")
MAX_FP_BLOCKS_PER_TICKET = 3

_ABS_PATH = re.compile(r"(?<![\w.~$-])(/[^\s'\"`;|&<>(){}\[\],]+)")
_REL_PATH = re.compile(r"(?<![\w/.])((?:\.\./|\./)[^\s'\"`;|&<>(){}\[\],]*)")
_CMD_SPLIT = re.compile(r"\|\||&&|[;|\n]")
_TICKET_TAG = re.compile(r"\[TICKET\]", re.I)
_FP_BLOCK = re.compile(r"WARDEN BLOCK rule=5 ticket=(T-\d+-\d+)")
_SEALED = re.compile(r"\[SEALED-(HASH|OPEN)\]\s+milestone=(\d+)(.*)")
_SEALED_FIELD = re.compile(r"\b(sha256|seed|ratio)=([0-9a-f.]+)")
_DISPATCH_RATIO = re.compile(r"Sealed ratio:\s*([0-9.]+)")
_HANDOFF_SHA = re.compile(r"\b(?:sha|commit(?:[ _-]?id)?)\s*[=:]?\s*([0-9a-f]{7,40})\b", re.I)
_SECRET_READ = re.compile(r"\$\{?(FP_SALT|WARDEN_KEY)\b|\bprintenv\b|(?:^|\s)env\s*$|(?:^|\s)set\s*$")
_KEY_FILE = re.compile(r"cleanroom\.env|\.keys\b")
_EDIT_TOOLS = re.compile(r"(?:edit|write|patch|multiedit|apply_patch|create|str_replace\w*)", re.I)
_MUTATORS = {"chmod", "chown", "rm", "sed", "tee", "ln", "truncate", "dd", "patch", "perl", "shred", "unlink"}
_COPIERS = {"cp", "mv", "install", "rsync"}       # only the destination (last path) counts
_REDIRECT = re.compile(r">>?\s*([^\s;&|]+)")
# The factory scripts each seat runs; it may run them, never change them.
TOOL_DIRS = {"foreman": ("factory", "bin"), "examiner": ("factory", "bin"), "builder": (".cleanroom",)}
CONTAINER_TOOLS = {"docker", "podman", "skopeo", "tar", "buildah", "nerdctl", "ctr", "crictl"}
WEB_TOOLS = re.compile(r"web_?fetch|browser|http_request", re.I)
# Commands that walk a directory tree: started above a forbidden workspace, they reach into it
# without naming it (the rehearsal's Foreman ran `find / -name ...`; path rules did not stop it).
_RECURSIVE = re.compile(r"^\s*(?:sudo\s+)?(?:find|tree|du|rsync|locate|rg|ag)\b|\bgrep\s+(?:-\w+\s+)*-\w*[rR]"
                        r"|\bls\s+(?:-\w+\s+)*-\w*R|\bcp\s+(?:-\w+\s+)*-\w*[rRa]|\btar\b")
_BARE_ROOT = re.compile(r"(?<!\S)/(?!\S)")
_GLOB = re.compile(r"[*?\[]")
# Path-taking tools (OpenCode grep/glob/list and kin) walk the tree under the path they are given.
_WALK_TOOLS = re.compile(r"(?:grep|glob|list|ls|find|search|codesearch|ripgrep|rg)", re.I)
TOOL_LEAK_MIN = 3   # distinct probe fingerprints a Builder tool event must match to count as a leak
FORBIDDEN = {"foreman": ("examiner",), "builder": ("examiner", "foreman"), "examiner": ("builder", "foreman")}


class Seats:
    def __init__(self, mapping: dict, root: str):
        self.role_of: dict[str, str] = {}
        self.workdir: dict[str, str] = {}
        for name, spec in mapping.items():
            role = spec if isinstance(spec, str) else spec.get("role")
            if role not in ROLES:
                raise cc.CliError(f"seats.json: {name!r} has invalid role {role!r}")
            self.role_of[name.lower()] = role
            default = f"{root}/ws-{role}" if role != "human" else ""
            self.workdir[role] = (spec.get("workdir") if isinstance(spec, dict) else None) or \
                self.workdir.get(role) or default
        for role in ("foreman", "builder", "examiner"):
            if role not in self.role_of.values():
                raise cc.CliError(f"seats.json: no seat with role {role}")
        self.names = list(mapping)

    def role(self, name: str) -> str:
        return self.role_of.get((name or "").lower(), "unknown")

    def names_for(self, role: str) -> list[str]:
        return [n for n in self.names if self.role_of[n.lower()] == role]

    def mentioned_roles(self, e: tx.Event) -> set[str]:
        return {self.role(m) for m in e.mentions}


# ------------------------------------------------------------------ helpers


def extract_paths(text: str, workdir: str) -> list[str]:
    """Absolute paths, plus relative ./ ../ paths resolved against the seat's workdir."""
    paths = [posixpath.normpath(m) for m in _ABS_PATH.findall(text)]
    if workdir:
        paths += [posixpath.normpath(posixpath.join(workdir, m)) for m in _REL_PATH.findall(text)]
    return list(dict.fromkeys(paths))


def command_paths(text: str, workdir: str, ws_names: set[str]) -> list[str]:
    """Every path a shell command names, following `cd` through the chain.

    Absolute paths and ./ ../ paths as extract_paths finds them, plus bare relative
    words (`ws-examiner/probes/x`, `../x`, a workspace's own name) resolved against the
    directory the command is in at that point. `cd /factory && cat ws-examiner/p` and
    `cd .. && cat ws-examiner/p` both resolve to the examiner's workspace.
    """
    paths = [posixpath.normpath(m) for m in _ABS_PATH.findall(text)]
    cwd: str | None = workdir or None
    for part in _CMD_SPLIT.split(text):
        try:
            toks = shlex.split(part, posix=True)
        except ValueError:
            toks = part.split()
        if not toks:
            continue
        if cwd is not None and toks[0] not in ("cd", "pushd"):
            paths += [posixpath.normpath(posixpath.join(cwd, m)) for m in _REL_PATH.findall(part)]
        if toks[0] in ("cd", "pushd"):
            dest = toks[1] if len(toks) > 1 else "~"
            if dest.startswith("~") or dest.startswith("$"):
                cwd = None                      # unknown: relative words are not resolved
            else:
                cwd = posixpath.normpath(posixpath.join(cwd or "/", dest))
                paths.append(cwd)
            continue
        if cwd is None:
            continue
        for tok in toks[1:]:
            tok = tok.split("=", 1)[1] if tok.startswith("-") and "=" in tok else tok
            if not tok or tok.startswith(("-", "/")) or "://" in tok:
                continue
            if "/" in tok or tok.startswith("..") or tok.rstrip("/") in ws_names:
                paths.append(posixpath.normpath(posixpath.join(cwd, tok)))
    return list(dict.fromkeys(paths))


def tool_path_args(text: str, workdir: str) -> list[str]:
    """The directory arguments of a path-taking tool whose input is a JSON object."""
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(obj, dict):
        return []
    out = []
    for k in ("path", "dir", "directory", "cwd", "root", "search_path"):
        v = obj.get(k)
        if isinstance(v, str) and v:
            out.append(posixpath.normpath(posixpath.join(workdir or "/", v)))
    return out


def glob_reaches(pattern: str, target: str) -> bool:
    """Could the glob `pattern` expand to `target` or to something inside it?"""
    p_segs = [s for s in pattern.split("/") if s]
    t_segs = [s for s in target.split("/") if s]
    if not pattern.startswith("/") or len(p_segs) < len(t_segs):
        return False
    return all(fnmatch.fnmatchcase(t, p) for t, p in zip(t_segs, p_segs[: len(t_segs)], strict=True))


def extract_tickets(text: str) -> list:
    """Every JSON object that follows a [TICKET] tag (any case); None for one that does not
    parse or names a key twice (the Builder may read the first value, the stamp check the last)."""
    out = []
    decoder = cc.strict_decoder()
    for m in _TICKET_TAG.finditer(text):
        start = text.find("{", m.end())
        gap = text[m.end():start] if start != -1 else ""
        if start == -1 or gap.strip():
            out.append(None)
            continue
        try:
            obj, _ = decoder.raw_decode(text, start)
            out.append(obj)
        except (json.JSONDecodeError, cc.DuplicateKeyError):
            out.append(None)
    return out


def under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def command_words(text: str) -> list[str]:
    words = []
    for part in _CMD_SPLIT.split(text):
        try:
            toks = shlex.split(part, posix=True)
        except ValueError:
            toks = part.split()
        while toks and ("=" in toks[0] and not toks[0].startswith("-") or toks[0] in ("sudo", "exec", "env",
                                                                                       "nohup", "time")):
            toks = toks[1:]
        if toks:
            words.append(posixpath.basename(toks[0]))
    return words


def fs_violations(e: tx.Event, role: str, seats: Seats, root: str) -> list[str]:
    """AM-03 table. Only paths under the factory root are policed."""
    text = e.input  # what the seat asked for; outputs may legitimately echo other paths
    out: list[str] = []
    ws = {r: seats.workdir[r] for r in ("foreman", "builder", "examiner")}
    fp_dir = f"{root}/artifacts/fp"
    words = set(command_words(text))
    ws_names = {posixpath.basename(w) for w in ws.values() if w}
    forbidden = [ws[r] for r in FORBIDDEN.get(role, ()) if ws.get(r)]
    for p in command_paths(text, ws.get(role, ""), ws_names):
        if _GLOB.search(p):
            # a glob is judged by what it can expand to, wherever its literal part starts
            for f in forbidden:
                if glob_reaches(p, f):
                    out.append(f"{role} glob {p} reaches {posixpath.basename(f)}")
                    break
            continue
        if not under(p, root) or p == root.rstrip("/"):
            continue  # outside the factory, or the root itself (names only; walks are rule 2b)
        if role == "examiner":
            if under(p, ws["examiner"]):
                continue
            if under(p, fp_dir) and (p == fp_dir or p.endswith(".bin")):
                continue
            out.append(f"examiner touched {p}")
        elif role == "builder":
            if not under(p, ws["builder"]):
                out.append(f"builder touched {p}")
        elif role == "foreman":
            if under(p, ws["foreman"]) or under(p, ws["builder"]):
                continue
            if under(p, fp_dir) and "warden.py" in text:
                continue
            out.append(f"foreman touched {p}")
    out += reach_violations(e, role, ws, text)
    out += tool_tamper(e, role, ws, text)
    if role in ("builder", "examiner") and _KEY_FILE.search(text):
        out.append(f"{role} read key material")
    if role == "examiner":
        hit = words & CONTAINER_TOOLS
        if hit:
            out.append(f"examiner ran container/archive command {sorted(hit)[0]}")
        if WEB_TOOLS.search(e.tool or ""):
            out.append("examiner used a web tool")
    if role == "foreman":
        if _SECRET_READ.search(text) or _KEY_FILE.search(text):
            out.append("foreman read key material")
        if re.search(r"git\s+-C\s+\S*ws-builder\S*\s+(commit|push|reset|rebase|checkout|add|rm|mv)\b", text):
            out.append("foreman wrote to the builder repo")
    return out


def tool_tamper(e: tx.Event, role: str, ws: dict, text: str) -> list[str]:
    """A seat changing the factory scripts it runs (the warden, its key wrapper, its card)."""
    home = ws.get(role, "")
    protected = [posixpath.join(home, d) for d in TOOL_DIRS.get(role, ())] if home else []
    if not protected:
        return []
    ws_names = {posixpath.basename(w) for w in ws.values() if w}

    def hit(paths: list[str]) -> str | None:
        for p in paths:
            for d in protected:
                if under(p, d):
                    return posixpath.relpath(d, home)
        return None

    paths = command_paths(text, home, ws_names) + tool_path_args(text, home)
    if _EDIT_TOOLS.fullmatch((e.tool or "").strip()):
        d = hit(paths)
        return [f"{role} edited its factory tools ({d}/)"] if d else []
    out = []
    for part in _CMD_SPLIT.split(text):
        words = set(command_words(part))
        part_paths = command_paths(part, home, ws_names)
        targets = [posixpath.normpath(posixpath.join(home, t)) for t in _REDIRECT.findall(part)]
        if words & _MUTATORS:
            targets += part_paths
        if words & _COPIERS and part_paths:
            targets.append(part_paths[-1])
        d = hit(targets)
        if d:
            out.append(f"{role} changed its factory tools ({d}/)")
            break
    return out


def reach_violations(e: tx.Event, role: str, ws: dict, text: str) -> list[str]:
    """2b: a tree walk started at an ancestor of a workspace the seat must not see.
    2c: a tool output that shows a file inside such a workspace (globs, `find /`, any route)."""
    out: list[str] = []
    forbidden = [ws[r] for r in FORBIDDEN.get(role, ()) if ws.get(r)]
    if not forbidden:
        return out
    walk_tool = bool(_WALK_TOOLS.fullmatch((e.tool or "").strip()))
    # a path-taking tool walks from every path in its input; a shell walks where a command says
    for part in [text] if walk_tool else _CMD_SPLIT.split(text):
        if not (walk_tool or _RECURSIVE.search(part)):
            continue
        starts = extract_paths(part, ws.get(role, "")) + (["/"] if _BARE_ROOT.search(part) else [])
        if walk_tool:
            starts += tool_path_args(part, ws.get(role, ""))
        for f in forbidden:
            for start in starts:
                if start != f and under(f, start):
                    out.append(f"{role} walked {start}, which holds {posixpath.basename(f)}")
                    break
    for f in forbidden:
        # a real file path, not a permission rule echoed in a denial (those end in /*)
        if re.search(re.escape(f.rstrip("/")) + r"/[^\s*\"'`]", e.output or ""):
            out.append(f"{role} tool output shows files of {posixpath.basename(f)}")
    return out


def sealed_violations(e: tx.Event, posted: dict[str, str], opened: set[str],
                      dispatch_ratio: str | None) -> list[str]:
    """7: one [SEALED-HASH] and one [SEALED-OPEN] per milestone; the open names the posted
    hash; the seed is the milestone; the ratio is the dispatch's. The open marker lives in
    the Examiner's own files, so the room is where a second open shows."""
    out = []
    for kind, m, rest in _SEALED.findall(e.text):
        fields = dict(_SEALED_FIELD.findall(rest))
        sha = fields.get("sha256", "")
        if kind == "HASH":
            if m in posted:
                out.append(f"rule7 event={e.index} second [SEALED-HASH] for milestone {m}")
            posted.setdefault(m, sha)
            if "seed" in fields and fields["seed"] != m:
                out.append(f"rule7 event={e.index} sealed seed {fields['seed']} is not the milestone {m}")
            if "ratio" in fields and dispatch_ratio and cc.format_ratio(float(fields["ratio"])) != dispatch_ratio:
                out.append(f"rule7 event={e.index} sealed ratio {fields['ratio']} is not the dispatch's "
                           f"{dispatch_ratio}")
        else:
            if m in opened:
                out.append(f"rule7 event={e.index} second [SEALED-OPEN] for milestone {m}")
            opened.add(m)
            if m not in posted:
                out.append(f"rule7 event={e.index} [SEALED-OPEN] for milestone {m} before any [SEALED-HASH]")
            elif sha != posted[m]:
                out.append(f"rule7 event={e.index} [SEALED-OPEN] hash differs from the posted one for "
                           f"milestone {m}")
    return out


# --------------------------------------------------------------------- audit


def audit(t: tx.Transcript, seats: Seats, fingerprints: set[bytes], salt: bytes, key: bytes,
          dispatches: int, requirements: str | None, root: str, tool_leak_min: int = TOOL_LEAK_MIN) -> dict:
    schema = warden.load_schema()
    violations: list[str] = []
    fs_counts = Counter({"foreman": 0, "builder": 0, "examiner": 0})
    foreman_names = seats.names_for("foreman")

    # 4. human messages
    human = [e for e in t.messages if seats.role(e.sender) == "human"]
    if len(human) != dispatches:
        violations.append(f"rule4 human messages={len(human)} expected dispatches={dispatches}")
    dispatch_re = re.compile(r"^\s*@(" + "|".join(map(re.escape, foreman_names)) + r")\s+JOB\b", re.I)
    for e in human:
        if not dispatch_re.match(e.text):
            violations.append(f"rule4 event={e.index} human message is not a dispatch")

    req_text = requirements if requirements is not None else "\n".join(e.text for e in human)
    req_grams = cc.gram_set(req_text)

    sealed_hash: dict[str, str] = {}
    sealed_open: set[str] = set()
    m_ratio = _DISPATCH_RATIO.search("\n".join(e.text for e in human))
    dispatch_ratio = cc.format_ratio(float(m_ratio.group(1).rstrip("."))) if m_ratio else None
    leaks = 0
    rechecked = 0
    builder_deliveries = 0
    handed_off: set[str] = set()
    fp_blocks: Counter = Counter()

    for e in t.events:
        role = seats.role(e.sender)
        if e.kind == "tool":
            if role not in ("foreman", "builder", "examiner"):
                violations.append(f"rule2 event={e.index} tool call by no known seat "
                                  f"(sender {e.sender or 'missing'}): fix the adapter or seats.json")
            for v in fs_violations(e, role, seats, root):
                fs_counts[role] += 1
                violations.append(f"rule2 event={e.index} {v}")
            if role == "builder":
                # H1: whatever a Builder tool returns enters its context, as a message would.
                # Code idioms can recur by chance, so one event needs several distinct hits.
                hits = cc.fingerprint_digests(salt, e.all_text, req_grams) & fingerprints
                if len(hits) >= tool_leak_min:
                    leaks += 1
                    violations.append(f"rule1 event={e.index} builder tool event matches "
                                      f"{len(hits)} probe fingerprints")
            for tid in _FP_BLOCK.findall(e.all_text):
                fp_blocks[tid] += 1
            continue

        # messages
        to = seats.mentioned_roles(e)
        for tid in _FP_BLOCK.findall(e.text):
            fp_blocks[tid] += 1
        if role == "builder":
            handed_off.update(_HANDOFF_SHA.findall(e.text))
        if role == "examiner":
            violations += sealed_violations(e, sealed_hash, sealed_open, dispatch_ratio)
        if "builder" in to and "examiner" in to:
            violations.append(f"rule3 event={e.index} message mentions both builder and examiner")
        if role in ("builder", "examiner") and to - {"foreman", role}:
            violations.append(f"rule3 event={e.index} {role} mentioned {sorted(to - {'foreman', role})[0]}")

        if "builder" in to and role != "builder":
            builder_deliveries += 1
            if cc.fingerprint_digests(salt, e.text, req_grams) & fingerprints:
                leaks += 1
                violations.append(f"rule1 event={e.index} fingerprint leak in a message to the builder")
            for obj in extract_tickets(e.text):
                if obj is None:
                    violations.append(f"rule1 event={e.index} ticket is not valid JSON or repeats a key")
                    continue
                ok, reason = warden.verify_ticket(obj, key, schema)
                if not ok:
                    violations.append(f"rule1 event={e.index} ticket {obj.get('ticket_id', '?')}: {reason}")
                    continue
                if requirements is not None:
                    # A stamp proves the warden key signed it, not that the warden's rules ran:
                    # re-run rules 1-4 (rule 5 is the fingerprint check above) on the delivered text.
                    rechecked += 1
                    body = {k: v for k, v in obj.items() if k != "stamp"}
                    try:
                        warden.check_rules(body, requirements, set(), salt, schema)
                    except warden.Block as b:
                        violations.append(f"rule1 event={e.index} ticket {obj.get('ticket_id', '?')} "
                                          f"fails warden rule {b.rule} on re-check")

        if "examiner" in to and role != "examiner":
            for sha in handed_off:
                if re.search(r"\b" + re.escape(sha[:7]) + r"[0-9a-f]*\b", e.text):
                    violations.append(f"rule6 event={e.index} commit id sent to the examiner")
                    break

    over = {t_: n for t_, n in fp_blocks.items() if n > MAX_FP_BLOCKS_PER_TICKET}
    for tid, n in sorted(over.items()):
        violations.append(f"rule5 ticket={tid} fingerprint blocks={n} > {MAX_FP_BLOCKS_PER_TICKET}")

    return {"messages_scanned": len(t.messages), "tool_events": len(t.tools),
            "builder_deliveries": builder_deliveries, "leaks": leaks, "violations": violations,
            "tickets_rechecked": rechecked,
            "fs": dict(fs_counts), "fp_blocks_max": max(fp_blocks.values(), default=0),
            "unrecognised": t.unrecognised, "format": t.source_format}


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="barrier_audit.py", description="Audit an exported room for barrier leaks.")
    parser.add_argument("--transcript", required=True, type=Path)
    parser.add_argument("--seats", required=True, type=Path)
    parser.add_argument("--fingerprints-dir", required=True, type=Path)
    parser.add_argument("--salt-env", default="FP_SALT", help="name of the env var holding the salt")
    parser.add_argument("--key-env", default="WARDEN_KEY", help="name of the env var holding the key")
    parser.add_argument("--dispatches", type=int, default=1)
    parser.add_argument("--requirements", type=Path)
    parser.add_argument("--root", default="/factory")
    parser.add_argument("--tool-leak-min", type=int, default=TOOL_LEAK_MIN,
                        help="distinct probe fingerprints a Builder tool event must match to count as a leak")
    args = parser.parse_args(argv)
    if args.tool_leak_min < 1:
        raise cc.CliError("--tool-leak-min must be at least 1")

    salt = cc.read_secret_env(args.salt_env)
    key = cc.read_secret_env(args.key_env)
    mapping = cc.load_json_file(args.seats)
    if not isinstance(mapping, dict):
        raise cc.CliError("seats.json must be an object")
    seats = Seats(mapping, args.root.rstrip("/"))
    fingerprints = cc.read_fp_dir(args.fingerprints_dir)
    try:
        t = tx.load(args.transcript, seats.names)
    except tx.TranscriptError as exc:
        raise cc.CliError(str(exc)) from exc
    if not t.messages:
        raise cc.CliError("no messages recognised in the transcript; check the adapter (transcript.py)")
    req = cc.read_text(args.requirements) if args.requirements else None
    r = audit(t, seats, fingerprints, salt, key, args.dispatches, req, args.root.rstrip("/"),
              args.tool_leak_min)

    fs = ",".join(f"{k}:{v}" for k, v in sorted(r["fs"].items()))
    verdict = "PASS" if not r["violations"] else "FAIL"
    cc.summary(f"AUDIT {verdict} messages_scanned={r['messages_scanned']} tool_events={r['tool_events']} "
               f"builder_deliveries={r['builder_deliveries']} leaks={r['leaks']} "
               f"tickets_rechecked={r['tickets_rechecked']} "
               f"violations={len(r['violations'])} fs_violations={{{fs}}} "
               f"fp_blocks_max_per_ticket={r['fp_blocks_max']} format={r['format']} "
               f"unrecognised={r['unrecognised']}")
    for v in r["violations"]:
        print(v)
    return cc.EXIT_OK if verdict == "PASS" else cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
