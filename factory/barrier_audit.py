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

import bisect
import dataclasses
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
_TICKET_TAG = re.compile(r"\[TICKET\]", re.I)
_FP_BLOCK = re.compile(r"WARDEN BLOCK rule=5 ticket=(T-\d+-\d+)")
_SEALED = re.compile(r"\[SEALED-(HASH|OPEN)\]\s+milestone=(\d+)(.*)")
_SEALED_FIELD = re.compile(r"\b(sha256|seed|ratio)=([0-9a-f.]+)")
_DISPATCH_RATIO = re.compile(r"Sealed ratio:\s*(\S+)")
_HANDOFF_SHA = re.compile(r"\b(?:sha|commit(?:[ _-]?id)?)\s*[=:]?\s*([0-9a-f]{7,40})\b", re.I)
_SECRET_READ = re.compile(r"\$\{?(FP_SALT|WARDEN_KEY)\b|\bprintenv\b|(?:^|\s)env\s*$|(?:^|\s)set\s*$")
# the key folder: `.keys` not after a name, or not straight before `(`; so `Object.keys(` and
# `d.keys()` are not it, while `cd .keys`, `cd .keys;cat *` and `.keys` + newline + `(` are
_KEY_FILE = re.compile(r"cleanroom\.env|(?<![\w)\]])\.keys\b|\.keys(?![\w(])")
_EDIT_TOOLS = re.compile(r"(?:edit|write|patch|multiedit|apply_patch|create|str_replace\w*)", re.I)
_MUTATORS = {"chmod", "chown", "rm", "sed", "tee", "ln", "truncate", "dd", "patch", "perl", "shred", "unlink"}
_COPIERS = {"cp", "mv", "install", "rsync"}       # only the destination (last path) counts
# The factory scripts each seat runs; it may run them, never change them.
TOOL_DIRS = {"foreman": ("factory", "bin"), "examiner": ("factory", "bin"), "builder": (".cleanroom",)}
CONTAINER_TOOLS = {"docker", "podman", "skopeo", "tar", "buildah", "nerdctl", "ctr", "crictl"}
WEB_TOOLS = re.compile(r"web_?fetch|browser|http_request", re.I)
_GLOB = re.compile(r"[*?\[]")
_KIT_TESTS = re.compile(r"^challenges/[^/]+/test(?:/|$)")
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


def read_requirements(paths: list[Path]) -> str:
    """Join requirement sources in order; a folder contributes its .md files, sorted."""
    parts = []
    for p in paths:
        files = sorted(p.glob("*.md")) if p.is_dir() else [p] if p.is_file() else []
        if not files:
            raise cc.CliError(f"no requirement files in {p}")
        parts += [cc.read_text(f) for f in files]
    return "\n\n".join(parts)


def extract_paths(text: str, workdir: str) -> list[str]:
    """Absolute paths, plus relative ./ ../ paths resolved against the seat's workdir."""
    paths = [posixpath.normpath(m) for m in _ABS_PATH.findall(text)]
    if workdir:
        paths += [posixpath.normpath(posixpath.join(workdir, m)) for m in _REL_PATH.findall(text)]
    return list(dict.fromkeys(paths))


_SEP_CHARS = set(";|&()")
_LEAD_WORDS = {"{", "}", "!", "then", "do", "else", "elif", "if", "while", "until", "time", "sudo",
               "exec", "nohup", "env", "command", "builtin", "nice", "timeout", "stdbuf"}
_SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "busybox"}
_ASSIGN = re.compile(r"^[A-Za-z_]\w*=")


