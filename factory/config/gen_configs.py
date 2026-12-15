#!/usr/bin/env python3
"""gen_configs.py: write every seat config from one ordered rule list.

    python3 factory/config/gen_configs.py          # rewrite the files beside this script
    python3 factory/config/gen_configs.py --check  # exit 1 if a committed file is stale (CI)

Outputs, per role (foreman, builder, examiner):

  opencode.<role>.jsonc    OpenCode V1, the `opencode` binary (1.19.x), which BAND runs.
                           Format: "permission": {tool: action | {pattern: action}}.
  opencode2.<role>.jsonc   OpenCode V2 (`opencode2`): "permissions": [{action, resource, effect}].
  claude.<role>.settings.json   Claude Code fallback (strict JSON).

Both OpenCode formats: the LAST matching rule wins, and an unmatched call is "ask", which
stalls an unattended seat. Checked against opencode 1.19.6 on 2026-12-12: with
{"*": "allow", "docker *": "deny"} docker is denied; with the order reversed it is allowed.
So every list opens with explicit allows, and the denies come after them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLES = ("foreman", "builder", "examiner")
PATH_TOOLS = ("read", "edit", "glob", "grep", "list")   # tools whose resource is a file path
SIMPLE_V1 = {"webfetch", "websearch", "question", "doom_loop", "todowrite"}  # V1: one action, no patterns

Rule = tuple[str, str, str]  # (tool, pattern, effect)


def base() -> list[Rule]:
    rules: list[Rule] = [(t, "*", "allow") for t in PATH_TOOLS + ("bash", "task")]
    rules += [("external_directory", "*", "deny"), ("webfetch", "*", "deny"), ("websearch", "*", "deny"),
              ("question", "*", "deny"),   # a question to the user stalls an unattended seat
              ("doom_loop", "*", "deny"),  # V1 asks by default when a call repeats; asking stalls
              ("todowrite", "*", "allow"),
              ("skill", "*", "deny")]      # skills come from user-level folders (~/.claude, ~/.config): not ours
    return rules


def walls(*dirs: str) -> list[Rule]:
    rules: list[Rule] = []
    for d in dirs:
        rules += [(t, f"/factory/{d}/*", "deny") for t in PATH_TOOLS]
        if d.startswith("ws-"):
            # a workspace name anywhere in a command: covers links, chdir in inline code and
            # relative forms the path patterns miss. Workspace names appear in no ordinary command.
            rules += [("bash", f"*{d}*", "deny")]
        else:
            rules += [("bash", f"*/factory/{d}*", "deny"), ("bash", f"*../{d}*", "deny")]
    return rules


SECRETS: list[Rule] = [(t, "*.keys*", "deny") for t in PATH_TOOLS] + [
    # the key folder by path (`.keys/`, `.keys` at the end or before a space or quote), not
    # `Object.keys(` or `d.keys()` in inline code
    ("bash", "*.keys/*", "deny"), ("bash", "*.keys", "deny"), ("bash", "*.keys *", "deny"),
    ("bash", "*.keys'*", "deny"), ("bash", "*.keys\"*", "deny"), ("bash", "*cleanroom.env*", "deny"), ("bash", "printenv *", "deny"), ("bash", "env", "deny"),
    ("bash", "set", "deny"), ("bash", "*$FP_SALT*", "deny"), ("bash", "*$WARDEN_KEY*", "deny"),
    ("bash", "*/proc/*/environ*", "deny")]
def tools_frozen(*dirs: str) -> list[Rule]:
    """The factory scripts a seat runs are never edited by it (they are installed read-only)."""
    rules: list[Rule] = [("edit", f"/factory/{d}/*", "deny") for d in dirs]
    rules += [("bash", f"chmod *{d}*", "deny") for d in dirs]
    return rules


# variables that make bin/fx (a bash script that reads the keys) load code before its own
LOADER: list[Rule] = [("bash", f"*{v}*", "deny")
                      for v in ("LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "DYLD_", "BASH_ENV",
                                "SHELLOPTS", "BASHOPTS", "BASH_FUNC", "export -f")]

RUNTIMES: list[Rule] = [("bash", f"{t} *", "deny")
                        for t in ("docker", "podman", "nerdctl", "skopeo", "kubectl", "ssh", "scp")]

RULES: dict[str, list[Rule]] = {
    "builder": base() + walls("ws-examiner", "ws-foreman", "artifacts", "kit") + RUNTIMES + SECRETS
    + tools_frozen("ws-builder/.cleanroom")
    # the served product's ports: what reaches them is probe traffic, never the Builder's to read
    + [("bash", f"*{port}*", "deny") for port in ("18080", "18081")]
    # Docker bridge addresses (172.16.0.0/12): the Builder runs no containers, so a command naming
    # one can only be reaching the served product around its ports
    + [("bash", f"*172.{n}.*", "deny") for n in range(16, 32)]
    # links: a link to the root or a sibling workspace turns every path rule into a no-op
    + [("bash", p, "deny") for p in ("ln *", "* ln *", "*/ln *", "*\\ln *", "*symlink*")],
    "examiner": base() + [
        ("external_directory", "/factory/artifacts/fp/*", "allow"),
        ("read", "/factory/artifacts/fp/*", "deny"),  # the Examiner writes fingerprints, never reads them back
        ("external_directory", "/factory/kit/challenges/*", "allow"),  # requirements and supplied checks
    ] + walls("ws-builder", "ws-foreman", "artifacts/checks") + RUNTIMES + SECRETS + LOADER
    + tools_frozen("ws-examiner/factory", "ws-examiner/bin"),
    "foreman": base() + [
        ("external_directory", "/factory/*", "allow"),
        ("external_directory", "/factory/ws-examiner/*", "deny"),
        ("read", "/factory/artifacts/*", "deny"),     # fingerprints only through bin/fx warden.py
        ("grep", "/factory/artifacts/*", "deny"),
        ("read", "/factory/artifacts/checks/*", "allow"),  # supplied-check logs: the Foreman triages them
        ("grep", "/factory/artifacts/checks/*", "allow"),
        ("bash", "cat /factory/artifacts/*", "deny"), ("bash", "xxd *", "deny"),
        ("bash", "od *", "deny"), ("bash", "hexdump *", "deny"),
        ("edit", "/factory/ws-builder/*", "deny"),    # the Foreman never writes product code
        ("bash", "git -C /factory/ws-builder commit *", "deny"),
        ("bash", "git -C /factory/ws-builder push *", "deny"),
        ("bash", "git -C /factory/ws-builder reset *", "deny"),
    ] + walls("ws-examiner", "kit/harness") + [
        (t, "/factory/kit/challenges/*/test/*", "deny") for t in PATH_TOOLS  # requirements, not test code
    ] + SECRETS + LOADER + tools_frozen("ws-foreman/factory", "ws-foreman/bin"),
}

HEADER = """// Cleanroom seat config: {role} ({fmt}). GENERATED by factory/config/gen_configs.py: edit
// the rules there, never here. setup_workspaces.py installs it in the seat's workdir as
// opencode.jsonc and rewrites /factory to the chosen root.
// Last matching rule wins; an unmatched call is "ask", which stalls an unattended seat.
// Fill "model" on Day 0 (setup_workspaces.py --models); it must match mandates/{role}.md line 2.
"""


def v1(rules: list[Rule]) -> dict:
    perm: dict = {}
    for tool, pattern, effect in rules:
        if tool in SIMPLE_V1:
            if pattern != "*":
                raise ValueError(f"V1 {tool} takes no patterns")
            perm[tool] = effect
            continue
        perm.setdefault(tool, {})
        perm[tool].pop(pattern, None)  # a repeated pattern moves to its new, later position
        perm[tool][pattern] = effect
    return perm


def v2(rules: list[Rule]) -> list[dict]:
    names = {"bash": "shell", "task": "subagent"}
    return [{"action": names.get(t, t), "resource": p, "effect": e} for t, p, e in rules
            if t not in ("doom_loop", "question", "todowrite", "glob", "grep", "list")]  # not V2 actions


def claude(role: str) -> dict:
    rt = [f"Bash({t} *)" for t in ("docker", "podman", "nerdctl", "skopeo", "kubectl", "ssh", "scp")]

    def cwall(*ns):
        return sum(([f"Read(//factory/{n}/**)", f"Edit(//factory/{n}/**)", f"Bash(*/factory/{n}*)"] for n in ns), [])

    deny, dirs = {
        "builder": (cwall("ws-examiner", "ws-foreman", "artifacts", "kit") + rt, []),
        "examiner": (cwall("ws-builder", "ws-foreman", "artifacts/checks") + rt + ["Read(//factory/artifacts/fp/**)"],
                     ["/factory/artifacts/fp", "/factory/kit/challenges"]),
        "foreman": (cwall("ws-examiner", "kit/harness") + ["Read(//factory/artifacts/fp/**)",
                    "Read(//factory/kit/challenges/*/test/**)", "Edit(//factory/ws-builder/**)",
                    "Bash(git -C /factory/ws-builder commit *)", "Bash(git -C /factory/ws-builder push *)",
                    "Bash(xxd *)", "Bash(od *)", "Bash(hexdump *)"], ["/factory/ws-builder"]),
    }[role]
    deny = deny + ["WebFetch", "WebSearch", "Read(**/.keys/**)", "Edit(**/.keys/**)",
                   "Bash(printenv *)", "Bash(env)"]
    # every shell deny of the OpenCode rules (names, links, ports, loader variables ...) and every
    # edit deny on the seat's own tools, so the fallback harness has the same walls
    deny += [f"Bash({pat})" for tool, pat, eff in RULES[role] if tool == "bash" and eff == "deny"]
    deny += [f"Edit(/{pat.rstrip('*')}**)" for tool, pat, eff in RULES[role]
             if tool == "edit" and eff == "deny" and pat.startswith("/")]
    return {"permissions": {
        "defaultMode": "acceptEdits", "blockReadsOutsideWorkingDirectories": True,
        "additionalDirectories": dirs, "allow": ["Bash", "Read", "Edit", "Write", "Glob", "Grep"],
        "deny": list(dict.fromkeys(deny))}}


def render() -> dict[str, str]:
    out = {}
    for role in ROLES:
        body1 = {"$schema": "https://opencode.ai/config.json", "model": "<exact provider/model id>",
                 "permission": v1(RULES[role])}
        body2 = {"$schema": "https://opencode.ai/config.json", "model": "<exact provider/model id>",
                 "permissions": v2(RULES[role])}
        out[f"opencode.{role}.jsonc"] = HEADER.format(role=role, fmt="OpenCode V1") + json.dumps(body1, indent=2) + "\n"
        out[f"opencode2.{role}.jsonc"] = HEADER.format(role=role, fmt="OpenCode V2") + json.dumps(body2, indent=2) + "\n"
        out[f"claude.{role}.settings.json"] = json.dumps(claude(role), indent=2) + "\n"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    stale = []
    for name, text in render().items():
        path = HERE / name
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(name)
        else:
            path.write_text(text)
    if args.check:
        print(("CONFIGS STALE " + " ".join(stale)) if stale else "CONFIGS OK")
        return 1 if stale else 0
    print(f"CONFIGS WRITTEN {len(render())} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