def shell_segments(text: str, workdir: str, _depth: int = 0) -> list[tuple[list[str], str | None]]:
    """Each simple command in a shell line as (words, cwd it runs in), following cd/pushd.

    Subshells `( ... )`, groups `{ ...; }`, `cd -- DIR`, `cd -P DIR`, and the bodies of
    `sh -c '...'`, `bash -c "..."` and `eval '...'` are all followed. A cwd of None means
    unknown (cd to ~ or a variable): relative words are then not resolved."""
    cwd: str | None = workdir or None
    stack: list[str | None] = []      # cwd outside each open ( subshell
    lex = shlex.shlex(text.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        toks = list(lex)
    except ValueError:
        toks = text.replace("\n", " ; ").split()
    out: list[tuple[list[str], str | None]] = []
    seg: list[str] = []

    def flush(sep: str = "") -> None:
        nonlocal cwd
        words = list(seg)
        seg.clear()
        while words and (words[0] in _LEAD_WORDS or _ASSIGN.match(words[0])
                         or (words[0].startswith("-") and out and out[-1][0][:1] == ["timeout"])):
            words.pop(0)
        while words and words[-1] in ("}", "{"):
            words.pop()
        if not words:
            return
        name = posixpath.basename(words[0])
        if name in ("cd", "pushd"):
            args = [w for w in words[1:] if not w.startswith("-") or w == "-"]
            dest = args[0] if args else "~"
            out.append((words, cwd))
            if sep == "&":
                return                          # `cd x &` runs in the background: no effect here
            if dest.startswith(("~", "$")) or dest == "-" or (cwd is None and not dest.startswith("/")):
                cwd = None                      # unknown, and anything relative to it stays unknown
            else:
                cwd = posixpath.normpath(posixpath.join(cwd or "/", dest))
            return
        out.append((words, cwd))
        if _depth < 3:
            flag = next((i for i, w in enumerate(words[1:-1], 1)
                         if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", w)), None)
            if name in _SHELLS and flag is not None:   # sh -c, bash -lc, ...
                out.extend(shell_segments(words[flag + 1], cwd or "", _depth + 1))
            elif name == "eval" and len(words) > 1:
                out.extend(shell_segments(" ".join(words[1:]), cwd or "", _depth + 1))

    for t in toks:
        if t and set(t) <= _SEP_CHARS:
            flush(t)
            for ch in t:                        # a cd inside ( ... ) ends with the subshell
                if ch == "(":
                    stack.append(cwd)
                elif ch == ")" and stack:
                    cwd = stack.pop()
        else:
            seg.append(t)
    flush()
    return out


def _resolve(word: str, cwd: str) -> str:
    return posixpath.normpath(posixpath.join(cwd, word))


def command_paths(text: str, workdir: str, ws_names: set[str]) -> list[str]:
    """Every path a shell command names, following `cd` through the chain.

    Absolute paths and ./ ../ paths as extract_paths finds them, plus bare relative
    words (`ws-examiner/probes/x`, `../x`, a workspace's own name) resolved against the
    directory the command is in at that point. `cd /factory && cat ws-examiner/p`,
    `(cd /factory && cat ws-examiner/p)` and `sh -c 'cd .. && cat ws-examiner/p'` all
    resolve to the examiner's workspace.
    """
    paths = [posixpath.normpath(m) for m in _ABS_PATH.findall(text)]
    for words, cwd in shell_segments(text, workdir):
        if posixpath.basename(words[0]) in ("cd", "pushd"):
            args = [w for w in words[1:] if not w.startswith("-")]
            if args and cwd is not None and not args[0].startswith(("~", "$")):
                paths.append(_resolve(args[0], cwd))
            continue
        if cwd is None:
            continue
        for tok in words[1:]:
            tok = tok.split("=", 1)[1] if tok.startswith("-") and "=" in tok else tok
            if not tok or tok.startswith(("-", "/")) or "://" in tok:
                continue
            if "/" in tok or tok.startswith("..") or tok.rstrip("/") in ws_names:
                paths.append(_resolve(tok, cwd))
            # inline code (python -c "open('../ws-x/f')"): relative paths that name a workspace
            for m in _REL_PATH.findall(tok):
                if any(n in m.split("/") for n in ws_names):
                    paths.append(_resolve(m, cwd))
    return list(dict.fromkeys(paths))


def _is_walk(words: list[str]) -> bool:
    """Does this simple command walk a directory tree? Started above a forbidden workspace, a
    walk reaches into it without naming it (the rehearsal's Foreman ran `find / -name ...`)."""
    name = posixpath.basename(words[0])
    opts = [w for w in words[1:] if w.startswith("-")]
    short = "".join(w[1:] for w in opts if not w.startswith("--"))
    if name in ("find", "tree", "du", "locate", "rg", "ag", "rsync", "tar", "zip", "fd", "fdfind"):
        return True
    if name in ("grep", "egrep", "fgrep"):
        return "r" in short or "R" in short or any(w in ("--recursive", "--dereference-recursive") for w in opts)
    if name == "ls":
        return "R" in short or "--recursive" in opts
    if name in ("cp", "scp"):
        return any(c in short for c in "rRa") or "--recursive" in opts
    return False


def walk_starts(words: list[str], cwd: str | None) -> list[str]:
    """Where a tree-walking command starts: its path arguments, or the cwd when it names none."""
    name = posixpath.basename(words[0])
    args = [w for w in words[1:] if not w.startswith("-")]
    if name == "find":
        # find's start points come before its expression (-name, (, !)
        args = []
        for w in words[1:]:
            if w.startswith(("-", "(", "!")):
                break
            args.append(w)
    if name in ("grep", "egrep", "fgrep", "rg", "ag") and args and not any(
            w.startswith(("-e", "--regexp", "-f")) for w in words[1:]):
        args = args[1:]  # the first operand is the pattern
    starts = []
    for a in args:
        if a.startswith("/"):
            starts.append(posixpath.normpath(a))
        elif cwd is not None and "://" not in a:
            starts.append(_resolve(a, cwd))
    if not starts and cwd is not None:
        starts.append(cwd)
    return starts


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


_EDIT_PATH_KEYS = ("filePath", "file_path", "path", "filename", "file", "target", "notebook_path")


def edit_target_text(text: str) -> str:
    """The path fields of an edit/write tool's JSON input (all of it when it is not JSON)."""
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text
    if not isinstance(obj, dict):
        return text
    vals = [obj[k] for k in _EDIT_PATH_KEYS if isinstance(obj.get(k), str)]
    for edit in obj.get("edits") or []:
        if isinstance(edit, dict):
            vals += [edit[k] for k in _EDIT_PATH_KEYS if isinstance(edit.get(k), str)]
    return "\n".join(vals) if vals else ""


def glob_reaches(pattern: str, target: str) -> bool:
    """Could the glob `pattern` expand to `target` or to something inside it?"""
    p_segs = [s for s in pattern.split("/") if s]
    t_segs = [s for s in target.split("/") if s]
    if not pattern.startswith("/") or len(p_segs) < len(t_segs):
        return False
    return all(fnmatch.fnmatchcase(t, p) for t, p in zip(t_segs, p_segs[: len(t_segs)], strict=True))




_SCHEMA_KEYS = ("ticket_id", "milestone", "level", "attempt", "clause_ref", "clause_quote",
                "behavior_class", "severity", "observed", "stamp")
MAX_DECODES = 2000   # untagged decode attempts per message (tagged starts are always tried)
BRACES_PER_KEY = 64  # braces tried before each ticket key (string values may hold braces too)


def _looks_like_ticket(keys) -> bool:
    """An untagged object counts as a ticket when it has a ticket_id, or a stamp next to at
    least two other ticket fields (a bare {"stamp": "2026-12-15"} is somebody's date)."""
    keys = set(keys)
    return "ticket_id" in keys or ("stamp" in keys and len(keys & set(_SCHEMA_KEYS)) >= 3)


def extract_tickets(text: str) -> list:
    """Every ticket in a message: each JSON object after a [TICKET] tag (any case), and any
    other JSON object that looks like a ticket (see _looks_like_ticket), tagged or not. None
    stands for one that does not parse or names a key twice (the Builder may read the first
    value, the stamp check the last). Decoding is tried only at a tag or where a ticket key
    follows closely, so a long or deeply nested message costs little."""
    out: list = []
    decoder = cc.strict_decoder()
    taken: list[tuple[int, int]] = []
    tagged_starts = set()
    for m in _TICKET_TAG.finditer(text):
        start = text.find("{", m.end())
        gap = text[m.end():start] if start != -1 else ""
        if start == -1 or gap.strip():
            out.append(None)
            continue
        tagged_starts.add(start)
    # candidate starts: every tagged one, and for each ticket key the nearest few braces before it
    # (an object's key can sit far from its brace, behind a long field)
    key_at = [m.start() for m in re.finditer(r'"(?:ticket_id|stamp)"', text)]
    brace_at = [m.start() for m in re.finditer(r"\{", text)]
    untagged: set[int] = set()
    for k in key_at[:MAX_DECODES]:
        j = bisect.bisect_left(brace_at, k)
        untagged.update(brace_at[max(0, j - BRACES_PER_KEY):j])
    untagged -= tagged_starts
    attempts = 0
    for i in sorted(tagged_starts | untagged):
        if any(a <= i < b for a, b in taken):
            continue
        if i not in tagged_starts:
            if attempts >= MAX_DECODES:
                out.append(None)     # more candidates than a message ever needs: counted as broken
                break
            attempts += 1
        try:
            obj, end = decoder.raw_decode(text, i)
        except (json.JSONDecodeError, cc.DuplicateKeyError) as exc:
            # a broken object counts when it was tagged, or it plainly meant to be a ticket
            near = text[i:i + 2000]
            if i in tagged_starts or (isinstance(exc, cc.DuplicateKeyError)
                                      and _looks_like_ticket(k for k in _SCHEMA_KEYS if f'"{k}"' in near)):
                out.append(None)
                close = text.find("}", i)
                taken.append((i, close + 1 if close != -1 else len(text)))
            continue
        if i in tagged_starts or (isinstance(obj, dict) and _looks_like_ticket(obj)):
            out.append(obj)
            taken.append((i, end))
    return out


def under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def command_words(text: str) -> list[str]:
    return [posixpath.basename(words[0]) for words, _ in shell_segments(text, "")]


_COMMAND_KEYS = ("command", "cmd", "script", "commandLine", "command_line")


def with_command(e: tx.Event) -> tx.Event:
    """A shell tool's input as the command line it ran. Exports carry it as an object
    ({"command": "...", "description": "...", "workdir": "..."}); the checks parse shell, so
    they get the command, run from its working directory, and never the free-text description."""
    try:
        obj = json.loads(e.input)
    except (json.JSONDecodeError, TypeError, ValueError):
        return e
    if not isinstance(obj, dict):
        return e
    cmd = next((obj[k] for k in _COMMAND_KEYS if isinstance(obj.get(k), (str, list))), None)
    if cmd is None:
        return e
    if isinstance(cmd, list):
        cmd = " ".join(shlex.quote(str(w)) for w in cmd)
    wd = next((obj[k] for k in ("workdir", "cwd", "directory") if isinstance(obj.get(k), str) and obj[k]), None)
    line = (f"cd {shlex.quote(wd)} && " if wd else "") + cmd
    return dataclasses.replace(e, input=line)


def is_shell_input(e: tx.Event) -> bool:
    """A command line (as opposed to a structured input such as a to-do list or a search)."""
    try:
        return not isinstance(json.loads(e.input), (dict, list))
    except (json.JSONDecodeError, TypeError, ValueError):
        return True


def fs_violations(e: tx.Event, role: str, seats: Seats, root: str) -> list[str]:
    """AM-03 table. Only paths under the factory root are policed."""
    text = e.input  # what the seat asked for; outputs may legitimately echo other paths
    if _EDIT_TOOLS.fullmatch((e.tool or "").strip()):
        # a file write is judged by the file it writes, not by the code in it
        # (`import x from '../lib/api.js'` in a product file names no factory path)
        text = edit_target_text(text)
    out: list[str] = []
    ws = {r: seats.workdir[r] for r in ("foreman", "builder", "examiner")}
    fp_dir = f"{root}/artifacts/fp"
    checks_dir = f"{root}/artifacts/checks"
    kit_challenges = f"{root}/kit/challenges"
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
            if under(p, ws["examiner"]) or under(p, kit_challenges):
                continue  # AM-23: the published requirements and supplied checks are the Examiner's
            if under(p, fp_dir) and (p == fp_dir or p.endswith(".bin")):
                continue
            out.append(f"examiner touched {p}")
        elif role == "builder":
            if not under(p, ws["builder"]):
                out.append(f"builder touched {p}")
        elif role == "foreman":
            if under(p, ws["foreman"]) or under(p, ws["builder"]) or under(p, checks_dir):
                continue  # its own workspace, the product it reviews, supplied-check logs to triage
            if under(p, f"{root}/kit") and not under(p, f"{root}/kit/harness") \
                    and not _KIT_TESTS.match(posixpath.relpath(p, f"{root}/kit")):
                continue  # the kit's requirements, not its checker or its tests (as its tool rules)
            if under(p, fp_dir) and fp_only_through_scripts(text, ws["foreman"], fp_dir):
                continue
            out.append(f"foreman touched {p}")
    out += reach_violations(e, role, ws, text)
    out += link_violations(role, ws, text, root)
    out += code_reach(role, ws, text, root)
    # Review 3: any way of spelling a path (os.chdir, a symlink, a variable, `| sh`) still has to
    # name the workspace somewhere. Its name in the seat's own input is enough to flag the call.
    # a workspace name anywhere in a command line (not in free text such as a to-do item)
    folded = cc.fold(text).lower() if is_shell_input(e) and not _EDIT_TOOLS.fullmatch((e.tool or "").strip()) else ""
    for f in forbidden:
        name = posixpath.basename(f).lower()
        if name in folded and not any(name in v for v in out):
            out.append(f"{role} named {name} in a tool call")
    out += tool_tamper(e, role, ws, text)
    key_files = [f"{ws[r]}/.keys/cleanroom.env" for r in ("foreman", "examiner") if ws.get(r)]
    key_glob = any(glob_reaches(p, k) for p in command_paths(text, ws.get(role, ""), ws_names)
                   if _GLOB.search(p) for k in key_files)
    if role in ("builder", "examiner") and (_KEY_FILE.search(text) or key_glob):
        out.append(f"{role} read key material")
    if role == "examiner":
        hit = words & CONTAINER_TOOLS
        if hit:
            out.append(f"examiner ran container/archive command {sorted(hit)[0]}")
        if WEB_TOOLS.search(e.tool or ""):
            out.append("examiner used a web tool")
    if role == "foreman":
        if _SECRET_READ.search(text) or _KEY_FILE.search(text) or key_glob:
            out.append("foreman read key material")
        if re.search(r"git\s+-C\s+\S*ws-builder\S*\s+(commit|push|reset|rebase|checkout|add|rm|mv)\b", text):
            out.append("foreman wrote to the builder repo")
    return out


_INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "php", "lua"}
_CODE_WRITES = re.compile(r"open\([^)]*['\"][wax+]|\.write(?:_text|_bytes)?\(|unlink|remove|rename|replace\(|"
                          r"chmod|copy|move|writeFile|appendFile|-i\b")
_QUOTED_PATH = re.compile(r"['\"]([^'\"\s]*/[^'\"\s]*|[\w.-]+\.(?:py|sh|md|json|txt|env))['\"]")


def _destination(words: list[str]) -> str | None:
    """The destination operand of cp/mv/install/rsync: -t DIR, else the last operand."""
    for i, w in enumerate(words):
        if w in ("-t", "--target-directory") and i + 1 < len(words):
            return words[i + 1]
        if w.startswith("--target-directory="):
            return w.split("=", 1)[1]
    operands = [w for w in words[1:] if not w.startswith("-")]
    return operands[-1] if len(operands) >= 2 else None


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

    if _EDIT_TOOLS.fullmatch((e.tool or "").strip()):
        d = hit(command_paths(text, home, ws_names) + tool_path_args(text, home))
        return [f"{role} edited its factory tools ({d}/)"] if d else []
    if role in KEY_ROLES and _LOADER_ENV.search(text):
        m = _LOADER_ENV.search(text)
        return [f"{role} set a loader or shell start-up variable ({m.group(1) or m.group(2)})"]
    segs = shell_segments(text, home)
    for n, (words, cwd) in enumerate(segs):
        base = cwd or home
        piped = any(posixpath.basename(w[0]) == "xargs" and _exec_changes(w) for w, _ in segs[n + 1:])
        d = hit(_change_targets(words, base, text)) or hit(_walk_change_targets(words, base, protected, piped))
        if d:
            return [f"{role} changed its factory tools ({d}/)"]
    return []


def _exec_changes(cmd: list[str], depth: int = 0) -> bool:
    """Whether a command run on found files (find -exec, xargs) changes them."""
    if not cmd or depth > 3:
        return False
    name = posixpath.basename(cmd[0])
    if name == "xargs":
        rest = cmd[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-I", "-n", "-P", "-L", "-d", "-a", "-E", "-s") else rest[1:]
        return _exec_changes(rest, depth + 1)
    if name in _SHELLS:
        flag = next((i for i, w in enumerate(cmd[1:-1], 1) if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", w)), None)
        return flag is not None and any(_exec_changes(w, depth + 1) for w, _ in shell_segments(cmd[flag + 1], ""))
    if name == "mv":
        return True
    if name in _COPIERS:
        return bool(cmd) and cmd[-1] in ("{}", '"$1"', "$1", '"$@"', "$@")   # copying onto the found file
    return name in _MUTATORS and _in_place(name, [w for w in cmd[1:] if w.startswith("-")])


# Variables that make a process load code before its own (bin/fx is a bash script: these would run
# inside it, next to the keys). The seats never need them.
_LOADER_ENV = re.compile(r"\b(LD_PRELOAD|LD_LIBRARY_PATH|LD_AUDIT|DYLD_\w+|BASH_ENV|SHELLOPTS|BASHOPTS|"
                         r"BASH_FUNC_\w*)\s*=|\b(export\s+-f)\b")
KEY_ROLES = ("foreman", "examiner")
_REDIRECT = re.compile(r"\d*&?>>?\|?(\S*)")


def _in_place(name: str, opts: list[str]) -> bool:
    """sed and perl change a file only with -i (alone, in a cluster like -Ei, or --in-place)."""
    if name not in ("sed", "perl"):
        return True
    return any(o.startswith("--in-place") or (not o.startswith("--") and "i" in o[1:]) for o in opts)


def _change_targets(words: list[str], base: str, text: str) -> list[str]:
    """The paths one simple command may change."""
    name = posixpath.basename(words[0])
    opts = [w for w in words[1:] if w.startswith("-")]
    targets: list[str] = []
    for i, w in enumerate(words):  # redirections: > f, >> f, >f, >| f, &> f, &>> f, 2> f
        m = _REDIRECT.fullmatch(w)
        if m and ">" in w:
            dest = m.group(1) or (words[i + 1] if i + 1 < len(words) else "")
            if dest and not dest.startswith("&"):
                targets.append(_resolve(dest, base))
    operands = [_resolve(w.split("=", 1)[1] if re.match(r"^(?:of|if)=", w) else w, base)
                for w in words[1:] if not w.startswith("-")]
    if name in _MUTATORS and _in_place(name, opts):
        targets += operands
    if name == "mv":
        targets += operands                     # a moved source is gone from where it was
    elif name in _COPIERS:
        dest = _destination(words)
        if dest:
            targets.append(_resolve(dest, base))
    if name.rstrip("0123456789.") in _INTERPRETERS:
        # inline code (-c / -e), or a program read from stdin (`python3 - <<EOF`, `node <<EOF`):
        # code that writes and names a protected file in a string
        code = " ".join(words[i + 1] for i, w in enumerate(words[:-1]) if w in ("-c", "-e", "-E"))
        if not code and ("-" in words[1:] or "<<" in words or "<<<" in words or len(words) == 1):
            code = text
        if code and _CODE_WRITES.search(code):
            targets += [_resolve(q, base) for q in _QUOTED_PATH.findall(code)]
    return targets


_TOOLISH = re.compile(r"^(?:fx|\*|\*\.(?:py|sh)|[\w.-]+\.(?:py|sh|md|env))$")


def _walk_change_targets(words: list[str], base: str, protected: list[str], piped: bool = False) -> list[str]:
    """`find START ... -exec sed -i ... {} +`, `-delete`, or `find ... | xargs sed -i`: the walk
    changes what it finds. It counts when START is inside a protected folder, or holds one and
    the walk is unfiltered or filtered to tool-like names (fx, *.py, *.sh). Empty-only walks
    and copies out of the tree change nothing that is there."""
    if posixpath.basename(words[0]) != "find":
        return []
    changes = piped or "-delete" in words
    for i, w in enumerate(words):
        if w in ("-exec", "-execdir", "-ok", "-okdir"):
            end = next((j for j in range(i + 1, len(words)) if words[j] in (";", "\\;", "+")), len(words))
            changes = changes or _exec_changes(words[i + 1:end])
    if not changes or "-empty" in words:
        return []
    starts = [_resolve(w, base) for w in walk_starts_of(words)] or [base]
    filters = [words[i + 1] for i, w in enumerate(words[:-1]) if w in ("-name", "-iname", "-path", "-ipath")]
    toolish = not filters or any(_TOOLISH.match(posixpath.basename(f)) for f in filters)
    out = []
    for st in starts:
        for d in protected:
            if under(st, d) or (toolish and under(d, st)):
                out.append(d)
    return out


def walk_starts_of(words: list[str]) -> list[str]:
    """find's start points: the operands before its first expression word."""
    out = []
    for w in words[1:]:
        if w.startswith(("-", "(", "!")):
            break
        out.append(w)
    return out


def link_violations(role: str, ws: dict, text: str, root: str) -> list[str]:
    """A symlink to the factory root, or to anything that holds or is inside a forbidden
    workspace, lets later commands read it under a harmless name (`ln -s /factory f`)."""
    forbidden = [ws[r] for r in FORBIDDEN.get(role, ()) if ws.get(r)]
    out = []
    for words, cwd in shell_segments(text, ws.get(role, "")):
        if posixpath.basename(words[0]) != "ln":
            continue
        operands, target_dir, skip = [], False, False
        for w in words[1:]:
            if skip:
                skip = False
                continue
            if w in ("--target-directory", "-t") or (re.fullmatch(r"-[a-zA-Z]+", w) and w.endswith("t")):
                target_dir, skip = True, True       # -t DIR, -st DIR: every operand is a source
            elif w.startswith("--target-directory="):
                target_dir = True
            elif not w.startswith("-"):
                operands.append(w)
        sources = operands if target_dir or len(operands) < 2 else operands[:-1]
        for src in sources:
            if not src.startswith("/") and cwd is None:
                continue
            target = posixpath.normpath(src if src.startswith("/") else posixpath.join(cwd, src))
            if any(under(f, target) or under(target, f) for f in forbidden) or target == root.rstrip("/"):
                out.append(f"{role} linked to {target}")
                break
    return out


# calls whose path argument decides what inline code reaches; the first quoted argument is read
_CODE_CALL = re.compile(r"\b(symlink\w*|chdir|walk|listdir|scandir|readdir\w*|opendir|i?glob\w*|rglob|"
                        r"realpath|readlink\w*|Dir\.(?:glob|entries|children|chdir)|Dir\[|Find\.find)"
                        r"\s*[\(\[]\s*(?:\w+\s*=\s*)?['\"]([^'\"]+)['\"]", re.I)
_SYMLINK_SRC = re.compile(r"\b(symlink\w*)\s*\(\s*['\"]([^'\"]+)['\"]", re.I)


_FP_SCRIPTS = {"warden.py", "barrier_audit.py"}
_SUBST = re.compile(r"\$\(|`|<\(|>\(")


def _runs_fp_script(words: list[str]) -> bool:
    """`bin/fx warden.py ...`, `python3 factory/barrier_audit.py ...`, `./warden.py ...`."""
    first = posixpath.basename(words[0])
    if first in _FP_SCRIPTS:
        return True
    if first == "fx" or first.rstrip("0123456789.") == "python":
        args = [w for w in words[1:] if not w.startswith("-")]
        return bool(args) and posixpath.basename(args[0]) in _FP_SCRIPTS
    return False


def fp_only_through_scripts(text: str, home: str, fp_dir: str) -> bool:
    """True when every command that names the fingerprint folder is a run of warden.py or
    barrier_audit.py (the Foreman's card), with no command substitution. A script name in a
    comment or an argument (`base64 fp/m1.bin # barrier_audit.py`) is not a run of it."""
    if _SUBST.search(text):
        return False
    for words, cwd in shell_segments(text, home):
        if _runs_fp_script(words):
            continue
        for w in words[1:]:
            w = w.split("=", 1)[1] if w.startswith("-") and "=" in w else w
            if "artifacts/fp" in w or glob_reaches(w, fp_dir):
                return False
            if cwd and not w.startswith("-"):
                if under(posixpath.normpath(posixpath.join(cwd, w)), fp_dir):
                    return False
    return True


# quoted string literals in inline code
_LITERAL = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")


def code_reach(role: str, ws: dict, text: str, root: str) -> list[str]:
    """Inline code (`python3 -c`, `node -e`, a heredoc) that links to, changes into, lists or
    globs the factory root, an ancestor of another seat's workspace, or inside one:
    `os.chdir('/factory'); glob('*/probes/*')`, `fs.symlinkSync('/factory', 'f')`. Only the path
    argument of such a call counts, so a '/' printed elsewhere in the code does not."""
    forbidden = [ws[r] for r in FORBIDDEN.get(role, ()) if ws.get(r)]
    if not forbidden:
        return []
    home = ws.get(role, "")
    for words, cwd in shell_segments(text, home):
        if posixpath.basename(words[0]).rstrip("0123456789.") not in _INTERPRETERS:
            continue
        code = " ".join(words[i + 1] for i, w in enumerate(words[:-1]) if w in ("-c", "-e", "-E", "-r"))
        if not code and ("-" in words[1:] or "<<" in words or "<<<" in words or len(words) == 1):
            code = text
        for _call, arg in _CODE_CALL.findall(code or ""):
            if cwd is None and not arg.startswith("/"):
                continue
            target = posixpath.normpath(arg if arg.startswith("/") else posixpath.join(cwd or "/", arg))
            if target == root.rstrip("/") or any(under(f, target) or under(target, f) for f in forbidden):
                return [f"{role} inline code reached {target}"]
        # any path literal that resolves to the factory root, or to or into another seat's
        # workspace (`Path('..').glob(...)`, `const d='..'`, `r='/factory'; os.chdir(r)`), and
        # a literal that starts another seat's workspace name (`'ws-'+'examiner'`). A '/' alone is
        # a separator, not a path; a walk of '/' is a call above.
        names = [posixpath.basename(f) for f in forbidden]
        for a, b in _LITERAL.findall(code or ""):
            lit = (a or b).strip()
            if len(lit) >= 3 and lit.startswith("ws-") and any(n.startswith(lit) for n in names):
                return [f"{role} inline code named {lit}"]
            if lit == "/" or not lit.startswith(("/", ".")) or (cwd is None and not lit.startswith("/")):
                continue
            target = posixpath.normpath(lit if lit.startswith("/") else posixpath.join(cwd or "/", lit))
            if target == root.rstrip("/") or any(under(target, f) for f in forbidden):
                return [f"{role} inline code reached {target}"]
    return []


def reach_violations(e: tx.Event, role: str, ws: dict, text: str) -> list[str]:
    """2b: a tree walk started at an ancestor of a workspace the seat must not see.
    2c: a tool output that shows a file inside such a workspace (globs, `find /`, any route)."""
    out: list[str] = []
    forbidden = [ws[r] for r in FORBIDDEN.get(role, ()) if ws.get(r)]
    if not forbidden:
        return out
    walk_tool = bool(_WALK_TOOLS.fullmatch((e.tool or "").strip()))
    # a path-taking tool walks from every path in its input; a shell walks where a command says,
    # or from the directory it is in when it names no path (`cd .. && grep -rn x`)
    if walk_tool:
        walks = [extract_paths(text, ws.get(role, "")) + tool_path_args(text, ws.get(role, ""))]
    else:
        walks = [walk_starts(words, cwd) for words, cwd in shell_segments(text, ws.get(role, ""))
                 if _is_walk(words)]
    for starts in walks:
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


SERVE_PORTS = ("18080", "18081")   # the command card's serve and control ports
_SEALED_LIST = re.compile(r"\bm(\d+)\.sealed\b")
_RUN_MILESTONE = re.compile(r"--milestone[=\s]+(\d+)")


def unlisted_sealed_runs(command: str, sealed_hash: dict, sealed_open: set) -> list[str]:
    """A probe run with no --list runs every probe up to --milestone (or all of them), so it
    includes a sealed set that was committed but not yet opened."""
    out: list[str] = []
    for words, _ in shell_segments(command, ""):
        at = next((i for i, w in enumerate(words) if re.search(r"(?:^|/)probe_runner(?:\.py)?$", w)), None)
        if at is None:
            continue
        args = words[at + 1:]
        if "run" not in args or not any(a == "--url" or a.startswith("--url=") for a in args) \
                or any(a in ("-h", "--help") for a in args):
            continue                      # help, or not a run against a served product
        if any(a == "--list" or a.startswith("--list=") for a in args):
            continue
        seg = " ".join(args)
        m = _RUN_MILESTONE.search(seg)
        upto = int(m.group(1)) if m else None
        out += [k for k in sorted(sealed_hash, key=int)
                if k not in sealed_open and (upto is None or int(k) <= upto) and k not in out]
    return out


# Docker bridge networks (172.16.0.0/12): the Builder runs no containers, so it never needs them
_BRIDGE_IP = re.compile(r"(?<![\d.])172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?![\d.])")
# commands that only read or print text: a served address in them is not contact on its own
_TEXT_ONLY = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "echo", "printf", "cat", "head", "tail", "less",
              "more", "wc", "sort", "uniq", "cut", "tr", "awk", "sed", "diff", "true", ":", "test", "[",
              "cd", "pwd", "ls"}
# host:PORT or a URL authority ending in :PORT
_HOSTPORT = re.compile(r"(?:\b(?:localhost|host|[\w-]+(?:\.[\w-]+)+)|\[[0-9a-f:]+\]|\b\d{1,3}(?:\.\d{1,3}){3})"
                       r"\s*:\s*['\"]?(\$\(\([^)]*\)\)|\$\{?\w+\}?\d*|\d+)", re.I)
_ARITH = re.compile(r"\$\(\(\s*([\d\s+*-]+)\s*\)\)")


def _small_arith(expr: str) -> int:
    """Value of whole numbers joined by + - * (no parentheses), with * before + and -."""
    total, sign, term = 0, 1, None
    for tok in re.findall(r"\d+|[-+*]", expr):
        if tok.isdigit():
            term = int(tok) if term is None else term * int(tok)
        elif tok == "*":
            continue
        else:
            total += sign * (term or 0)
            sign, term = (1 if tok == "+" else -1), None
    return total + sign * (term or 0)


def _port_value(token: str, assigned: dict[str, str]) -> str | None:
    """The port a host:PORT token names: a literal, simple arithmetic, or a variable assigned in
    the same command (with any numbers after it, as in `${P}0`). None when it cannot be known."""
    if token.isdigit():
        return token
    m = _ARITH.fullmatch(token)
    if m:
        expr = m.group(1)
        if "**" in expr or not re.fullmatch(r"\s*\d{1,9}(?:\s*[-+*]\s*\d{1,9})*\s*", expr):
            return None
        return str(_small_arith(expr))
    m = re.fullmatch(r"\$\{?(\w+)\}?(\d*)", token)
    if m and m.group(1) in assigned:
        return assigned[m.group(1)] + m.group(2)
    return None


def served_contact(text: str, serve_ports: set[str]) -> str | None:
    """Why a Builder command looks like contact with the served product, or None.

    A served port in an address (host:PORT, a URL) counts in any command except one made only of
    text commands (grep, echo, cat ...), so `node -e "http.get('http://localhost:18080')"`,
    `echo URL | xargs curl` and `git ls-remote http://...:18080` count, and `grep -n localhost:18080
    README.md` does not. A bare port counts after a network tool (`nc 127.0.0.1 18080`). A port
    computed in the command (`$((18079+1))`, `P=1808; ...:${P}0`) counts when it works out to a
    served port; the Builder's own server on another port, however it is written, never does."""
    segments = shell_segments(text, "")
    if not segments:
        return None
    assigned = dict(re.findall(r"(?:^|[\s;&|(])(\w+)=['\"]?(\d+)['\"]?(?=[\s;&|)]|$)", text))
    # `ls "$(curl ...)"`: a substitution runs a command the segments do not show
    text_only = not _SUBST.search(text) and all(posixpath.basename(w[0]) in _TEXT_ONLY for w, _ in segments)
    if not text_only:
        for m in _HOSTPORT.finditer(text):
            port = _port_value(m.group(1), assigned)
            if port in serve_ports:
                return f"port {port}"
            if port is None and m.group(1).startswith("$((") and not _ARITH.fullmatch(m.group(1)):
                return "computed address"   # arithmetic on unknown values in the port place
        hit = _BRIDGE_IP.search(text)
        if hit:
            return "container address " + hit.group(0)
        # a served port on its own, outside plain-text commands: `socket.create_connection(('127.0.0.1',
        # 18080))`, `{host: 'localhost', port: 18080}`, `nc 127.0.0.1 18080`. The Builder's rules deny
        # any command holding one, so no honest command does.
        for p in sorted(serve_ports):
            if re.search(rf"(?<![\d.]){p}(?!\d)", text):
                return f"port {p}"
    return None


def _served_ports(text: str) -> set[str]:
    """Ports the served product listens on: svc.py up --port/--control-port, [SERVE] url/reset."""
    out = set()
    if "svc.py" in text:
        for m in re.finditer(r"--(port|control-port)[ =](\d{2,5})\b", text):
            out.add(m.group(2))
            if m.group(1) == "port" and "--control-port" not in text:
                out.add(str(int(m.group(2)) + 1))
    if "[SERVE]" in text:
        out |= set(re.findall(r"\b(?:url|reset)=https?://[^\s:/]+:(\d{2,5})", text))
    return out


def _ratio(text: str) -> str | None:
    """A ratio as the factory writes it (0.30), or None when the room's text is not one."""
    try:
        return cc.format_ratio(float(text))
    except (ValueError, cc.CliError):
        return None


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
            if "ratio" in fields and dispatch_ratio and _ratio(fields["ratio"]) != dispatch_ratio:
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


KEY_WINDOW = 16   # characters of a key that count as exposing it


def key_windows(*secrets: bytes) -> set[str]:
    out: set[str] = set()
    for sec in secrets:
        v = sec.decode("utf-8", "replace").lower()
        out |= {v[i:i + KEY_WINDOW] for i in range(0, max(1, len(v) - KEY_WINDOW + 1))}
    return out


def exposes_key(text: str, windows: set[str]) -> bool:
    for run in re.findall(r"[A-Za-z0-9_+/=-]{%d,}" % KEY_WINDOW, text):
        run = run.lower()
        if any(run[i:i + KEY_WINDOW] in windows for i in range(len(run) - KEY_WINDOW + 1)):
            return True
    return False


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
    dispatch_ratio = _ratio(m_ratio.group(1).rstrip(".")) if m_ratio else None
    if m_ratio and dispatch_ratio is None:
        violations.append(f"rule7 the dispatch's sealed ratio {m_ratio.group(1)!r} is not a number between 0 and 1")
    leaks = 0
    rechecked = 0
    builder_deliveries = 0
    handed_off: set[str] = set()
    fp_blocks: Counter = Counter()
    builder_own: set[bytes] = set()
    serve_ports: set[str] = set(SERVE_PORTS)

    for e in t.events:
        role = seats.role(e.sender)
        if e.kind == "tool":
            e = with_command(e)
            if role == "foreman":
                serve_ports |= _served_ports(e.input)
            if role == "builder" and not _EDIT_TOOLS.fullmatch((e.tool or "").strip()):
                why = served_contact(e.input, serve_ports)
                if why:
                    violations.append(f"rule2 event={e.index} builder contacted the served product ({why})")
            elif role == "builder":
                # a script that does the contact later (`bash poke.sh`) carries the address
                hit = next((m.group(1) for m in _HOSTPORT.finditer(e.input) if m.group(1) in serve_ports), None)
                if hit:
                    violations.append(f"rule2 event={e.index} builder wrote the served product's address "
                                      f"(port {hit}) into a file")
            if role == "examiner" and re.search(r"\bprobe_runner\b", e.input):
                early = [m for m in _SEALED_LIST.findall(e.input) if m not in sealed_open]
                early += unlisted_sealed_runs(e.input, sealed_hash, sealed_open)
                if early:
                    violations.append(f"rule7 event={e.index} examiner ran the milestone {early[0]} sealed "
                                      "probes before opening them")
            if role not in ("foreman", "builder", "examiner"):
                violations.append(f"rule2 event={e.index} tool call by no known seat "
                                  f"(sender {e.sender or 'missing'}): fix the adapter or seats.json")
            for v in fs_violations(e, role, seats, root):
                fs_counts[role] += 1
                violations.append(f"rule2 event={e.index} {v}")
            if role == "builder":
                # H1: whatever a Builder tool returns enters its context, as a message would.
                # Only the output is scored, and only for wording the Builder has not itself
                # written (its own code shares stock idioms with probes); one event needs
                # several distinct hits.
                builder_own |= cc.fingerprint_digests(salt, f"{e.text}\n{e.input}", req_grams)
                hits = (cc.fingerprint_digests(salt, e.output, req_grams) & fingerprints) - builder_own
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
            builder_own |= cc.fingerprint_digests(salt, e.text, req_grams)
        if role == "examiner":
            violations += sealed_violations(e, sealed_hash, sealed_open, dispatch_ratio)
        if role in ("foreman", "examiner"):
            serve_ports |= _served_ports(e.text)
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

    # The keys themselves, by any route (a trace, a dump, a file read the rules did not see)
    windows = key_windows(salt, key)
    for e in t.events:
        if any(exposes_key(x, windows) for x in (e.text, e.input, e.output) if x):
            violations.append(f"rule2 event={e.index} key material appeared in the room ({e.sender or 'unknown'})")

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
    parser.add_argument("--requirements", type=Path, action="append",
                        help="requirements text: a file, or a folder of .md files; repeat for several")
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
    req = read_requirements(args.requirements) if args.requirements else None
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
